"""Conversions between tau2 types and the DeskPilot contract types."""

from __future__ import annotations

import pytest
from tau2.data_model.message import (
    AssistantMessage,
    MultiToolMessage,
    SystemMessage,
    ToolMessage,
    UserMessage,
)
from tau2.data_model.message import ToolCall as Tau2ToolCall
from tau2.runner import build_environment

from agent.core.types import Message, ModelResponse, ToolCall, ToolSpec, Usage
from tau2_adapter import (
    AdapterError,
    history_to_core,
    incoming_to_core,
    response_to_tau2,
    tool_to_spec,
    tools_to_specs,
)


@pytest.fixture(scope="module")
def retail_tools():
    return build_environment("retail").get_tools()


# --- Tools -------------------------------------------------------------------------


def test_every_retail_tool_converts_to_the_schema_tau2_sends_models(retail_tools):
    specs = tools_to_specs(retail_tools)
    assert len(specs) == len(retail_tools) == 16
    for tool, spec in zip(retail_tools, specs, strict=True):
        function = tool.openai_schema["function"]
        assert isinstance(spec, ToolSpec)
        assert spec.name == tool.name == function["name"]
        assert spec.description == function["description"]
        assert spec.parameters == function["parameters"]
        assert spec.parameters["type"] == "object"


def test_tool_with_arguments_keeps_its_required_fields(retail_tools):
    tool = next(t for t in retail_tools if t.name == "find_user_id_by_name_zip")
    spec = tool_to_spec(tool)
    assert set(spec.parameters["required"]) == {"first_name", "last_name", "zip"}
    assert set(spec.parameters["properties"]) == {"first_name", "last_name", "zip"}


# --- Incoming messages -------------------------------------------------------------


def test_user_text_message():
    out = incoming_to_core(UserMessage(role="user", content="Hi, where is my order?"))
    assert out == [Message(role="user", content="Hi, where is my order?")]


def test_user_message_without_content_becomes_empty_text():
    out = incoming_to_core(UserMessage(role="user", content=None))
    assert out == [Message(role="user", content="")]


def test_single_tool_result():
    message = ToolMessage(id="call_1", role="tool", content='{"user_id": "u1"}')
    assert incoming_to_core(message) == [
        Message(role="tool", content='{"user_id": "u1"}', tool_call_id="call_1")
    ]


def test_tool_error_result_keeps_its_text():
    message = ToolMessage(id="call_9", role="tool", content="Error: user not found", error=True)
    [out] = incoming_to_core(message)
    assert out.role == "tool"
    assert out.tool_call_id == "call_9"
    assert out.content == "Error: user not found"


def test_tool_result_without_content_becomes_empty_text():
    [out] = incoming_to_core(ToolMessage(id="call_2", role="tool", content=None))
    assert out.content == ""


def test_several_tool_results_in_one_turn_keep_order_and_ids():
    message = MultiToolMessage(
        role="tool",
        tool_messages=[
            ToolMessage(id="a", role="tool", content="first"),
            ToolMessage(id="b", role="tool", content="second"),
            ToolMessage(id="c", role="tool", content="third"),
        ],
    )
    out = incoming_to_core(message)
    assert [(m.role, m.tool_call_id, m.content) for m in out] == [
        ("tool", "a", "first"),
        ("tool", "b", "second"),
        ("tool", "c", "third"),
    ]


def test_tool_result_meant_for_the_user_is_refused():
    message = ToolMessage(id="x", role="tool", content="ok", requestor="user")
    with pytest.raises(AdapterError, match="for the user"):
        incoming_to_core(message)


def test_user_tool_call_is_refused():
    message = UserMessage(
        role="user",
        tool_calls=[Tau2ToolCall(id="u1", name="toggle_airplane_mode", arguments={})],
    )
    with pytest.raises(AdapterError, match="tool calls"):
        incoming_to_core(message)


def test_audio_user_message_is_refused():
    message = UserMessage(role="user", content="hello", is_audio=True)
    with pytest.raises(AdapterError, match="audio"):
        incoming_to_core(message)


def test_assistant_message_is_not_valid_input():
    with pytest.raises(AdapterError, match="unexpected message type"):
        incoming_to_core(AssistantMessage(role="assistant", content="hi"))


# --- History -----------------------------------------------------------------------


def test_history_with_tool_calls_and_results():
    history = [
        AssistantMessage(role="assistant", content="Hi! How can I help you today?"),
        UserMessage(role="user", content="Cancel order #W1."),
        AssistantMessage(
            role="assistant",
            tool_calls=[
                Tau2ToolCall(id="t1", name="get_order_details", arguments={"order_id": "#W1"}),
                Tau2ToolCall(id="t2", name="get_user_details", arguments={"user_id": "u"}),
            ],
        ),
        MultiToolMessage(
            role="tool",
            tool_messages=[
                ToolMessage(id="t1", role="tool", content="order"),
                ToolMessage(id="t2", role="tool", content="user"),
            ],
        ),
        ToolMessage(id="t3", role="tool", content="single"),
    ]
    out = history_to_core(history)
    assert [m.role for m in out] == ["assistant", "user", "assistant", "tool", "tool", "tool"]
    assert out[0].content == "Hi! How can I help you today?"
    assert out[2].tool_calls == [
        ToolCall(id="t1", name="get_order_details", arguments={"order_id": "#W1"}),
        ToolCall(id="t2", name="get_user_details", arguments={"user_id": "u"}),
    ]
    assert [m.tool_call_id for m in out[3:]] == ["t1", "t2", "t3"]


def test_empty_history():
    assert history_to_core([]) == []


def test_system_message_in_history_is_refused():
    with pytest.raises(AdapterError, match="system"):
        history_to_core([SystemMessage(role="system", content="x")])


# --- Replies -----------------------------------------------------------------------


def _response(message: Message, *, cost: float | None = 0.0012) -> ModelResponse:
    return ModelResponse(
        message=message,
        usage=Usage(input_tokens=120, output_tokens=30, cost_usd=cost),
        model="provider/model-x",
    )


def test_text_reply():
    out = response_to_tau2(_response(Message(role="assistant", content="Your order shipped.")))
    assert isinstance(out, AssistantMessage)
    assert out.role == "assistant"
    assert out.content == "Your order shipped."
    assert out.tool_calls is None
    assert out.has_text_content() and not out.is_tool_call()
    assert out.cost == pytest.approx(0.0012)
    assert out.usage == {"prompt_tokens": 120, "completion_tokens": 30}
    assert out.raw_data == {"deskpilot_model": "provider/model-x"}


def test_reply_with_several_tool_calls_keeps_ids_names_arguments_and_order():
    message = Message(
        role="assistant",
        tool_calls=[
            ToolCall(id="c1", name="get_product_details", arguments={"product_id": "1"}),
            ToolCall(id="c2", name="get_product_details", arguments={"product_id": "2"}),
        ],
    )
    out = response_to_tau2(_response(message))
    assert out.content is None
    assert out.is_tool_call()
    assert [(tc.id, tc.name, tc.arguments, tc.requestor) for tc in out.tool_calls] == [
        ("c1", "get_product_details", {"product_id": "1"}, "assistant"),
        ("c2", "get_product_details", {"product_id": "2"}, "assistant"),
    ]


def test_unknown_price_stays_unknown():
    out = response_to_tau2(_response(Message(role="assistant", content="ok"), cost=None))
    assert out.cost is None


def test_reply_with_text_and_tool_calls_is_passed_through_like_llm_agent():
    message = Message(
        role="assistant",
        content="Let me check.",
        tool_calls=[ToolCall(id="c1", name="calculate", arguments={"expression": "1+1"})],
    )
    out = response_to_tau2(_response(message))
    assert out.content == "Let me check."
    assert [tc.name for tc in out.tool_calls] == ["calculate"]


def test_round_trip_assistant_message():
    original = AssistantMessage(
        role="assistant",
        tool_calls=[Tau2ToolCall(id="z", name="calculate", arguments={"expression": "2*3"})],
    )
    [core] = history_to_core([original])
    back = response_to_tau2(_response(core))
    assert [(tc.id, tc.name, tc.arguments) for tc in back.tool_calls] == [
        ("z", "calculate", {"expression": "2*3"})
    ]
