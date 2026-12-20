"""Run the DeskPilot agent core inside tau-bench (tau2 2.0.0) as a half-duplex text agent.

tau-bench owns the conversation, the tools and the database. Each time it hands the agent a
customer message or tool results, this adapter converts them to DeskPilot `Message`s, calls
`Agent.step` once, and converts the reply back. tau-bench then runs any tool calls itself.

The adapter contains no shop logic. Policy and tools come from tau-bench, as data.

Conversions:

| tau2                                   | DeskPilot                                   |
| -------------------------------------- | ------------------------------------------- |
| `Tool` (`openai_schema["function"]`)   | `ToolSpec(name, description, parameters)`   |
| `UserMessage` (text)                   | `Message(role="user")`                      |
| `ToolMessage`                          | `Message(role="tool", tool_call_id=...)`    |
| `MultiToolMessage`                     | one `Message(role="tool")` per result       |
| `AssistantMessage` (history only)      | `Message(role="assistant", tool_calls=...)` |
| `ModelResponse` (from `Agent.step`)    | `AssistantMessage` with `cost` and `usage`  |
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from pydantic import BaseModel, Field
from tau2.agent.base_agent import HalfDuplexAgent, ValidAgentInputMessage
from tau2.agent.llm_agent import AGENT_INSTRUCTION
from tau2.data_model.message import (
    AssistantMessage,
    MultiToolMessage,
    SystemMessage,
    ToolMessage,
    UserMessage,
)
from tau2.data_model.message import Message as Tau2Message
from tau2.data_model.message import ToolCall as Tau2ToolCall
from tau2.environment.tool import Tool

from agent.core.types import Message, ModelClient, ModelResponse, ToolCall, ToolSpec

AGENT_NAME = "deskpilot"
"""The name used on the tau2 command line: `--agent deskpilot`."""

INSTRUCTIONS = AGENT_INSTRUCTION
"""The agent instructions. The same text tau2's built-in `LLMAgent` uses, imported rather than
copied, so the comparison with the baseline isolates the agent core (its prompt layout, message
handling and model client) and not a different instruction text."""


class CoreAgent(Protocol):
    """What the adapter needs from `agent.core.agent.Agent`."""

    def step(self, messages: list[Message]) -> ModelResponse: ...


CoreAgentFactory = Callable[..., CoreAgent]
"""Called as `factory(policy=..., tools=..., model=..., instructions=...)`, like `Agent`."""


class AdapterError(ValueError):
    """A message the adapter cannot convert. tau2 should never send one."""


# --- Tools -----------------------------------------------------------------------


def tool_to_spec(tool: Tool) -> ToolSpec:
    """A tau2 tool as a DeskPilot `ToolSpec`, from the same OpenAI schema tau2 sends models."""
    function = tool.openai_schema["function"]
    return ToolSpec(
        name=function["name"],
        description=function.get("description") or "",
        parameters=function.get("parameters") or {"type": "object", "properties": {}},
    )


def tools_to_specs(tools: list[Tool]) -> list[ToolSpec]:
    return [tool_to_spec(t) for t in tools]


# --- tau2 messages to DeskPilot messages ------------------------------------------


def _tool_message_to_core(message: ToolMessage) -> Message:
    if message.requestor != "assistant":
        raise AdapterError(f"tool result {message.id!r} was for the user, not the agent")
    return Message(role="tool", content=message.content or "", tool_call_id=message.id)


def _user_message_to_core(message: UserMessage) -> Message:
    if message.is_audio:
        raise AdapterError("audio user messages are not supported; this is a text agent")
    if message.is_tool_call():
        raise AdapterError("a user message with tool calls is not part of the agent's history")
    return Message(role="user", content=message.content or "")


def _assistant_message_to_core(message: AssistantMessage) -> Message:
    return Message(
        role="assistant",
        content=message.content,
        tool_calls=[
            ToolCall(id=tc.id, name=tc.name, arguments=dict(tc.arguments or {}))
            for tc in message.tool_calls or []
        ],
    )


def incoming_to_core(message: ValidAgentInputMessage) -> list[Message]:
    """What tau2 hands the agent in one turn, as DeskPilot messages (one per tool result)."""
    if isinstance(message, MultiToolMessage):
        return [_tool_message_to_core(m) for m in message.tool_messages]
    if isinstance(message, ToolMessage):
        return [_tool_message_to_core(message)]
    if isinstance(message, UserMessage):
        return [_user_message_to_core(message)]
    raise AdapterError(f"unexpected message type for the agent: {type(message).__name__}")


def history_to_core(history: list[Tau2Message]) -> list[Message]:
    """A task's starting conversation (tau2 `message_history`) as DeskPilot messages."""
    out: list[Message] = []
    for message in history:
        if isinstance(message, AssistantMessage):
            out.append(_assistant_message_to_core(message))
        elif isinstance(message, (UserMessage, ToolMessage, MultiToolMessage)):
            out.extend(incoming_to_core(message))
        elif isinstance(message, SystemMessage):
            raise AdapterError("system messages are not part of the agent's history")
        else:
            raise AdapterError(f"unexpected history message: {type(message).__name__}")
    return out


# --- DeskPilot reply to tau2 ------------------------------------------------------


def response_to_tau2(response: ModelResponse) -> AssistantMessage:
    """`Agent.step`'s reply as a tau2 `AssistantMessage`.

    Passed through as the model gave it, like tau2's `LLMAgent` does: text, tool calls, or
    (if the model misbehaves) both or neither. tau2 decides what that means.

    `cost` stays None when the price is unknown, so tau2 reports the agent cost as unknown
    instead of a wrong zero. `usage` uses the key names tau2 sums in `get_token_usage`.
    """
    message = response.message
    tool_calls = [
        Tau2ToolCall(id=tc.id, name=tc.name, arguments=dict(tc.arguments), requestor="assistant")
        for tc in message.tool_calls
    ]
    return AssistantMessage(
        role="assistant",
        content=message.content,
        tool_calls=tool_calls or None,
        cost=response.usage.cost_usd,
        usage={
            "prompt_tokens": response.usage.input_tokens,
            "completion_tokens": response.usage.output_tokens,
        },
        raw_data={"deskpilot_model": response.model},
    )


# --- The agent --------------------------------------------------------------------


class DeskPilotAgentState(BaseModel):
    """The conversation as the core sees it.

    Assistant turns are kept exactly as `Agent.step` returned them (not round-tripped through
    tau2's types), so a model client that remembers provider-specific fields per message can
    still match them when the conversation is sent again.
    """

    messages: list[Message] = Field(default_factory=list)


def _default_core_factory() -> CoreAgentFactory:
    from agent.core.agent import Agent  # imported late so tests can run with a stub

    return Agent


class DeskPilotTau2Agent(HalfDuplexAgent[DeskPilotAgentState]):
    """The DeskPilot agent core behind tau2's `HalfDuplexAgent` interface."""

    def __init__(
        self,
        tools: list[Tool],
        domain_policy: str,
        *,
        model: ModelClient | None = None,
        model_builder: Callable[[dict[str, Any]], ModelClient] | None = None,
        model_args: dict[str, Any] | None = None,
        instructions: str = INSTRUCTIONS,
        core_factory: CoreAgentFactory | None = None,
    ) -> None:
        """Give either `model` (a ready client, as tests do) or `model_builder`.

        `model_builder(model_args)` builds the client. It is called again with a `seed` added
        when tau2 calls `set_seed`, which is how tau2's own `LLMAgent` passes the run's seed.
        """
        super().__init__(tools=tools, domain_policy=domain_policy)
        if (model is None) == (model_builder is None):
            raise ValueError("give exactly one of model or model_builder")
        self.tool_specs = tools_to_specs(tools)
        self.instructions = instructions
        self.model_args = dict(model_args or {})
        self._model_builder = model_builder
        self._core_factory = core_factory or _default_core_factory()
        self.model = model if model is not None else model_builder(dict(self.model_args))
        self.core = self._build_core()

    def _build_core(self) -> CoreAgent:
        return self._core_factory(
            policy=self.domain_policy,
            tools=self.tool_specs,
            model=self.model,
            instructions=self.instructions,
        )

    def set_seed(self, seed: int) -> None:
        self.model_args["seed"] = seed
        if self._model_builder is not None:
            self.model = self._model_builder(dict(self.model_args))
            self.core = self._build_core()

    def get_init_state(
        self, message_history: list[Tau2Message] | None = None
    ) -> DeskPilotAgentState:
        return DeskPilotAgentState(messages=history_to_core(list(message_history or [])))

    def generate_next_message(
        self, message: ValidAgentInputMessage, state: DeskPilotAgentState
    ) -> tuple[AssistantMessage, DeskPilotAgentState]:
        state.messages.extend(incoming_to_core(message))
        response = self.core.step(list(state.messages))
        state.messages.append(response.message)
        return response_to_tau2(response), state


# --- Factory for tau2's registry --------------------------------------------------


def build_litellm_client(model: str) -> Callable[[dict[str, Any]], ModelClient]:
    """A builder for the core's `LiteLLMClient`; `--agent-llm-args` become completion kwargs."""
    if not model or "/" not in model:
        raise ValueError(
            f"--agent-llm must be a LiteLLM string like 'openai/gpt-5.5', got {model!r}"
        )

    def build(args: dict[str, Any]) -> ModelClient:
        from agent.core.models import LiteLLMClient

        return LiteLLMClient(model=model, **args)

    return build


def create_deskpilot_agent(tools: list[Tool], domain_policy: str, **kwargs: Any):
    """tau2 agent factory. tau2 calls it once per simulation with these keyword arguments:

    `llm` (from `--agent-llm`), `llm_args` (from `--agent-llm-args`), `task`,
    `audio_native_config`, `audio_taps_dir`, and sometimes `additional_stop_tool_names`.
    Only `llm` and `llm_args` matter to a text agent. Tests may pass `model=` instead.
    """
    if kwargs.get("audio_native_config") is not None:
        raise ValueError("the DeskPilot adapter is a text agent; drop --audio-native")
    model = kwargs.get("model")
    return DeskPilotTau2Agent(
        tools=tools,
        domain_policy=domain_policy,
        model=model,
        model_builder=None if model is not None else build_litellm_client(kwargs.get("llm")),
        model_args=kwargs.get("llm_args"),
        core_factory=kwargs.get("core_factory"),
    )


def register(registry: Any | None = None) -> None:
    """Add `--agent deskpilot` to tau2's registry. Safe to call more than once."""
    if registry is None:
        from tau2.registry import registry as default_registry

        registry = default_registry
    if registry.get_agent_factory(AGENT_NAME) is None:
        registry.register_agent_factory(create_deskpilot_agent, AGENT_NAME)
