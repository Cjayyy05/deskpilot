"""Integration: the HTTP service wrapping the real shop pipeline, driven by FakeModel."""

from __future__ import annotations

from functools import partial

from fastapi.testclient import TestClient

from agent.core.models import FakeModel, call
from agent.core.types import Decision, Message, TicketInput, TicketResult
from agent.domains.shop.pipeline import handle_ticket
from agent.service.app import KEY_HEADER, create_app

KEY = "integration-test-key"


def _client(model: FakeModel) -> TestClient:
    handler = partial(handle_ticket, model=model)
    return TestClient(create_app(handler, service_key=KEY))


def _ticket(ticket_id: str, text: str, email: str | None) -> dict:
    return TicketInput(
        ticket_id=ticket_id,
        channel="email",
        customer_email=email,
        subject="Order question",
        messages=[Message(role="user", content=text)],
    ).model_dump(mode="json")


def test_auto_reply_through_service_with_real_tools() -> None:
    model = FakeModel(
        [
            call("get_order", {"order_id": "LK-10061", "email": "sarah.lindqvist@example.com"}),
            call(
                "send_reply",
                {
                    "reply": "Your Pour-Over Coffee Kit was delivered on 2026-08-25.",
                    "category": "order_status",
                    "reply_kind": "answer",
                },
            ),
        ]
    )
    body = _ticket("T-INT-1", "Where is my order LK-10061?", "sarah.lindqvist@example.com")
    resp = _client(model).post("/tickets", json=body, headers={KEY_HEADER: KEY})
    assert resp.status_code == 200, resp.text
    result = TicketResult.model_validate(resp.json())
    assert result.ticket_id == "T-INT-1"
    assert result.decision == Decision.AUTO_REPLY
    assert "get_order" in result.tools_used
    # The real tool ran against the real database and its output reached the model.
    tool_msgs = [m for m in model.calls[1]["messages"] if m.role == "tool"]
    assert tool_msgs and "2026-08-25" in (tool_msgs[0].content or "")


def test_handoff_through_service_for_delayed_express_refund() -> None:
    model = FakeModel(
        [
            call("get_order", {"order_id": "LK-10184", "email": "sarah.lindqvist@example.com"}),
            call(
                "hand_off_to_human",
                {
                    "reason": "refund_or_money",
                    "draft_reply": "We will look at refunding the $14.95 Express shipping.",
                    "category": "refunds",
                },
            ),
        ]
    )
    body = _ticket(
        "T-INT-2",
        "LK-10184 is late and I paid for Express. I want the $14.95 back.",
        "sarah.lindqvist@example.com",
    )
    resp = _client(model).post("/tickets", json=body, headers={KEY_HEADER: KEY})
    assert resp.status_code == 200, resp.text
    result = TicketResult.model_validate(resp.json())
    assert result.decision == Decision.HANDOFF
    assert result.handoff_reason is not None
    tool_msgs = [m for m in model.calls[1]["messages"] if m.role == "tool"]
    assert tool_msgs and "delayed" in (tool_msgs[0].content or "").lower()


def test_wrong_email_is_not_found_through_service() -> None:
    """Identity rule holds end to end: a name-only match does not leak the order."""
    model = FakeModel(
        [
            call("get_order", {"order_id": "LK-10184", "email": "someone@example.com"}),
            call(
                "hand_off_to_human",
                {
                    "reason": "cannot_identify",
                    "draft_reply": "Please confirm the email on the order.",
                    "category": "other",
                },
            ),
        ]
    )
    body = _ticket("T-INT-3", "Where is LK-10184?", "someone@example.com")
    resp = _client(model).post("/tickets", json=body, headers={KEY_HEADER: KEY})
    assert resp.status_code == 200, resp.text
    tool_msgs = [m for m in model.calls[1]["messages"] if m.role == "tool"]
    assert "Harbor Weekender" not in (tool_msgs[0].content or "")


def test_missing_key_is_rejected_before_pipeline_runs() -> None:
    model = FakeModel([])
    body = _ticket("T-INT-4", "hi", None)
    resp = _client(model).post("/tickets", json=body)
    assert resp.status_code == 401
    assert model.calls == []
