"""Model clients: a scripted fake for tests, and a thin LiteLLM client for real providers.

Both satisfy `agent.core.types.ModelClient`.

`LiteLLMClient` imports LiteLLM only when it makes its first call, so importing this module
(and running the offline tests) stays fast and never touches the network.

LiteLLM facts this client relies on (LiteLLM 1.114.2 and docs.litellm.ai, read 2026-12-20):

- `litellm.completion(model=..., messages=..., tools=..., tool_choice="auto", timeout=...,
  num_retries=...)` takes OpenAI-shaped messages and tools.
- Tool calls come back in `response.choices[0].message.tool_calls`; each has `id` and
  `function.name`, and `function.arguments` is a JSON string.
- Tokens are in `response.usage.prompt_tokens` and `.completion_tokens`. The cost in US dollars
  is in `response._hidden_params["response_cost"]`, or from `litellm.completion_cost(...)`.
  It is None, or raises, when LiteLLM has no price for the model.
- DeepSeek in thinking mode needs each earlier assistant message's `reasoning_content` sent
  back. Gemini 3 keeps its thought signature inside the tool call id by default. The client
  therefore keeps the raw assistant messages it received and sends them back unchanged.
"""

from __future__ import annotations

import json
import uuid
from collections import OrderedDict
from collections.abc import Callable, Iterable
from typing import Any

from agent.core.types import Message, ModelResponse, ToolCall, ToolSpec, Usage

# --- Fake model ------------------------------------------------------------------


class ScriptExhausted(AssertionError):
    """The fake model was called more times than its script allows."""


# What one scripted turn can be: a full response, a message, or a function of the call.
ScriptItem = (
    ModelResponse
    | Message
    | Callable[[str, list[Message], list[ToolSpec]], "ModelResponse | Message"]
)


def text(content: str) -> Message:
    """An assistant message with plain text and no tool call."""
    return Message(role="assistant", content=content)


def call(name: str, arguments: dict[str, Any] | None = None, *, call_id: str = "") -> Message:
    """An assistant message asking for one tool call."""
    return calls((name, arguments or {}), ids=[call_id] if call_id else None)


def calls(*items: tuple[str, dict[str, Any]], ids: list[str] | None = None) -> Message:
    """An assistant message asking for several tool calls, in order."""
    tool_calls = [
        ToolCall(
            id=(ids[i] if ids and i < len(ids) else f"call_{uuid.uuid4().hex[:8]}"),
            name=name,
            arguments=arguments,
        )
        for i, (name, arguments) in enumerate(items)
    ]
    return Message(role="assistant", tool_calls=tool_calls)


class FakeModel:
    """Returns scripted responses in order. Records every call it receives.

    Each script item is a `ModelResponse`, a `Message` (wrapped with `usage`), or a function
    `(system, messages, tools) -> ModelResponse | Message`, which lets a test build the next
    reply from the tool results it has just seen. With `repeat_last=True` the last item is
    used again once the script runs out, which is how a test makes a model that never stops.
    """

    def __init__(
        self,
        script: Iterable[ScriptItem],
        *,
        name: str = "fake/scripted",
        usage: Usage | None = None,
        repeat_last: bool = False,
    ) -> None:
        self.name = name
        self.script: list[ScriptItem] = list(script)
        self.usage = usage if usage is not None else Usage(cost_usd=0.0)
        self.repeat_last = repeat_last
        self.calls: list[dict[str, Any]] = []

    def complete(
        self, *, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> ModelResponse:
        index = len(self.calls)
        self.calls.append(
            {
                "system": system,
                "messages": [m.model_copy(deep=True) for m in messages],
                "tools": list(tools),
            }
        )
        if index < len(self.script):
            item = self.script[index]
        elif self.repeat_last and self.script:
            item = self.script[-1]
        else:
            raise ScriptExhausted(
                f"FakeModel script has {len(self.script)} items; call {index + 1}"
            )
        if callable(item) and not isinstance(item, (Message, ModelResponse)):
            item = item(system, messages, tools)
        if isinstance(item, Message):
            return ModelResponse(message=item, usage=self.usage.model_copy(), model=self.name)
        return item


# --- LiteLLM client ---------------------------------------------------------------


class ModelCallError(RuntimeError):
    """The provider call failed (network, auth, rate limit, bad request)."""


class LiteLLMClient:
    """Real provider calls through LiteLLM. `LiteLLMClient(model="provider/model-id")`.

    Extra keyword arguments go straight to `litellm.completion`, for example
    `reasoning_effort="low"`. API keys come from the environment variables LiteLLM reads
    (`DEEPSEEK_API_KEY`, `GEMINI_API_KEY`, ...).
    """

    def __init__(
        self,
        model: str,
        *,
        timeout: float = 60.0,
        num_retries: int = 2,
        **completion_kwargs: Any,
    ) -> None:
        if not model or "/" not in model:
            raise ValueError(
                f"expected a LiteLLM model string like 'provider/model-id', got {model!r}"
            )
        self.name = model
        self.timeout = timeout
        self.num_retries = num_retries
        self.completion_kwargs = completion_kwargs
        # Raw assistant messages from the provider, keyed by `_message_key`, so fields our
        # `Message` type does not carry (reasoning_content, provider_specific_fields) go back.
        self._raw_assistant: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def complete(
        self, *, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> ModelResponse:
        import litellm  # imported here: slow to import, and tests never need it

        kwargs: dict[str, Any] = {
            "model": self.name,
            "messages": to_litellm_messages(system, messages, self._raw_assistant),
            "timeout": self.timeout,
            "num_retries": self.num_retries,
            **self.completion_kwargs,
        }
        if tools:
            kwargs["tools"] = [to_litellm_tool(t) for t in tools]
            kwargs["tool_choice"] = "auto"
        try:
            response = litellm.completion(**kwargs)
        except Exception as exc:  # LiteLLM maps provider errors to many exception types
            raise ModelCallError(f"{self.name}: {type(exc).__name__}: {exc}") from exc
        result = from_litellm_response(response, self.name, cost=_response_cost(response))
        raw = _raw_message_dict(response)
        if raw is not None:
            self._raw_assistant[_message_key(result.message)] = raw
            while len(self._raw_assistant) > 256:
                self._raw_assistant.popitem(last=False)
        return result


def to_litellm_tool(tool: ToolSpec) -> dict[str, Any]:
    """A `ToolSpec` in the OpenAI function-tool shape LiteLLM expects."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        },
    }


def to_litellm_messages(
    system: str,
    messages: list[Message],
    raw_assistant: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Our conversation as OpenAI-shaped message dicts, with the system prompt first."""
    out: list[dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    tool_names: dict[str, str] = {}
    for m in messages:
        if m.role == "assistant":
            for tc in m.tool_calls:
                tool_names[tc.id] = tc.name
            raw = (raw_assistant or {}).get(_message_key(m))
            if raw is not None:
                out.append(dict(raw))
                continue
            entry: dict[str, Any] = {"role": "assistant", "content": m.content}
            if m.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                    }
                    for tc in m.tool_calls
                ]
            out.append(entry)
        elif m.role == "tool":
            entry = {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content or ""}
            if m.tool_call_id in tool_names:
                entry["name"] = tool_names[m.tool_call_id]
            out.append(entry)
        else:
            out.append({"role": "user", "content": m.content or ""})
    return out


def from_litellm_response(response: Any, model_name: str, *, cost: float | None) -> ModelResponse:
    """Convert a LiteLLM chat completion response. Works on any object of that shape."""
    message = response.choices[0].message
    tool_calls: list[ToolCall] = []
    for i, tc in enumerate(getattr(message, "tool_calls", None) or []):
        raw_args = tc.function.arguments
        if isinstance(raw_args, dict):
            arguments = raw_args
        else:
            try:
                parsed = json.loads(raw_args) if raw_args else {}
            except (TypeError, ValueError):
                parsed = None
            # Arguments that are not a JSON object are passed on in a form the tool runner
            # rejects with a clear error, instead of failing here.
            arguments = parsed if isinstance(parsed, dict) else {"_invalid_arguments": raw_args}
        tool_calls.append(
            ToolCall(id=tc.id or f"call_{i}", name=tc.function.name or "", arguments=arguments)
        )
    content = message.content if isinstance(message.content, str) else None
    usage = getattr(response, "usage", None)
    return ModelResponse(
        message=Message(role="assistant", content=content or None, tool_calls=tool_calls),
        usage=Usage(
            input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            cost_usd=cost,
        ),
        model=model_name,
    )


def _response_cost(response: Any) -> float | None:
    hidden = getattr(response, "_hidden_params", None) or {}
    cost = hidden.get("response_cost") if isinstance(hidden, dict) else None
    if cost is not None:
        return float(cost)
    try:
        import litellm

        return float(litellm.completion_cost(completion_response=response))
    except Exception:  # no price known for this model
        return None


def _raw_message_dict(response: Any) -> dict[str, Any] | None:
    try:
        message = response.choices[0].message
        raw = message.model_dump(exclude_none=True)
    except Exception:
        return None
    raw["role"] = "assistant"
    return raw


def _message_key(message: Message) -> str:
    if message.tool_calls:
        return "calls:" + "|".join(tc.id for tc in message.tool_calls)
    return "text:" + (message.content or "")
