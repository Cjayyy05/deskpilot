"""Tests for the HTTP service, with fake ticket handlers. Offline, no model, no pipeline."""

from __future__ import annotations

import threading
import time

import pytest
from fastapi.testclient import TestClient

from agent.core.types import (
    Category,
    Decision,
    HandoffReason,
    ReplyKind,
    TicketInput,
    TicketResult,
)
from agent.service import KEY_HEADER, create_app
from agent.service.main import create_default_app, load_pipeline

KEY = "test-key-not-a-secret"
HEADERS = {KEY_HEADER: KEY}

TICKET = {
    "ticket_id": "T-000123",
    "channel": "web_form",
    "customer_email": "sam@example.com",
    "subject": "Where is my order?",
    "messages": [{"role": "user", "content": "Where is order LK-10042?"}],
}


def fake_handler(ticket: TicketInput) -> TicketResult:
    return TicketResult(
        ticket_id=ticket.ticket_id,
        decision=Decision.AUTO_REPLY,
        reply_kind=ReplyKind.ANSWER,
        category=Category.ORDER_STATUS,
        reply="Your order shipped on 2026-11-03.",
        tools_used=["get_order"],
        model="fake/model",
        prompt_version="test",
        trace_id="trace-1",
    )


def client_for(handler=fake_handler, **kwargs) -> TestClient:
    kwargs.setdefault("service_key", KEY)
    return TestClient(create_app(handler, **kwargs), raise_server_exceptions=False)


def test_health() -> None:
    response = client_for().get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_needs_no_key_and_works_without_pipeline() -> None:
    client = client_for(None, service_key=None, unavailable_reason="test")
    assert client.get("/health").json() == {"status": "ok"}


def test_valid_ticket_returns_the_handler_result() -> None:
    seen: list[TicketInput] = []

    def handler(ticket: TicketInput) -> TicketResult:
        seen.append(ticket)
        return fake_handler(ticket)

    response = client_for(handler).post("/tickets", json=TICKET, headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert TicketResult.model_validate(body) == fake_handler(TicketInput.model_validate(TICKET))
    assert body["decision"] == "auto_reply"
    assert body["handoff_reason"] is None
    assert seen == [TicketInput.model_validate(TICKET)]


def test_handoff_result_is_passed_through() -> None:
    def handler(ticket: TicketInput) -> TicketResult:
        return TicketResult(
            ticket_id=ticket.ticket_id,
            decision=Decision.HANDOFF,
            handoff_reason=HandoffReason.REFUND_OR_MONEY,
            category=Category.REFUNDS,
            reply="Draft for a human.",
            model="fake/model",
            prompt_version="test",
            trace_id="trace-2",
        )

    response = client_for(handler).post("/tickets", json=TICKET, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["handoff_reason"] == "refund_or_money"
    assert response.json()["reply_kind"] is None


@pytest.mark.parametrize(
    "body",
    [
        {**TICKET, "channel": "fax"},
        {**TICKET, "messages": []},
        {**TICKET, "messages": [{"role": "assistant", "content": "hi"}]},
        {k: v for k, v in TICKET.items() if k != "ticket_id"},
    ],
    ids=["bad-channel", "no-messages", "last-not-customer", "no-ticket-id"],
)
def test_invalid_body_gets_422(body: dict) -> None:
    called: list[TicketInput] = []
    client = client_for(lambda t: called.append(t))  # type: ignore[arg-type,return-value]
    response = client.post("/tickets", json=body, headers=HEADERS)
    assert response.status_code == 422
    assert "detail" in response.json()  # FastAPI's validation error shape
    assert called == []


def test_malformed_json_gets_422() -> None:
    response = client_for().post(
        "/tickets",
        content=b"{not json",
        headers={**HEADERS, "Content-Type": "application/json"},
    )
    assert response.status_code == 422


def test_missing_key_gets_401() -> None:
    response = client_for().post("/tickets", json=TICKET)
    assert response.status_code == 401


def test_wrong_key_gets_401() -> None:
    response = client_for().post("/tickets", json=TICKET, headers={KEY_HEADER: "wrong"})
    assert response.status_code == 401


def test_key_is_checked_before_the_body() -> None:
    # An unauthenticated caller learns nothing about the body schema.
    response = client_for().post("/tickets", json={"nonsense": True})
    assert response.status_code == 401


@pytest.mark.parametrize("service_key", [None, ""])
def test_no_configured_key_rejects_everything(service_key: str | None) -> None:
    client = client_for(service_key=service_key)
    assert client.post("/tickets", json=TICKET).status_code == 401
    assert client.post("/tickets", json=TICKET, headers={KEY_HEADER: ""}).status_code == 401
    assert client.post("/tickets", json=TICKET, headers=HEADERS).status_code == 401


def test_handler_that_raises_gets_500_with_ticket_id() -> None:
    def handler(ticket: TicketInput) -> TicketResult:
        raise RuntimeError("database on fire, secret=abc")

    response = client_for(handler).post("/tickets", json=TICKET, headers=HEADERS)
    assert response.status_code == 500
    body = response.json()
    assert set(body) == {"error", "ticket_id"}
    assert body["ticket_id"] == "T-000123"
    assert "RuntimeError" in body["error"]
    assert "secret" not in body["error"]  # the exception text stays in the log


def test_handler_returning_the_wrong_type_gets_500() -> None:
    response = client_for(lambda t: {"reply": "hi"}).post(  # type: ignore[arg-type,return-value]
        "/tickets", json=TICKET, headers=HEADERS
    )
    assert response.status_code == 500
    assert response.json()["ticket_id"] == "T-000123"


def test_handler_returning_another_ticket_gets_500() -> None:
    def handler(ticket: TicketInput) -> TicketResult:
        return fake_handler(ticket).model_copy(update={"ticket_id": "T-999"})

    response = client_for(handler).post("/tickets", json=TICKET, headers=HEADERS)
    assert response.status_code == 500
    assert response.json()["ticket_id"] == "T-000123"


def test_pipeline_unavailable_gets_503_and_health_still_ok() -> None:
    client = client_for(None, unavailable_reason="DESKPILOT_MODEL is not set")
    assert client.get("/health").status_code == 200
    response = client.post("/tickets", json=TICKET, headers=HEADERS)
    assert response.status_code == 503
    assert response.json() == {
        "error": "ticket pipeline unavailable: DESKPILOT_MODEL is not set",
        "ticket_id": "T-000123",
    }
    # The key is still checked first.
    assert client.post("/tickets", json=TICKET).status_code == 401


def test_load_pipeline_without_model() -> None:
    handler, reason = load_pipeline({})
    assert handler is None
    assert reason is not None and "DESKPILOT_MODEL" in reason


def test_load_pipeline_with_missing_module() -> None:
    handler, reason = load_pipeline(
        {"DESKPILOT_MODEL": "fake/model"}, module_name="agent.no_such_pipeline_module"
    )
    assert handler is None
    assert reason is not None and "agent.no_such_pipeline_module" in reason


def test_load_pipeline_with_module_lacking_handle_ticket() -> None:
    handler, reason = load_pipeline({"DESKPILOT_MODEL": "fake/model"}, module_name="json")
    assert handler is None
    assert reason is not None and "handle_ticket" in reason


def test_load_pipeline_finds_handle_ticket(monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    module = types.ModuleType("fake_pipeline_for_service_test")
    module.handle_ticket = fake_handler  # type: ignore[attr-defined]
    monkeypatch.setitem(__import__("sys").modules, module.__name__, module)
    handler, reason = load_pipeline({"DESKPILOT_MODEL": "fake/model"}, module_name=module.__name__)
    assert handler is fake_handler
    assert reason is None


def test_default_app_starts_without_model_or_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # No .env loading surprises: point load_dotenv at nothing.
    monkeypatch.setattr("agent.service.main.load_dotenv", lambda: False)
    monkeypatch.delenv("DESKPILOT_MODEL", raising=False)
    monkeypatch.setenv("DESKPILOT_SERVICE_KEY", KEY)
    client = TestClient(create_default_app())
    assert client.get("/health").json() == {"status": "ok"}
    response = client.post("/tickets", json=TICKET, headers=HEADERS)
    assert response.status_code == 503
    assert "DESKPILOT_MODEL" in response.json()["error"]


def test_slow_ticket_does_not_block_health() -> None:
    started = threading.Event()
    release = threading.Event()

    def slow_handler(ticket: TicketInput) -> TicketResult:
        started.set()
        release.wait(timeout=10)
        return fake_handler(ticket)

    responses = []
    # One shared event loop for all requests: TestClient must be used as a context manager.
    with client_for(slow_handler) as client:
        worker = threading.Thread(
            target=lambda: responses.append(client.post("/tickets", json=TICKET, headers=HEADERS))
        )
        worker.start()
        safety = threading.Timer(5, release.set)  # never hang the suite
        safety.start()
        try:
            assert started.wait(timeout=5), "the slow handler never started"
            t0 = time.monotonic()
            health = client.get("/health")
            elapsed = time.monotonic() - t0
            ticket_still_running = not release.is_set()
        finally:
            release.set()
            safety.cancel()
            worker.join(timeout=10)

    assert health.status_code == 200
    assert ticket_still_running
    assert elapsed < 2, f"/health took {elapsed:.2f}s while a ticket was running"
    assert responses and responses[0].status_code == 200
