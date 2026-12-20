"""Integration: the eval runner driving the real shop pipeline with FakeModel.

Loads only the tuning file. Never touches the held-back cases.
"""

from __future__ import annotations

import json
from pathlib import Path

from agent.core.models import FakeModel, call
from agent.core.types import TicketInput, TicketResult
from agent.domains.shop.pipeline import handle_ticket
from evals.cases import TUNING_PATH, load_case_file
from evals.runner import RunStatus, run_golden_set
from evals.scorecard import write_scorecard


def _scripted_agent(ticket: TicketInput) -> TicketResult:
    """Real pipeline; the fake model hands off after looking up the order when it can."""
    script = []
    if ticket.customer_email:
        script.append(call("find_customer_orders", {"email": ticket.customer_email}))
    script.append(
        call(
            "hand_off_to_human",
            {
                "reason": "asks_for_human",
                "draft_reply": "A person will reply.",
                "category": "other",
            },
        )
    )
    return handle_ticket(ticket, model=FakeModel(script))


def test_runner_grades_real_pipeline_results_and_writes_scorecard(tmp_path: Path) -> None:
    cases = load_case_file(TUNING_PATH)[:4]
    assert all(c.split.value == "tuning" for c in cases)
    report = run_golden_set(_scripted_agent, cases, agent_name="integration", spend_cap_usd=1.0)
    assert len(report.runs) == 4
    for run in report.runs:
        assert run.status is RunStatus.RUN, run.error
        assert run.grade is not None
        assert run.result is not None and run.result.ticket_id == run.case.id
    # FakeModel reports cost 0.0, so the cap is enforceable and nothing stops early.
    assert report.unknown_cost_results == 0
    assert report.stopped_reason is None

    files = write_scorecard(report, tmp_path, command="integration test", shop_today="2026-11-05")
    assert files.markdown.exists() and files.json.exists()
    data = json.loads(files.json.read_text(encoding="utf-8"))
    assert data


def test_pipeline_without_model_setting_errors_per_case(monkeypatch, tmp_path: Path) -> None:
    """--agent pipeline with no --model and no DESKPILOT_MODEL: what the runner records."""
    from evals import runner

    monkeypatch.delenv("DESKPILOT_MODEL", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    agent = runner.load_pipeline_agent(None)
    cases = load_case_file(TUNING_PATH)[:1]
    report = run_golden_set(agent, cases, spend_cap_usd=1.0)
    assert report.runs[0].status is RunStatus.ERROR
    assert "DESKPILOT_MODEL" in (report.runs[0].error or "")
