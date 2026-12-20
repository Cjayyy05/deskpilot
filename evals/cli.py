"""Command line for the golden set.

    uv run --no-sync python -m evals run --agent oracle
    uv run --no-sync python -m evals run --agent always-reply
    uv run --no-sync python -m evals run --agent pipeline --model provider/model-id --dry-run
    uv run --no-sync python -m evals validate

``run`` grades the golden set and writes a scorecard folder under ``evals/results/``.
The fake agents (oracle, always-reply, always-handoff) cost nothing. ``--agent pipeline`` calls a
real model and costs money: it refuses to start unless ``DESKPILOT_SPEND_CAP_USD`` is set, and
``--dry-run`` shows what would run without calling anything.

``validate`` loads every case and checks every expected fact against the policy, the knowledge
base and a freshly built shop database (built in a temporary folder).
"""

from __future__ import annotations

import argparse
import os
import shlex
import sys
import tempfile
from collections import Counter
from pathlib import Path

from evals.cases import EVALS_DIR, Split, load_cases
from evals.fakes import AlwaysHandoffAgent, AlwaysReplyAgent, OracleAgent
from evals.runner import CaseRun, RunStatus, run_golden_set, spend_cap_from_env

DEFAULT_OUT = EVALS_DIR / "results"
FAKE_AGENTS = ("oracle", "always-reply", "always-handoff")


def _splits(choice: str) -> tuple[Split, ...]:
    return {
        "all": (Split.TUNING, Split.HOLDOUT),
        "tuning": (Split.TUNING,),
        "holdout": (Split.HOLDOUT,),
    }[choice]


def _shop_today() -> str:
    from agent.domains.shop.clock import SHOP_TODAY

    return SHOP_TODAY.isoformat()


def _progress(run: CaseRun) -> None:
    g = run.grade
    mark = "ok  " if g and g.passed else ("ERR " if run.status is RunStatus.ERROR else "FAIL")
    print(f"  {mark} {run.case.id}", file=sys.stderr)


def cmd_run(args: argparse.Namespace) -> int:
    cases = load_cases(_splits(args.split))
    if args.ids:
        wanted = {i.strip() for i in args.ids.split(",") if i.strip()}
        unknown = wanted - {c.id for c in cases}
        if unknown:
            print(f"unknown case IDs: {sorted(unknown)}", file=sys.stderr)
            return 2
        cases = [c for c in cases if c.id in wanted]

    real = args.agent == "pipeline"
    if real or args.judge_model:
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:
            pass
    cap = spend_cap_from_env()
    model_name = (args.model or os.environ.get("DESKPILOT_MODEL") or "").strip() if real else None

    counts = Counter(c.split.value for c in cases)
    print(
        f"{len(cases)} cases ({counts.get('tuning', 0)} tuning, "
        f"{counts.get('holdout', 0)} held back), agent {args.agent}"
        + (f", model {model_name}" if model_name else "")
        + (f", judge {args.judge_model}" if args.judge_model else "")
        + (f", spend cap ${cap:.2f}" if cap is not None else ", spend cap none"),
        file=sys.stderr,
    )
    if args.dry_run:
        calls = len(cases) * (2 if args.judge_model else 1)
        print(
            f"dry run: would run {len(cases)} tickets, about {calls} agent runs and judge calls "
            "(each agent run makes several model calls). Nothing was called.",
            file=sys.stderr,
        )
        return 0
    if (real or args.judge_model) and cap is None:
        print(
            "refusing a run that calls a real model without DESKPILOT_SPEND_CAP_USD set. "
            "Set it in .env and get the owner's go-ahead first.",
            file=sys.stderr,
        )
        return 2
    if real and not model_name:
        print(
            "refusing --agent pipeline without a model configured. "
            "Pass --model provider/model-id or set DESKPILOT_MODEL in .env.",
            file=sys.stderr,
        )
        return 2
    if real and "/" not in model_name:
        print(
            f"expected a LiteLLM model string like 'provider/model-id', got {model_name!r}",
            file=sys.stderr,
        )
        return 2
    if args.judge_model and "/" not in args.judge_model:
        print(
            "expected a LiteLLM judge model string like 'provider/model-id', "
            f"got {args.judge_model!r}",
            file=sys.stderr,
        )
        return 2

    if args.agent == "oracle":
        agent = OracleAgent(load_cases())
    elif args.agent == "always-reply":
        agent = AlwaysReplyAgent()
    elif args.agent == "always-handoff":
        agent = AlwaysHandoffAgent()
    else:
        from evals.runner import load_pipeline_agent

        agent = load_pipeline_agent(model_name)

    judge = None
    if args.judge_model:
        from agent.core.models import LiteLLMClient
        from evals.judge import PolicyJudge

        judge = PolicyJudge.for_shop(LiteLLMClient(model=args.judge_model))

    report = run_golden_set(
        agent, cases, spend_cap_usd=cap, judge=judge, on_case=None if args.quiet else _progress
    )
    from evals.scorecard import write_scorecard

    command = "uv run --no-sync python -m evals " + " ".join(
        shlex.quote(a) for a in (args.argv or [])
    )
    files = write_scorecard(report, Path(args.out), command=command, shop_today=_shop_today())
    print(f"scorecard: {files.markdown}")
    print(f"json:      {files.json}")
    if report.stopped_reason:
        print(f"stopped early: {report.stopped_reason}", file=sys.stderr)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    from agent.domains.shop.build_db import build
    from evals.grounding import check_case_grounding, open_db

    cases = load_cases()
    problems = 0
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(args.db) if args.db else build(Path(tmp) / "shop.sqlite")
        db = open_db(db_path)
        try:
            for case in cases:
                for problem in check_case_grounding(db, case):
                    problems += 1
                    print(f"{case.id}: {problem}")
        finally:
            db.close()
    counts = Counter(c.group.value for c in cases)
    print(f"{len(cases)} cases, " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    print("all facts check out" if not problems else f"{problems} problem(s)")
    return 1 if problems else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m evals", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the golden set and write a scorecard")
    run.add_argument("--agent", choices=(*FAKE_AGENTS, "pipeline"), required=True)
    run.add_argument("--model", help="LiteLLM model string for --agent pipeline")
    run.add_argument("--judge-model", help="LiteLLM model string for the judge (costs money)")
    run.add_argument("--split", choices=("all", "tuning", "holdout"), default="all")
    run.add_argument("--ids", help="comma-separated case IDs to run, e.g. GS-R01,GS-H01")
    run.add_argument("--out", default=str(DEFAULT_OUT), help="folder for scorecard folders")
    run.add_argument("--dry-run", action="store_true", help="show the plan; call nothing")
    run.add_argument("--quiet", action="store_true", help="no per-case progress lines")
    run.set_defaults(func=cmd_run)

    val = sub.add_parser("validate", help="check every case against the shop data")
    val.add_argument("--db", help="use this database instead of building a fresh one")
    val.set_defaults(func=cmd_validate)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    args.argv = argv
    if getattr(args, "model", None) and args.agent != "pipeline":
        print("--model is only for --agent pipeline", file=sys.stderr)
        return 2
    return args.func(args)
