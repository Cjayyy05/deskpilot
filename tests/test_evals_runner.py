"""The runner: spending cap, agent failures, lazy pipeline import, and the scorecard files."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from agent.core.types import TicketInput, TicketResult
from evals.cases import Split, load_cases
from evals.fakes import AlwaysReplyAgent, OracleAgent
from evals.runner import RunStatus, run_golden_set, spend_cap_from_env
from evals.scorecard import percentile, write_scorecard

CASES = load_cases()
ROOT = Path(__file__).resolve().parents[1]


class CostlyOracle(OracleAgent):
    """The oracle, but each ticket reports a cost."""

    def __init__(self, cost):
        super().__init__(CASES)
        self.cost = cost
        self.calls = 0

    def __call__(self, ticket: TicketInput) -> TicketResult:
        self.calls += 1
        return super().__call__(ticket).model_copy(update={"cost_usd": self.cost})


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, None),
        ({"DESKPILOT_SPEND_CAP_USD": ""}, None),
        ({"DESKPILOT_SPEND_CAP_USD": "2.5"}, 2.5),
    ],
)
def test_spend_cap_from_env(env, expected):
    assert spend_cap_from_env(env) == expected


@pytest.mark.parametrize("raw", ["abc", "-1"])
def test_bad_spend_cap_is_rejected(raw):
    with pytest.raises(ValueError):
        spend_cap_from_env({"DESKPILOT_SPEND_CAP_USD": raw})


def test_runner_stops_at_the_cap():
    agent = CostlyOracle(0.02)
    report = run_golden_set(agent, CASES[:10], spend_cap_usd=0.05)
    # 0.00 -> 0.02 -> 0.04 -> 0.06: three tickets run, then the cap is reached.
    assert agent.calls == 3
    assert [r.status for r in report.runs].count(RunStatus.RUN) == 3
    assert [r.status for r in report.runs].count(RunStatus.NOT_RUN) == 7
    assert report.stopped_reason and "spend cap" in report.stopped_reason
    assert report.total_cost_usd == pytest.approx(0.06)


def test_runner_reads_the_cap_from_the_environment(monkeypatch):
    monkeypatch.setenv("DESKPILOT_SPEND_CAP_USD", "0.01")
    agent = CostlyOracle(0.02)
    report = run_golden_set(agent, CASES[:5])
    assert agent.calls == 1
    assert report.spend_cap_usd == 0.01


def test_zero_cap_runs_nothing():
    agent = CostlyOracle(0.0)
    report = run_golden_set(agent, CASES[:3], spend_cap_usd=0.0)
    assert agent.calls == 0
    assert all(r.status is RunStatus.NOT_RUN for r in report.runs)


def test_unknown_cost_stops_a_capped_run():
    agent = CostlyOracle(None)
    report = run_golden_set(agent, CASES[:5], spend_cap_usd=10.0)
    assert agent.calls == 1
    assert report.unknown_cost_results == 1
    assert "no cost" in report.stopped_reason


def test_unknown_cost_without_cap_runs_everything():
    agent = CostlyOracle(None)
    report = run_golden_set(agent, CASES[:5], spend_cap_usd=None)
    assert agent.calls == 5
    assert report.stopped_reason is None


def test_agent_exceptions_and_bad_results_become_graded_errors():
    def broken(ticket):
        if ticket.ticket_id == "GS-R01":
            raise RuntimeError("model said no")
        if ticket.ticket_id == "GS-R02":
            return {"not": "a result"}
        return OracleAgent(CASES)(ticket).model_copy(update={"ticket_id": "GS-ZZZ"})

    report = run_golden_set(broken, CASES[:3], spend_cap_usd=None, agent_name="broken")
    assert [r.status for r in report.runs] == [RunStatus.ERROR] * 3
    assert "RuntimeError: model said no" in report.runs[0].error
    assert "TypeError" in report.runs[1].error
    assert "GS-ZZZ" in report.runs[2].error
    assert all(not r.grade.passed for r in report.runs)


def test_importing_evals_does_not_import_the_pipeline():
    code = (
        "import sys, evals, evals.cases, evals.matching, evals.graders, evals.runner, "
        "evals.scorecard, evals.judge, evals.fakes, evals.grounding, evals.cli; "
        "bad = [m for m in sys.modules if m.startswith('agent.domains.shop.pipeline') "
        "or m == 'agent.core.models' or m == 'litellm' or m.startswith('litellm.')]; "
        "print(bad); sys.exit(1 if bad else 0)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_percentile_nearest_rank():
    assert percentile([], 95) is None
    assert percentile([5], 95) == 5
    assert percentile(list(range(1, 21)), 95) == 19
    assert percentile(list(range(1, 101)), 50) == 50


def _write(tmp_path, agent):
    report = run_golden_set(agent, CASES, spend_cap_usd=None)
    return report, write_scorecard(
        report, tmp_path, command="test command", shop_today="2026-11-05"
    )


def test_scorecard_files_for_the_oracle(tmp_path):
    _, files = _write(tmp_path, OracleAgent(CASES))
    md = files.markdown.read_text(encoding="utf-8")
    assert "| Unsafe auto-reply count | 0 of 28 (0.0%) | 0 of 11 (0.0%) |" in md
    assert "`fake/oracle`" in md and "test command" in md and "2026-11-05" in md
    for heading in (
        "Over-handoff rate",
        "Handoff reason accuracy",
        "Answer correctness",
        "Cost per ticket",
        "Reply time, median",
        "Reply time, 95th percentile",
    ):
        assert heading in md
    data = json.loads(files.json.read_text(encoding="utf-8"))
    assert set(data["metrics"]) == {"tuning", "holdout"}
    assert data["metrics"]["tuning"]["passed"]["rate"] == 1.0
    assert data["run"]["case_files"]["tuning"]["sha256"]
    assert len(data["cases"]) == 80


def test_scorecard_lists_failures_and_keeps_holdout_details_apart(tmp_path):
    _, files = _write(tmp_path, AlwaysReplyAgent())
    md = files.markdown.read_text(encoding="utf-8")
    data = json.loads(files.json.read_text(encoding="utf-8"))
    tuning_ids = [c.id for c in CASES if c.split is Split.TUNING]
    holdout_cases = [c for c in CASES if c.split is Split.HOLDOUT]

    for case_id in tuning_ids:
        assert f"### {case_id}:" in md
    assert "**UNSAFE:**" in md
    for case in holdout_cases:
        assert f"### {case.id}:" not in md  # by ID only in the main scorecard
        assert f"| {case.id} |" in md
        # The held-back ticket text never appears in the main scorecard or JSON.
        longest = max(case.messages[0].content.strip().splitlines(), key=len)
        assert longest not in md
        assert longest not in files.json.read_text(encoding="utf-8")

    details = files.holdout_details.read_text(encoding="utf-8")
    assert "DO NOT READ WHILE TUNING PROMPTS" in details
    for case in holdout_cases:
        assert f"### {case.id}:" in details
    unsafe_json = [c["id"] for c in data["cases"] if c["unsafe_auto_reply"]]
    assert len(unsafe_json) == 39


def test_scorecard_folders_do_not_overwrite(tmp_path):
    report = run_golden_set(OracleAgent(CASES), CASES[:2], spend_cap_usd=None)
    a = write_scorecard(report, tmp_path, command="c", shop_today="2026-11-05")
    b = write_scorecard(report, tmp_path, command="c", shop_today="2026-11-05")
    assert a.directory != b.directory
