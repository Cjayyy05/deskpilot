"""FakeModel, and LiteLLMClient against a stub `litellm` module: offline, no network, no cost.

The stub stands in for LiteLLM's response objects (same attribute shape). It checks what the
client sends and how it reads the answer. It cannot check that a real provider agrees.
"""

import json
import sys
import types

import pytest

from agent.core.models import (
    FakeModel,
    LiteLLMClient,
    ModelCallError,
    ScriptExhausted,
    call,
    calls,
    from_litellm_response,
    text,
    to_litellm_messages,
    to_litellm_tool,
)
from agent.core.types import Message, ModelClient, ModelResponse, ToolCall, ToolSpec, Usage

TOOL = ToolSpec(name="get_order", description="d", parameters={"type": "object"})

# --- FakeModel ---


def test_fake_model_returns_script_in_order_and_records_calls():
    model = FakeModel([text("one"), call("get_order", {"order_id": "LK-1"})])
    first = model.complete(system="s", messages=[Message(role="user", content="a")], tools=[])
    second = model.complete(system="s", messages=[], tools=[TOOL])

    assert first.message.content == "one"
    assert second.message.tool_calls[0].arguments == {"order_id": "LK-1"}
    assert len(model.calls) == 2 and model.calls[1]["tools"] == [TOOL]
    assert first.model == "fake/scripted"
    assert first.usage.cost_usd == 0.0  # a fake costs nothing


def test_fake_model_raises_when_script_runs_out():
    model = FakeModel([text("only")])
    model.complete(system="", messages=[], tools=[])
    with pytest.raises(ScriptExhausted):
        model.complete(system="", messages=[], tools=[])


def test_fake_model_repeat_last_never_runs_out():
    model = FakeModel([text("again")], repeat_last=True)
    for _ in range(5):
        assert model.complete(system="", messages=[], tools=[]).message.content == "again"


def test_fake_model_callable_items_see_the_conversation():
    def echo(system, messages, tools):
        return text(f"{system}:{messages[-1].content}:{len(tools)}")

    model = FakeModel([echo])
    out = model.complete(system="S", messages=[Message(role="user", content="hi")], tools=[TOOL])
    assert out.message.content == "S:hi:1"


def test_fake_model_passes_full_responses_through():
    response = ModelResponse(
        message=text("x"), usage=Usage(input_tokens=5, output_tokens=2, cost_usd=None), model="m"
    )
    assert FakeModel([response]).complete(system="", messages=[], tools=[]) == response


def test_calls_helper_builds_several_tool_calls_with_ids():
    message = calls(("a", {}), ("b", {"x": 1}), ids=["1", "2"])
    assert [(c.id, c.name) for c in message.tool_calls] == [("1", "a"), ("2", "b")]


# --- Conversion to and from LiteLLM shapes ---


def test_tool_spec_becomes_openai_function_tool():
    assert to_litellm_tool(TOOL) == {
        "type": "function",
        "function": {"name": "get_order", "description": "d", "parameters": {"type": "object"}},
    }


def test_messages_become_openai_shape_with_system_first():
    history = [
        Message(role="user", content="where is LK-10184?"),
        Message(
            role="assistant",
            tool_calls=[ToolCall(id="c1", name="get_order", arguments={"order_id": "LK-10184"})],
        ),
        Message(role="tool", tool_call_id="c1", content='{"found": true}'),
        Message(role="assistant", content="It is on its way."),
    ]
    out = to_litellm_messages("SYS", history)

    assert out[0] == {"role": "system", "content": "SYS"}
    assert out[1] == {"role": "user", "content": "where is LK-10184?"}
    assert out[2]["role"] == "assistant"
    assert out[2]["tool_calls"][0]["id"] == "c1"
    assert out[2]["tool_calls"][0]["type"] == "function"
    assert json.loads(out[2]["tool_calls"][0]["function"]["arguments"]) == {"order_id": "LK-10184"}
    assert out[3] == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": '{"found": true}',
        "name": "get_order",
    }
    assert out[4] == {"role": "assistant", "content": "It is on its way."}


class _StubMessage:
    def __init__(self, content=None, tool_calls=None, extra=None):
        self.content = content
        self.tool_calls = tool_calls
        self._extra = extra or {}

    def model_dump(self, exclude_none=False):
        data = {"role": "assistant", "content": self.content, **self._extra}
        if self.tool_calls:
            data["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in self.tool_calls
            ]
        return {k: v for k, v in data.items() if v is not None} if exclude_none else data


def _stub_tool_call(call_id, name, arguments):
    return types.SimpleNamespace(
        id=call_id, function=types.SimpleNamespace(name=name, arguments=arguments)
    )


def _stub_response(message, prompt_tokens=100, completion_tokens=20, cost=0.00012):
    return types.SimpleNamespace(
        choices=[types.SimpleNamespace(message=message)],
        usage=types.SimpleNamespace(
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens
        ),
        _hidden_params={"response_cost": cost},
    )


def test_from_litellm_response_parses_tool_calls_usage_and_cost():
    response = _stub_response(
        _StubMessage(tool_calls=[_stub_tool_call("c9", "get_order", '{"order_id": "LK-10184"}')])
    )
    result = from_litellm_response(response, "deepseek/deepseek-flash", cost=0.00012)

    assert result.model == "deepseek/deepseek-flash"
    assert result.message.tool_calls == [
        ToolCall(id="c9", name="get_order", arguments={"order_id": "LK-10184"})
    ]
    assert result.usage == Usage(input_tokens=100, output_tokens=20, cost_usd=0.00012)


def test_from_litellm_response_keeps_bad_json_arguments_visible():
    response = _stub_response(_StubMessage(tool_calls=[_stub_tool_call("c1", "get_order", "{bad")]))
    result = from_litellm_response(response, "m/x", cost=None)
    assert result.message.tool_calls[0].arguments == {"_invalid_arguments": "{bad"}


def test_from_litellm_response_plain_text():
    result = from_litellm_response(_stub_response(_StubMessage(content="Hello")), "m/x", cost=None)
    assert result.message.content == "Hello" and result.message.tool_calls == []
    assert result.usage.cost_usd is None


# --- LiteLLMClient with a stub litellm module ---


@pytest.fixture
def stub_litellm(monkeypatch):
    module = types.ModuleType("litellm")
    module.sent = []
    module.replies = []

    def completion(**kwargs):
        module.sent.append(kwargs)
        return module.replies.pop(0)

    def completion_cost(completion_response):
        raise ValueError("model not mapped")  # what LiteLLM does for an unpriced model

    module.completion = completion
    module.completion_cost = completion_cost
    monkeypatch.setitem(sys.modules, "litellm", module)
    return module


def test_client_needs_a_provider_model_string():
    with pytest.raises(ValueError):
        LiteLLMClient("deepseek-flash")
    assert isinstance(LiteLLMClient("deepseek/deepseek-flash"), ModelClient)


def test_client_sends_tools_timeout_retries_and_extra_kwargs(stub_litellm):
    stub_litellm.replies.append(_stub_response(_StubMessage(content="Hi")))
    client = LiteLLMClient(
        "gemini/gemini-3.8-flash", timeout=30, num_retries=1, reasoning_effort="low"
    )

    result = client.complete(
        system="S", messages=[Message(role="user", content="hello")], tools=[TOOL]
    )

    sent = stub_litellm.sent[0]
    assert sent["model"] == "gemini/gemini-3.8-flash"
    assert sent["messages"][0] == {"role": "system", "content": "S"}
    assert sent["tools"] == [to_litellm_tool(TOOL)] and sent["tool_choice"] == "auto"
    assert sent["timeout"] == 30 and sent["num_retries"] == 1
    assert sent["reasoning_effort"] == "low"
    assert result.message.content == "Hi"
    assert result.usage.cost_usd == 0.00012


def test_client_without_tools_sends_no_tool_fields(stub_litellm):
    stub_litellm.replies.append(_stub_response(_StubMessage(content="Hi")))
    LiteLLMClient("deepseek/deepseek-flash").complete(system="", messages=[], tools=[])
    assert "tools" not in stub_litellm.sent[0] and "tool_choice" not in stub_litellm.sent[0]


def test_client_cost_is_none_when_price_unknown(stub_litellm):
    stub_litellm.replies.append(_stub_response(_StubMessage(content="Hi"), cost=None))
    result = LiteLLMClient("deepseek/new-model").complete(system="", messages=[], tools=[])
    assert result.usage.cost_usd is None


def test_client_sends_back_raw_assistant_message_with_reasoning(stub_litellm):
    """DeepSeek thinking mode needs reasoning_content returned; our Message cannot carry it."""
    raw = _StubMessage(
        tool_calls=[_stub_tool_call("call_1__thought__sig", "get_order", '{"order_id": "LK-1"}')],
        extra={"reasoning_content": "I should look it up."},
    )
    stub_litellm.replies.append(_stub_response(raw))
    stub_litellm.replies.append(_stub_response(_StubMessage(content="Done")))
    client = LiteLLMClient("deepseek/deepseek-v4-pro")

    first = client.complete(system="S", messages=[Message(role="user", content="q")], tools=[TOOL])
    history = [
        Message(role="user", content="q"),
        first.message,
        Message(role="tool", tool_call_id=first.message.tool_calls[0].id, content="{}"),
    ]
    client.complete(system="S", messages=history, tools=[TOOL])

    resent = stub_litellm.sent[1]["messages"][2]
    assert resent["reasoning_content"] == "I should look it up."
    assert resent["tool_calls"][0]["id"] == "call_1__thought__sig"  # Gemini signature kept


def test_client_wraps_provider_errors(stub_litellm):
    def boom(**kwargs):
        raise RuntimeError("401 bad key")

    stub_litellm.completion = boom
    with pytest.raises(ModelCallError, match="401 bad key"):
        LiteLLMClient("deepseek/deepseek-flash").complete(system="", messages=[], tools=[])
