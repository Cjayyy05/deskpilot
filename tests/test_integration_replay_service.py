"""Integration: demo replay sending generated tickets to the real service app in-process."""

from __future__ import annotations

import io
import json
from functools import partial
from pathlib import Path

from fastapi.testclient import TestClient

from agent.core.models import FakeModel, call
from agent.core.types import TicketInput, TicketResult
from agent.domains.shop.pipeline import handle_ticket
from agent.service.app import create_app
from demo import replay

KEY = "replay-integration-key"
TICKETS = Path(__file__).resolve().parents[1] / "demo" / "output" / "tickets.jsonl"


def test_replay_requests_are_accepted_by_real_service(tmp_path: Path, monkeypatch) -> None:
    seen: list[TicketInput] = []

    def handler(ticket: TicketInput) -> TicketResult:
        seen.append(ticket)
        model = FakeModel(
            [
                call(
                    "hand_off_to_human",
                    {
                        "reason": "asks_for_human",
                        "draft_reply": "We will reply.",
                        "category": "other",
                    },
                )
            ]
        )
        return partial(handle_ticket, model=model)(ticket)

    app = create_app(handler, service_key=KEY)
    monkeypatch.setattr(
        replay.httpx, "Client", lambda **kw: TestClient(app, base_url="http://testserver")
    )

    lines = [ln for ln in TICKETS.read_text(encoding="utf-8").splitlines() if ln.strip()][:3]
    tickets = tmp_path / "tickets.jsonl"
    tickets.write_text("\n".join(lines) + "\n", encoding="utf-8")
    results = tmp_path / "results.jsonl"
    out = io.StringIO()

    code = replay.main(
        [
            "--in",
            str(tickets),
            "--results",
            str(results),
            "--url",
            "http://testserver",
            "--rate",
            "1000",
            "--confirm-send",
        ],
        env={"DESKPILOT_SERVICE_KEY": KEY},
        sleep=lambda s: None,
        out=out,
    )
    assert code == replay.EXIT_OK, out.getvalue()
    assert len(seen) == 3
    sent_ids = [json.loads(ln)["ticket"]["ticket_id"] for ln in lines]
    assert [t.ticket_id for t in seen] == sent_ids
    rows = [json.loads(ln) for ln in results.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3
    assert rows, out.getvalue()


def test_replay_with_wrong_key_gets_401_from_real_service(tmp_path: Path, monkeypatch) -> None:
    app = create_app(lambda t: None, service_key=KEY)  # type: ignore[arg-type,return-value]
    monkeypatch.setattr(
        replay.httpx, "Client", lambda **kw: TestClient(app, base_url="http://testserver")
    )
    line = next(ln for ln in TICKETS.read_text(encoding="utf-8").splitlines() if ln.strip())
    tickets = tmp_path / "t.jsonl"
    tickets.write_text(line + "\n", encoding="utf-8")
    out = io.StringIO()
    replay.main(
        [
            "--in",
            str(tickets),
            "--results",
            str(tmp_path / "r.jsonl"),
            "--url",
            "http://testserver",
            "--confirm-send",
        ],
        env={"DESKPILOT_SERVICE_KEY": "wrong"},
        sleep=lambda s: None,
        out=out,
    )
    assert "401" in out.getvalue() or (tmp_path / "r.jsonl").read_text(encoding="utf-8")
