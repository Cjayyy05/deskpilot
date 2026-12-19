"""Checks on the shared contract in agent/core/types.py."""

import pytest
from pydantic import ValidationError

from agent.core.types import (
    Category,
    Channel,
    Decision,
    HandoffReason,
    Message,
    ModelClient,
    ModelResponse,
    ReplyKind,
    TicketInput,
    TicketResult,
    ToolSpec,
)


def _result(**overrides):
    base = {
        "ticket_id": "T-1",
        "decision": Decision.AUTO_REPLY,
        "reply_kind": ReplyKind.ANSWER,
        "category": Category.ORDER_STATUS,
        "reply": "Your order is on its way.",
        "model": "fake/model",
        "prompt_version": "test",
        "trace_id": "trace-1",
    }
    base.update(overrides)
    return TicketResult(**base)


def test_ticket_input_must_end_with_customer_message():
    ok = TicketInput(
        ticket_id="T-1",
        channel=Channel.WEB_FORM,
        messages=[Message(role="user", content="Where is my order?")],
    )
    assert ok.messages[-1].role == "user"

    with pytest.raises(ValidationError):
        TicketInput(
            ticket_id="T-1",
            channel=Channel.CHAT,
            messages=[Message(role="assistant", content="Hello")],
        )
    with pytest.raises(ValidationError):
        TicketInput(ticket_id="T-1", channel=Channel.CHAT, messages=[])


def test_auto_reply_needs_reply_kind_and_no_reason():
    assert _result().decision is Decision.AUTO_REPLY
    with pytest.raises(ValidationError):
        _result(reply_kind=None)
    with pytest.raises(ValidationError):
        _result(handoff_reason=HandoffReason.TOOL_ERROR)


def test_handoff_needs_reason_and_no_reply_kind():
    handoff = _result(
        decision=Decision.HANDOFF,
        handoff_reason=HandoffReason.REFUND_OR_MONEY,
        reply_kind=None,
    )
    assert handoff.handoff_reason is HandoffReason.REFUND_OR_MONEY
    with pytest.raises(ValidationError):
        _result(decision=Decision.HANDOFF, reply_kind=None)
    with pytest.raises(ValidationError):
        _result(decision=Decision.HANDOFF, handoff_reason=HandoffReason.TOOL_ERROR)


def test_result_round_trips_as_json():
    original = _result(tools_used=["get_order"], cost_usd=0.0012)
    assert TicketResult.model_validate_json(original.model_dump_json()) == original


def test_handoff_reasons_match_the_architecture_document():
    assert {reason.value for reason in HandoffReason} == {
        "refund_or_money",
        "legal_or_safety",
        "privacy_request",
        "angry_or_abusive",
        "asks_for_human",
        "not_grounded",
        "needs_write_action",
        "tool_error",
        "cannot_identify",
        "injection_suspected",
    }


def test_model_client_protocol_accepts_a_simple_fake():
    class Fake:
        name = "fake/model"

        def complete(self, *, system, messages, tools):
            return ModelResponse(message=Message(role="assistant", content="hi"), model=self.name)

    fake = Fake()
    assert isinstance(fake, ModelClient)
    spec = ToolSpec(name="t", description="d", parameters={"type": "object", "properties": {}})
    assert fake.complete(system="s", messages=[], tools=[spec]).message.content == "hi"
