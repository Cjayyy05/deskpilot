"""`tau2_results.py`: summaries, labels and saving, on a real offline tau2 simulation."""

from __future__ import annotations

import json

import pytest
from tau2.user.user_simulator_base import STOP
from test_orchestrator_offline import _reference_script, _run, _task

import tau2_results

OFFICIAL_INFO = {
    "benchmark": {"benchmark_version": "text-v1", "language": "en", "domain": "retail"},
    "user_info": {"implementation": "user_simulator", "llm": "openai/gpt-5.5",
                  "llm_args": {"reasoning_effort": "low"}},
    "agent_info": {"implementation": "deskpilot", "llm": "openai/gpt-5.5", "llm_args": {}},
    "communicate_scoring": {"scorer": "semantic", "judge": {"model": "gpt-5.5"}},
    "num_trials": 1,
    "seed": 300,
}  # fmt: skip


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory):
    """A tau2-style run folder holding one real, offline, passing simulation of task 6."""
    task = _task("6")
    _, _, result = _run("6", _reference_script(task), user_lines=["Exchange, please.", STOP])
    folder = tmp_path_factory.mktemp("tau2-run")
    payload = {"info": OFFICIAL_INFO, "simulations": [result.model_dump(mode="json")]}
    (folder / "results.json").write_text(json.dumps(payload), encoding="utf-8")
    return folder


def test_summary_of_a_real_simulation(run_dir):
    s = tau2_results.summarise(tau2_results.load_run(run_dir))
    assert s["simulations"] == 1
    assert s["tasks"] == ["6"]
    assert (s["scored"], s["passed"], s["pass_rate"]) == (1, 1, 1.0)
    assert s["agent_cost_usd"] == 0.0
    assert s["user_cost_usd"] == 0.0
    assert s["agent_tokens"]["prompt"] > 0  # the fake model reports 100 per call
    assert s["estimate"]["agent_and_user_usd"] == 0.0
    assert s["estimate"]["nl_judge_model"] == "gpt-5.4-mini-2026-03-17"


def test_estimate_scales_with_tasks_and_trials():
    sims = [
        tau2_results.Sim("6", 0, 1.0, agent_cost=0.10, user_cost=0.30),
        tau2_results.Sim("8", 0, 0.0, agent_cost=0.20, user_cost=0.40),
    ]
    run = tau2_results.Run(files=[], info={}, sims=sims)
    s = tau2_results.summarise(run, full_tasks=50, trials=2)
    assert s["estimate"]["agent_and_user_usd"] == pytest.approx((1.0 / 2) * 50 * 2)
    assert s["pass_rate"] == 0.5


def test_unknown_cost_makes_the_estimate_unknown():
    sims = [tau2_results.Sim("6", 0, 1.0, agent_cost=None, user_cost=0.1)]
    s = tau2_results.summarise(tau2_results.Run(files=[], info={}, sims=sims))
    assert s["agent_cost_usd"] is None
    assert s["estimate"]["agent_and_user_usd"] is None
    assert "unknown" in tau2_results.format_summary(s)


def test_unscored_simulations_are_counted_apart():
    sims = [
        tau2_results.Sim("6", 0, None, agent_cost=0.0, user_cost=0.0),
        tau2_results.Sim("8", 0, 1.0, agent_cost=0.0, user_cost=0.0),
    ]
    s = tau2_results.summarise(tau2_results.Run(files=[], info={}, sims=sims))
    assert (s["scored"], s["unscored"], s["pass_rate"]) == (1, 1, 1.0)


# --- Labels ------------------------------------------------------------------------


def test_official_full_run_label():
    c = tau2_results.classify(OFFICIAL_INFO, task_count=50, command="run_tau2.py run ...")
    assert c["kind"] == "official"
    assert c["label"] == "tau-bench 2.0 retail, official configuration"
    assert c["departures"] == []
    assert "custom agent scaffold" in c["agent"]
    assert "requested-scope" in c["notes"][0]


def test_cheaper_user_simulator_is_budget():
    info = {**OFFICIAL_INFO, "user_info": {"llm": "deepseek/deepseek-flash", "llm_args": {}}}
    c = tau2_results.classify(info, task_count=50, command="")
    assert c["kind"] == "budget"
    assert c["label"] == "non-standard configuration, not comparable to the leaderboard"


def test_nl_judge_override_is_budget_even_with_official_user():
    c = tau2_results.classify(
        OFFICIAL_INFO, task_count=50, command="run ... --nl-judge-llm deepseek/deepseek-flash"
    )
    assert c["kind"] == "budget"


def test_custom_run_without_benchmark_is_budget():
    info = {**OFFICIAL_INFO, "benchmark": None}
    assert tau2_results.classify(info, task_count=50, command="")["kind"] == "budget"


def test_two_task_run_is_a_smoke_test():
    c = tau2_results.classify(OFFICIAL_INFO, task_count=2, command="")
    assert c["kind"] == "smoke-official"
    assert c["label"].startswith("smoke test on 2 of 50 tasks, not a benchmark result")


def test_baseline_agent_note():
    info = {**OFFICIAL_INFO, "agent_info": {"implementation": "llm_agent", "llm": "x"}}
    assert "baseline" in tau2_results.classify(info, task_count=50, command="")["agent"]


# --- Saving ------------------------------------------------------------------------


def test_save_copies_the_run_and_records_everything(run_dir, tmp_path):
    command = "uv run --no-sync python run_tau2.py run --benchmark text --num-tasks 1"
    target = tau2_results.save(run_dir, "smoke-test", command, trials=1, results_dir=tmp_path)
    assert (target / "tau2-output" / "results.json").is_file()
    info = json.loads((target / "run-info.json").read_text(encoding="utf-8"))
    assert info["command"] == command
    assert info["label"]["kind"] == "smoke-official"
    assert info["versions"]["tau2"] == "2.0.0"
    assert info["versions"]["tau2_commit"] == "989d3285ae669e49503324bdb9981bf14fccedeb"
    assert info["summary"]["passed"] == 1
    run_md = (target / "RUN.md").read_text(encoding="utf-8")
    assert run_md.startswith("# smoke test on 1 of 50 tasks")
    assert command in run_md


def test_save_refuses_to_overwrite(run_dir, tmp_path):
    tau2_results.save(run_dir, "once", "cmd", trials=1, results_dir=tmp_path)
    with pytest.raises(SystemExit, match="already exists"):
        tau2_results.save(run_dir, "once", "cmd", trials=1, results_dir=tmp_path)


def test_save_needs_the_command(run_dir, tmp_path):
    with pytest.raises(SystemExit, match="--command"):
        tau2_results.save(run_dir, "x", "  ", trials=1, results_dir=tmp_path)


def test_save_from_the_command_line_with_a_command_file(run_dir, tmp_path, monkeypatch):
    command = (
        "uv run --no-sync python run_tau2.py run --user-llm-args "
        """'{\\"reasoning_effort\\":\\"low\\"}' --nl-judge-llm gemini/gemini-3.8-flash"""
    )
    command_file = tmp_path / "command.txt"
    command_file.write_text(command + "\n", encoding="utf-8-sig")  # as Notepad may save it
    monkeypatch.setattr(tau2_results, "RESULTS_DIR", tmp_path / "results")
    tau2_results.main(["save", str(run_dir), "--name", "x", "--command-file", str(command_file)])
    info = json.loads((tmp_path / "results" / "x" / "run-info.json").read_text(encoding="utf-8"))
    assert info["command"] == command
    assert info["nl_assertion_judge"] == "gemini/gemini-3.8-flash"
    assert info["label"]["kind"] == "smoke-budget"
