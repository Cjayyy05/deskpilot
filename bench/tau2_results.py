"""Read tau2 run output: summarise it, estimate a full run's cost, and save it into results/.

    uv run --no-sync python tau2_results.py summary <tau2 run folder or results.json>
    uv run --no-sync python tau2_results.py save <tau2 run folder> --name <new folder> \
        --command-file command.txt     (or --command "<the exact command>")

`summary` prints the pass rate, tokens and cost of a run, and extrapolates the cost of the full
50-task retail run from it. `save` copies the run into `bench/results/<name>/`, adds
`run-info.json` and `RUN.md` (command, date, versions, models, label, summary), and refuses to
overwrite. Neither makes a model call.

The label comes from what tau2 recorded in `results.json`, not from what anyone says about the
run. See README.md, "How to label results".
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from statistics import mean
from typing import Any

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parent
TAU2_DIR = BENCH_DIR / ".tau2-bench"
RESULTS_DIR = BENCH_DIR / "results"

RETAIL_TASKS = 50
RETAIL_TASKS_WITH_NL_ASSERTIONS = 16  # in the frozen retail_50 subset, English pack
OFFICIAL_USER_LLM = "openai/gpt-5.5"
OFFICIAL_USER_ARGS = {"reasoning_effort": "low"}
OFFICIAL_COMMUNICATE_JUDGE = "gpt-5.5"
OFFICIAL_NL_JUDGE = "gpt-5.4-mini-2026-03-17"
JUDGE_OUTPUT_TOKENS_GUESS = 500

LABEL_OFFICIAL = "tau-bench 2.0 retail, official configuration"
LABEL_BUDGET = "non-standard configuration, not comparable to the leaderboard"


# --- Reading runs ------------------------------------------------------------------


@dataclass
class Sim:
    task_id: str
    trial: int | None
    reward: float | None
    agent_cost: float | None
    user_cost: float | None
    agent_prompt_tokens: int = 0
    agent_completion_tokens: int = 0
    user_prompt_tokens: int = 0
    user_completion_tokens: int = 0
    user_max_prompt_tokens: int = 0
    termination: str | None = None


@dataclass
class Run:
    files: list[Path]
    info: dict[str, Any]
    sims: list[Sim] = field(default_factory=list)


def find_results_files(path: Path) -> list[Path]:
    """`results.json` itself, a run folder holding one, or a benchmark root with cell folders."""
    if path.is_file():
        return [path]
    if (path / "results.json").is_file():
        return [path / "results.json"]
    cells = sorted(path.glob("*/results.json"))
    if not cells:
        raise SystemExit(f"no results.json in {path} or its cell folders")
    return cells


def _sim_from_dict(d: dict[str, Any]) -> Sim:
    reward_info = d.get("reward_info") or None
    sim = Sim(
        task_id=str(d.get("task_id")),
        trial=d.get("trial"),
        reward=None if reward_info is None else reward_info.get("reward"),
        agent_cost=d.get("agent_cost"),
        user_cost=d.get("user_cost"),
        termination=d.get("termination_reason"),
    )
    for m in d.get("messages") or []:
        usage = m.get("usage") or {}
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        if m.get("role") == "assistant":
            sim.agent_prompt_tokens += prompt
            sim.agent_completion_tokens += completion
        elif m.get("role") == "user":
            sim.user_prompt_tokens += prompt
            sim.user_completion_tokens += completion
            sim.user_max_prompt_tokens = max(sim.user_max_prompt_tokens, prompt)
    return sim


def load_run(path: Path) -> Run:
    files = find_results_files(path)
    run = Run(files=files, info={})
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        run.info = run.info or data.get("info") or {}
        sims = data.get("simulations") or []
        if not sims and (f.parent / "simulations").is_dir():
            sims = [
                json.loads(p.read_text(encoding="utf-8"))
                for p in sorted((f.parent / "simulations").glob("*.json"))
            ]
        run.sims.extend(_sim_from_dict(s) for s in sims)
    return run


# --- Summaries ---------------------------------------------------------------------


def _sum_or_none(values: list[float | None]) -> float | None:
    return None if any(v is None for v in values) else sum(v for v in values if v is not None)


def _usd(value: float | None) -> str:
    return "unknown" if value is None else f"${value:,.4f}"


def judge_cost_per_call(model: str, prompt_tokens: int) -> float | None:
    """Rough cost of one NL-assertion judge call, from LiteLLM's price table."""
    try:
        import litellm

        prompt_cost, completion_cost = litellm.cost_per_token(
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=JUDGE_OUTPUT_TOKENS_GUESS,
        )
        return prompt_cost + completion_cost
    except Exception:
        return None


def summarise(
    run: Run, *, full_tasks: int = RETAIL_TASKS, trials: int = 1, nl_judge: str = ""
) -> dict[str, Any]:
    sims = run.sims
    scored = [s for s in sims if s.reward is not None]
    tasks = sorted({s.task_id for s in sims}, key=lambda t: (len(t), t))
    agent_cost = _sum_or_none([s.agent_cost for s in sims])
    user_cost = _sum_or_none([s.user_cost for s in sims])
    n = len(sims)
    per_sim = (
        None
        if n == 0 or agent_cost is None or user_cost is None
        else ((agent_cost + user_cost) / n)
    )
    judge_model = nl_judge or OFFICIAL_NL_JUDGE
    judge_prompt = int(mean(s.user_max_prompt_tokens for s in sims)) if sims else 0
    judge_call = judge_cost_per_call(judge_model, judge_prompt) if judge_prompt else None
    judge_share = RETAIL_TASKS_WITH_NL_ASSERTIONS / RETAIL_TASKS
    judge_full = None if judge_call is None else judge_call * full_tasks * judge_share * trials
    full = None if per_sim is None else per_sim * full_tasks * trials
    return {
        "simulations": n,
        "tasks": tasks,
        "scored": len(scored),
        "unscored": n - len(scored),
        "passed": sum(1 for s in scored if s.reward == 1.0),
        "pass_rate": (mean(s.reward for s in scored) if scored else None),
        "agent_cost_usd": agent_cost,
        "user_cost_usd": user_cost,
        "agent_tokens": {
            "prompt": sum(s.agent_prompt_tokens for s in sims),
            "completion": sum(s.agent_completion_tokens for s in sims),
        },
        "user_tokens": {
            "prompt": sum(s.user_prompt_tokens for s in sims),
            "completion": sum(s.user_completion_tokens for s in sims),
        },
        "estimate": {
            "full_tasks": full_tasks,
            "trials": trials,
            "agent_and_user_usd": full,
            "nl_judge_model": judge_model,
            "nl_judge_prompt_tokens_per_call": judge_prompt,
            "nl_judge_usd": judge_full,
            "total_usd": None if full is None or judge_full is None else full + judge_full,
        },
    }


def format_summary(s: dict[str, Any]) -> str:
    e = s["estimate"]
    rate = "n/a" if s["pass_rate"] is None else f"{s['pass_rate']:.1%}"
    lines = [
        f"Simulations: {s['simulations']} (tasks: {', '.join(s['tasks'])})",
        f"Scored: {s['scored']}, unscored (infrastructure errors): {s['unscored']}",
        f"Passed: {s['passed']} of {s['scored']} scored, mean reward {rate}",
        f"Agent cost: {_usd(s['agent_cost_usd'])}, tokens {s['agent_tokens']}",
        f"User simulator cost: {_usd(s['user_cost_usd'])}, tokens {s['user_tokens']}",
        "",
        f"Estimate for {e['full_tasks']} tasks x {e['trials']} trial(s):",
        f"  agent + user simulator: {_usd(e['agent_and_user_usd'])}"
        " (mean cost per simulation above, times the number of simulations)",
        f"  NL-assertion judge ({e['nl_judge_model']}): {_usd(e['nl_judge_usd'])}"
        f" (rough: {RETAIL_TASKS_WITH_NL_ASSERTIONS} of {RETAIL_TASKS} tasks, one call each,"
        f" ~{e['nl_judge_prompt_tokens_per_call']} prompt tokens per call; tau2 does not"
        " record judge cost)",
        f"  total: {_usd(e['total_usd'])}",
    ]
    return "\n".join(lines)


# --- Labels ------------------------------------------------------------------------


def classify(info: dict[str, Any], *, task_count: int, command: str) -> dict[str, Any]:
    """Which kind of result this is, from what tau2 recorded and the command that ran it."""
    user = info.get("user_info") or {}
    agent = info.get("agent_info") or {}
    judge = ((info.get("communicate_scoring") or {}).get("judge") or {}).get("model")
    departures: list[str] = []
    if info.get("benchmark") is None:
        departures.append("custom run (no --benchmark text): tau2's custom-run defaults")
    if user.get("llm") != OFFICIAL_USER_LLM or (user.get("llm_args") or {}) != OFFICIAL_USER_ARGS:
        departures.append(f"user simulator {user.get('llm')} {user.get('llm_args')}")
    if judge not in (None, OFFICIAL_COMMUNICATE_JUDGE):
        departures.append(f"communication judge {judge}")
    if "--nl-judge-llm" in command:
        departures.append("NL-assertion judge overridden with --nl-judge-llm")

    if departures:
        kind, label = "budget", LABEL_BUDGET
    else:
        kind, label = "official", LABEL_OFFICIAL
    if task_count < RETAIL_TASKS:
        kind = f"smoke-{kind}"
        label = (
            f"smoke test on {task_count} of {RETAIL_TASKS} tasks, not a benchmark result; {label}"
        )

    implementation = agent.get("implementation")
    if implementation == "deskpilot":
        agent_note = (
            "DeskPilot agent core through bench/tau2_adapter.py: a custom agent scaffold "
            "(a leaderboard submission would be type 'custom')"
        )
    elif implementation == "llm_agent":
        agent_note = "tau2 built-in LLMAgent (the baseline)"
    else:
        agent_note = f"agent implementation {implementation!r}"
    notes = []
    if kind.endswith("official"):
        notes.append(
            "One cell (English, retail) of the 18-cell text-v1 frame: tau2 calls this a "
            "requested-scope score, not an overall text-v1 score. tau-bench 2.0 has no text "
            "leaderboard tab yet. Not comparable with 1.x results."
        )
    return {
        "kind": kind,
        "label": label,
        "departures": departures,
        "agent": agent_note,
        "notes": notes,
    }


# --- Saving ------------------------------------------------------------------------


def _git(*args: str, cwd: Path) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=30, check=True
        )
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def build_run_info(run: Run, source: Path, command: str, trials: int) -> dict[str, Any]:
    tasks = {s.task_id for s in run.sims}
    label = classify(run.info, task_count=len(tasks), command=command)
    nl_judge = ""
    if "--nl-judge-llm" in command:
        parts = command.split()
        for i, part in enumerate(parts):
            if part == "--nl-judge-llm" and i + 1 < len(parts):
                nl_judge = parts[i + 1]
            elif part.startswith("--nl-judge-llm="):
                nl_judge = part.split("=", 1)[1]
    status = _git("status", "--porcelain", cwd=REPO_ROOT)
    return {
        "saved_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "command": command,
        "source": str(source),
        "label": label,
        "agent": run.info.get("agent_info"),
        "user_simulator": run.info.get("user_info"),
        "communicate_scoring": run.info.get("communicate_scoring"),
        "nl_assertion_judge": nl_judge or OFFICIAL_NL_JUDGE,
        "benchmark": run.info.get("benchmark"),
        "num_trials": run.info.get("num_trials"),
        "seed": run.info.get("seed"),
        "versions": {
            "tau2": _version("tau2"),
            "tau2_commit": _git("rev-parse", "HEAD", cwd=TAU2_DIR),
            "litellm": _version("litellm"),
            "python": sys.version.split()[0],
            "deskpilot_commit": _git("rev-parse", "HEAD", cwd=REPO_ROOT),
            "deskpilot_uncommitted_changes": None if status is None else bool(status),
        },
        "summary": summarise(run, trials=trials, nl_judge=nl_judge),
    }


def format_run_md(info: dict[str, Any]) -> str:
    label = info["label"]
    agent = info["agent"] or {}
    user = info["user_simulator"] or {}
    lines = [
        f"# {label['label']}",
        "",
        f"- Agent: {label['agent']}",
        f"- Agent model: {agent.get('llm')} {agent.get('llm_args')}",
        f"- User simulator: {user.get('llm')} {user.get('llm_args')}",
        f"- NL-assertion judge: {info['nl_assertion_judge']}",
        f"- Trials: {info['num_trials']}, seed: {info['seed']}",
        f"- Saved: {info['saved_at_utc']}",
        f"- tau2 {info['versions']['tau2']} at commit {info['versions']['tau2_commit']}, "
        f"LiteLLM {info['versions']['litellm']}, Python {info['versions']['python']}",
        f"- DeskPilot commit: {info['versions']['deskpilot_commit']}"
        + (
            " (with uncommitted changes)"
            if info["versions"]["deskpilot_uncommitted_changes"]
            else ""
        ),
    ]
    if label["departures"]:
        lines.append(
            f"- Departures from the official configuration: {'; '.join(label['departures'])}"
        )
    lines += [f"- Note: {n}" for n in label["notes"]]
    lines += ["", "## Command", "", "```", info["command"], "```", "", "## Summary", "", "```"]
    lines += [format_summary(info["summary"]), "```", ""]
    lines.append("Generated by `tau2_results.py save`. Do not edit by hand.")
    return "\n".join(lines) + "\n"


def save(
    source: Path, name: str, command: str, trials: int, results_dir: Path | None = None
) -> Path:
    if not command.strip():
        raise SystemExit("--command is required: the exact command that produced the run")
    target = (results_dir or RESULTS_DIR) / name
    if target.exists():
        raise SystemExit(f"{target} already exists; choose another --name")
    run = load_run(source)
    info = build_run_info(run, source, command, trials)
    root = source if source.is_dir() else source.parent
    shutil.copytree(root, target / "tau2-output")
    (target / "run-info.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    (target / "RUN.md").write_text(format_run_md(info), encoding="utf-8")
    return target


# --- Command line ------------------------------------------------------------------


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_sum = sub.add_parser("summary", help="Pass rate, tokens, cost and a full-run estimate")
    p_sum.add_argument("path", type=Path)
    p_sum.add_argument("--full-tasks", type=int, default=RETAIL_TASKS)
    p_sum.add_argument("--trials", type=int, default=1, help="Trials planned for the full run")
    p_sum.add_argument("--nl-judge-llm", default="", help="If the full run will override it")
    p_save = sub.add_parser("save", help="Copy a run into results/ with its metadata")
    p_save.add_argument("path", type=Path)
    p_save.add_argument("--name", required=True)
    given = p_save.add_mutually_exclusive_group(required=True)
    given.add_argument("--command", help="The exact command that produced the run")
    given.add_argument(
        "--command-file", type=Path, help="A text file holding that command (easier in PowerShell)"
    )
    p_save.add_argument("--trials", type=int, default=1)
    args = parser.parse_args(argv)

    if args.cmd == "summary":
        run = load_run(args.path)
        print(
            format_summary(
                summarise(
                    run, full_tasks=args.full_tasks, trials=args.trials, nl_judge=args.nl_judge_llm
                )
            )
        )
    else:
        command = args.command
        if args.command_file is not None:
            command = args.command_file.read_text(encoding="utf-8-sig").strip()
        target = save(args.path, args.name, command, args.trials)
        print(f"Saved to {target}")
        print((target / "RUN.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
