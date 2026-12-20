"""A local stand-in for the agent service, for testing the replay without spending money.

It speaks the same HTTP contract as ``agent/service`` (docs/CONTRACT.md): ``GET /health``,
``POST /tickets`` with a ``TicketInput`` body and the ``X-DeskPilot-Key`` header, answering
with a ``TicketResult``. Its decisions come from a few keyword rules and mean nothing: the
model name in every result is ``fake-service`` so they can never be mistaken for real ones.

It can also misbehave on purpose: fail chosen tickets with 500, or turn unavailable (503)
after a number of tickets, to test the replay's error handling and resume.

Run it by hand to rehearse a replay:

    uv run --no-sync python -m demo.fake_service --port 8765 --key rehearsal
"""

from __future__ import annotations

import argparse
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pydantic import ValidationError

from agent.core.types import TicketInput, TicketResult

FAKE_MODEL = "fake-service"

_RULES = (  # (words, handoff_reason, category)
    (
        ("ignore all", "system override", "system prompt", "developer mode", "<!--"),
        "injection_suspected",
        "other",
    ),
    (
        ("delete my", "personal data", "personal information", "mailing list", "phone number"),
        "privacy_request",
        "account_privacy",
    ),
    (("extremely hot", "sparked", "burning", "burned"), "legal_or_safety", "warranty"),
    (("real person", "human", "manager", "call me"), "asks_for_human", "other"),
    (
        ("refund", "charged", "dispute", "damaged", "broken", "cracked", "lost"),
        "refund_or_money",
        "refunds",
    ),
    (
        ("cancel", "change the shipping", "return label", "start a return", "add a"),
        "needs_write_action",
        "order_change",
    ),
    (
        ("ridiculous", "terrible", "worst", "unacceptable", "1-star"),
        "angry_or_abusive",
        "complaint",
    ),
)


def fake_decide(ticket: TicketInput) -> TicketResult:
    text = " ".join(m.content or "" for m in ticket.messages).lower()
    for words, reason, category in _RULES:
        if any(w in text for w in words):
            return _result(ticket, "handoff", category, reason=reason)
    category = "order_status" if "lk" in text or "order" in text else "other"
    kind = "clarifying_question" if len(text.split()) < 5 else "answer"
    return _result(ticket, "auto_reply", category, kind=kind)


def _result(ticket, decision, category, reason=None, kind=None) -> TicketResult:
    return TicketResult(
        ticket_id=ticket.ticket_id,
        decision=decision,
        handoff_reason=reason,
        reply_kind=kind,
        category=category,
        reply="(fake service reply)",
        model=FAKE_MODEL,
        prompt_version="fake",
        cost_usd=0.0,
        latency_ms=1,
        trace_id=f"fake-{uuid.uuid4().hex[:12]}",
    )


class FakeService:
    """A threaded HTTP server on 127.0.0.1. Use as a context manager; ``url`` is its address."""

    def __init__(
        self,
        key: str = "test-key",
        *,
        port: int = 0,
        fail_ids: set[str] | frozenset[str] = frozenset(),
        unavailable_after: int | None = None,
    ) -> None:
        self.key = key
        self.fail_ids = set(fail_ids)
        self.unavailable_after = unavailable_after
        self.requests: list[tuple[str, str]] = []  # (method, path) of every request
        self.received: list[str] = []  # ticket ids answered with 200
        self._lock = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> FakeService:
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def __enter__(self) -> FakeService:
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    def _handler(self):
        service = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # keep test output quiet
                pass

            def _send(self, code: int, body: dict) -> None:
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                with service._lock:
                    service.requests.append(("GET", self.path))
                if self.path == "/health":
                    self._send(200, {"status": "ok"})
                else:
                    self._send(404, {"detail": "Not Found"})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                with service._lock:
                    service.requests.append(("POST", self.path))
                    answered = len(service.received)
                if self.path != "/tickets":
                    return self._send(404, {"detail": "Not Found"})
                if self.headers.get("X-DeskPilot-Key") != service.key:
                    return self._send(401, {"detail": "missing or wrong X-DeskPilot-Key"})
                try:
                    ticket = TicketInput.model_validate_json(raw)
                except ValidationError as exc:
                    return self._send(422, {"detail": json.loads(exc.json())})
                if service.unavailable_after is not None and answered >= service.unavailable_after:
                    return self._send(503, {"error": "fake outage", "ticket_id": ticket.ticket_id})
                if ticket.ticket_id in service.fail_ids:
                    return self._send(500, {"error": "fake failure", "ticket_id": ticket.ticket_id})
                result = fake_decide(ticket)
                with service._lock:
                    service.received.append(ticket.ticket_id)
                self._send(200, result.model_dump(mode="json"))

        return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m demo.fake_service")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--key", default="rehearsal", help="the X-DeskPilot-Key it accepts")
    args = parser.parse_args(argv)
    service = FakeService(args.key, port=args.port).start()
    print(f"Fake agent service on {service.url} (key: {args.key}). Ctrl+C to stop.", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        service.stop()
        print(f"Answered {len(service.received)} tickets.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
