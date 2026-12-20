"""The `run_tau2.py` launcher: argument handling, worker spawning, the judge override, and
the real tau2 command line in dry-run mode (which makes no model calls and writes nothing)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import run_tau2

BENCH_DIR = Path(run_tau2.__file__).resolve().parent


# --- Argument handling ---------------------------------------------------------------


def test_pop_option_both_spellings():
    argv = ["run", "--nl-judge-llm", "a/b", "--domain", "retail", "--x=1"]
    rest, value = run_tau2.pop_option(argv, "--nl-judge-llm")
    assert rest == ["run", "--domain", "retail", "--x=1"]
    assert value == "a/b"
    rest, value = run_tau2.pop_option(["--nl-judge-llm=c/d", "run"], "--nl-judge-llm")
    assert (rest, value) == (["run"], "c/d")
    assert run_tau2.pop_option(["run"], "--nl-judge-llm") == (["run"], None)


def test_pop_option_without_value_fails():
    with pytest.raises(SystemExit):
        run_tau2.pop_option(["--nl-judge-llm"], "--nl-judge-llm")


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--agent", "deskpilot"],
        ["run", "--agent", "deskpilot", "--agent-llm", "gpt-5.5"],
        ["run", "--agent", "deskpilot", "--agent-llm", "openai/gpt-5.5", "--audio-native"],
    ],
)
def test_deskpilot_argument_checks(argv):
    with pytest.raises(SystemExit):
        run_tau2.check_deskpilot_args(argv)


def test_other_agents_are_not_checked():
    run_tau2.check_deskpilot_args(["run", "--agent", "llm_agent", "--agent-llm", "gpt-4.1"])
    run_tau2.check_deskpilot_args(["run", "--agent", "deskpilot", "--agent-llm", "openai/x"])


# --- Workers -----------------------------------------------------------------------


def test_worker_command_runs_this_launcher():
    cmd = run_tau2.worker_command("http://127.0.0.1:8321", 3, 0)
    assert cmd[0] == sys.executable
    assert Path(cmd[1]) == BENCH_DIR / "run_tau2.py"
    assert cmd[2:] == [
        "worker",
        "--controller",
        "http://127.0.0.1:8321",
        "--slots",
        "3",
        "--worker-id",
        "local-0",
    ]


def test_patch_worker_spawn_replaces_tau2s_spawner(monkeypatch):
    import tau2.runner.controller as controller

    monkeypatch.setattr(controller, "_spawn_worker", controller._spawn_worker)
    original = controller._spawn_worker
    run_tau2.patch_worker_spawn()
    assert controller._spawn_worker is not original
    assert controller._spawn_worker.__wrapped__ is original


def test_patch_worker_spawn_refuses_an_unexpected_signature(monkeypatch):
    import tau2.runner.controller as controller

    monkeypatch.setattr(controller, "_spawn_worker", lambda url, slots: None)
    with pytest.raises(RuntimeError, match="changed"):
        run_tau2.patch_worker_spawn()


def test_patched_spawner_starts_the_launcher(monkeypatch, tmp_path):
    import tau2.runner.controller as controller

    started: list[list[str]] = []

    class FakePopen:
        def __init__(self, cmd, **kwargs):
            started.append(cmd)
            self.kwargs = kwargs

    monkeypatch.setattr(controller, "_spawn_worker", controller._spawn_worker)
    monkeypatch.setattr(run_tau2.subprocess, "Popen", FakePopen)
    run_tau2.patch_worker_spawn()
    proc = controller._spawn_worker("http://127.0.0.1:9", 2, 1, tmp_path)
    proc.kwargs["stdout"].close()
    assert started == [run_tau2.worker_command("http://127.0.0.1:9", 2, 1)]
    assert (tmp_path / "worker_1.log").exists()


# --- NL-assertion judge override --------------------------------------------------------


def test_nl_judge_override(monkeypatch):
    import tau2.evaluator.evaluator_nl_assertions as nl

    monkeypatch.setattr(nl, "DEFAULT_LLM_NL_ASSERTIONS", nl.DEFAULT_LLM_NL_ASSERTIONS)
    monkeypatch.setattr(nl, "DEFAULT_LLM_NL_ASSERTIONS_ARGS", nl.DEFAULT_LLM_NL_ASSERTIONS_ARGS)
    monkeypatch.setenv(run_tau2.NL_JUDGE_ENV, "deepseek/deepseek-flash")
    monkeypatch.setenv(run_tau2.NL_JUDGE_ARGS_ENV, '{"temperature": 0}')
    assert run_tau2.apply_nl_judge_override() == "deepseek/deepseek-flash"
    assert nl.DEFAULT_LLM_NL_ASSERTIONS == "deepseek/deepseek-flash"
    assert nl.DEFAULT_LLM_NL_ASSERTIONS_ARGS == {"temperature": 0}


def test_no_nl_judge_override_by_default(monkeypatch):
    import tau2.evaluator.evaluator_nl_assertions as nl

    monkeypatch.delenv(run_tau2.NL_JUDGE_ENV, raising=False)
    assert run_tau2.apply_nl_judge_override() is None
    assert nl.DEFAULT_LLM_NL_ASSERTIONS == "gpt-5.4-mini-2026-03-17"


def test_env_file_is_loaded_without_overriding(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("DESKPILOT_TEST_A=from-file\nDESKPILOT_TEST_B=from-file\n")
    monkeypatch.setenv("DESKPILOT_TEST_A", "from-shell")
    monkeypatch.delenv("DESKPILOT_TEST_B", raising=False)
    assert run_tau2.load_env_file(env_file) is True
    assert os.environ["DESKPILOT_TEST_A"] == "from-shell"
    assert os.environ["DESKPILOT_TEST_B"] == "from-file"
    monkeypatch.delenv("DESKPILOT_TEST_B")
    assert run_tau2.load_env_file(tmp_path / "missing.env") is False


# --- The real command line, in subprocesses, dry-run only -----------------------------------


def _env_without_keys() -> dict[str, str]:
    """The current environment minus every API key, so a subprocess cannot spend money."""
    return {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}


def _launcher(*args: str) -> subprocess.CompletedProcess:
    env = _env_without_keys()
    env.pop("PYTHONUTF8", None)  # the launcher must switch UTF-8 mode on by itself
    return subprocess.run(
        [sys.executable, str(BENCH_DIR / "run_tau2.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=BENCH_DIR,
        env=env,
        timeout=240,
    )


@pytest.mark.slow
def test_setup_registers_the_agent_in_a_fresh_process():
    probe = (
        "import run_tau2; run_tau2.setup(); "
        "from tau2.registry import registry; import tau2.runner.controller as c; "
        "print(registry.get_agent_factory('deskpilot') is not None, "
        "c._spawn_worker.__module__)"
    )
    out = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        cwd=BENCH_DIR,
        env=_env_without_keys(),
        timeout=180,
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().splitlines()[-1] == "True run_tau2"


@pytest.mark.slow
def test_custom_run_dry_run_selects_the_adapter():
    out = _launcher(
        "run",
        "--domain", "retail",
        "--num-tasks", "2",
        "--agent", "deskpilot",
        "--agent-llm", "deepseek/deepseek-flash",
        "--save-to", "pytest-dry-run-never-written",
        "--dry-run",
    )  # fmt: skip
    assert out.returncode == 0, out.stderr[-2000:]
    config = json.loads(out.stdout[out.stdout.index("{") :])
    assert config["agent"] == "deskpilot"
    assert config["llm_agent"] == "deepseek/deepseek-flash"
    assert config["domain"] == "retail"
    assert config["num_tasks"] == 2


@pytest.mark.slow
def test_released_benchmark_dry_run_selects_the_adapter():
    out = _launcher(
        "run",
        "--benchmark", "text",
        "--language", "en",
        "--domain", "retail",
        "--agent", "deskpilot",
        "--agent-llm", "openai/gpt-5.5",
        "--save-to", "pytest-dry-run-never-written",
        "--dry-run",
        "--json",
    )  # fmt: skip
    assert out.returncode == 0, out.stderr[-2000:]
    assert "text-v1: en × retail; 50 calls" in out.stdout
    plan = json.loads(out.stdout[out.stdout.index("{") :])
    [config] = plan["configs"]
    assert config["agent"] == "deskpilot"
    assert len(config["task_ids"]) == 50
    assert config["llm_user"] == "openai/gpt-5.5"


def test_dry_run_writes_nothing():
    assert not (
        BENCH_DIR / ".tau2-bench" / "data" / "simulations" / "pytest-dry-run-never-written"
    ).exists()
