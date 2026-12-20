"""The `tau2` command, with the DeskPilot agent registered as `--agent deskpilot`.

Use it exactly like `tau2`; every argument is passed through. For example:

    uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail \
        --agent deskpilot --agent-llm openai/gpt-5.5 --save-to my-run --dry-run

Why a launcher: tau2 2.0.0 has no plugin hook. `--agent` only accepts names already in
`tau2.registry.registry` when the argument parser is built, and released benchmark runs
(`--benchmark text`) execute every simulation in a separate worker process started as
`python -m tau2.runner.worker`. So this launcher:

1. registers `deskpilot` before tau2 builds its parser;
2. makes tau2 start its workers through this file (`run_tau2.py worker ...`), so the agent is
   registered there too;
3. on Windows, restarts itself in Python's UTF-8 mode, because tau2 reads its data files with
   the default encoding, which is cp1252 on Windows and fails on them;
4. loads API keys from the repo-root `.env` (variables already set in the shell win);
5. optionally swaps the natural-language assertion judge, which tau2 hard-codes to
   `gpt-5.4-mini-2026-03-17` with no command-line flag. Pass `--nl-judge-llm MODEL` and
   optionally `--nl-judge-llm-args JSON`. Any run that uses this is non-standard.

The built-in agents (`--agent llm_agent`, the baseline) work through this launcher unchanged.
"""

from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parent

NL_JUDGE_ENV = "DESKPILOT_TAU2_NL_JUDGE_LLM"
NL_JUDGE_ARGS_ENV = "DESKPILOT_TAU2_NL_JUDGE_LLM_ARGS"


def _prepend_pythonpath(paths: list[Path]) -> None:
    """Make `import agent` and `import tau2_adapter` work here and in child processes."""
    for p in reversed(paths):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    current = [x for x in os.environ.get("PYTHONPATH", "").split(os.pathsep) if x]
    wanted = [str(p) for p in paths if str(p) not in current]
    os.environ["PYTHONPATH"] = os.pathsep.join(wanted + current)


def pop_option(argv: list[str], name: str) -> tuple[list[str], str | None]:
    """Remove `name VALUE` or `name=VALUE` from argv. Returns the new argv and the value."""
    out: list[str] = []
    value: str | None = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == name:
            if i + 1 >= len(argv):
                raise SystemExit(f"{name} needs a value")
            value = argv[i + 1]
            i += 2
            continue
        if arg.startswith(name + "="):
            value = arg.split("=", 1)[1]
            i += 1
            continue
        out.append(arg)
        i += 1
    return out, value


def option_value(argv: list[str], name: str) -> str | None:
    return pop_option(argv, name)[1]


def check_deskpilot_args(argv: list[str]) -> None:
    """Fail early, before any task starts, on arguments the adapter cannot use."""
    if option_value(argv, "--agent") != "deskpilot":
        return
    llm = option_value(argv, "--agent-llm")
    if not llm or "/" not in llm:
        raise SystemExit(
            "--agent deskpilot needs --agent-llm as a LiteLLM string with a provider, "
            "for example openai/gpt-5.5 or deepseek/deepseek-flash"
        )
    if "--audio-native" in argv:
        raise SystemExit("--agent deskpilot is a text agent; drop --audio-native")


def apply_nl_judge_override() -> str | None:
    """Swap tau2's NL-assertion judge model if the environment asks for it."""
    model = os.environ.get(NL_JUDGE_ENV)
    if not model:
        return None
    import tau2.evaluator.evaluator_nl_assertions as nl

    nl.DEFAULT_LLM_NL_ASSERTIONS = model
    raw_args = os.environ.get(NL_JUDGE_ARGS_ENV)
    if raw_args:
        nl.DEFAULT_LLM_NL_ASSERTIONS_ARGS = json.loads(raw_args)
    return model


def load_env_file(path: Path) -> bool:
    """Load keys from `path` without overriding variables already set. tau2 would also find
    the repo-root `.env` by walking up from its own folder, but only by accident of layout."""
    if not path.is_file():
        return False
    from dotenv import load_dotenv

    load_dotenv(path, override=False)
    return True


def worker_command(controller_url: str, slots: int, index: int) -> list[str]:
    """The command tau2's controller should use to start worker `index`."""
    return [
        sys.executable,
        str(Path(__file__).resolve()),
        "worker",
        "--controller",
        controller_url,
        "--slots",
        str(slots),
        "--worker-id",
        f"local-{index}",
    ]


def patch_worker_spawn() -> None:
    """Start tau2's worker processes through this launcher instead of `-m tau2.runner.worker`.

    Replaces `tau2.runner.controller._spawn_worker`, a private function. The signature is
    checked so a tau2 upgrade that changes it fails loudly instead of silently.
    """
    import tau2.runner.controller as controller

    original = controller._spawn_worker
    expected = ["controller_url", "slots", "index", "log_dir"]
    actual = list(inspect.signature(original).parameters)
    if actual != expected:
        raise RuntimeError(
            f"tau2.runner.controller._spawn_worker changed: {actual} (expected {expected}). "
            "Update run_tau2.patch_worker_spawn for this tau2 version."
        )

    def spawn(controller_url: str, slots: int, index: int, log_dir: Path) -> subprocess.Popen:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"worker_{index}.log"
        log_file = open(log_path, "w")  # noqa: SIM115 - the child process owns it, as in tau2
        cmd = worker_command(controller_url, slots, index)
        controller.logger.info(f"Spawning worker {index}: {' '.join(cmd)} (log: {log_path})")
        return subprocess.Popen(
            cmd, stdout=log_file, stderr=subprocess.STDOUT, env=os.environ.copy()
        )

    spawn.__wrapped__ = original  # type: ignore[attr-defined]
    controller._spawn_worker = spawn


def setup() -> None:
    """Everything this launcher does to tau2, without running it. Tests call this."""
    _prepend_pythonpath([REPO_ROOT, BENCH_DIR])
    load_env_file(REPO_ROOT / ".env")
    import tau2_adapter

    tau2_adapter.register()
    patch_worker_spawn()
    model = apply_nl_judge_override()
    if model:
        print(
            f"[run_tau2] NL-assertion judge overridden to {model}: "
            "non-standard configuration, not comparable to the leaderboard.",
            file=sys.stderr,
        )


def _restart_in_utf8_mode() -> int:
    env = dict(os.environ, PYTHONUTF8="1")
    return subprocess.call([sys.executable, *sys.argv], env=env)


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if os.name == "nt" and not sys.flags.utf8_mode:
        raise SystemExit(_restart_in_utf8_mode())

    argv, nl_model = pop_option(argv, "--nl-judge-llm")
    argv, nl_args = pop_option(argv, "--nl-judge-llm-args")
    if nl_args is not None and nl_model is None:
        raise SystemExit("--nl-judge-llm-args needs --nl-judge-llm")
    if nl_model:
        os.environ[NL_JUDGE_ENV] = nl_model
        if nl_args:
            json.loads(nl_args)  # fail now on bad JSON, not inside a worker
            os.environ[NL_JUDGE_ARGS_ENV] = nl_args
    check_deskpilot_args(argv)

    setup()

    from tau2.cli import main as tau2_main

    sys.argv = ["tau2", *argv]
    tau2_main()


if __name__ == "__main__":
    main()
