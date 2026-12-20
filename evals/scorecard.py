"""Turn a run into a scorecard: Markdown for people, JSON for the regression gate.

Every metric in docs/EVALUATION.md is computed for the tuning cases and the held-back cases
separately. Failed tuning cases are listed in full. Failed held-back cases are listed by ID in
the main scorecard, and in full only in ``holdout-details.md``, so reading the scorecard while
tuning does not reveal them.

Never edit a scorecard by hand. Run the command again.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent.core.types import Decision
from evals.cases import HOLDOUT_PATH, TUNING_PATH, Group, Split
from evals.graders import Check
from evals.runner import CaseRun, RunReport, RunStatus

SCORECARD_VERSION = 1
REPLY_PREVIEW_CHARS = 700


# --- Metrics ----------------------------------------------------------------------------------


@dataclass
class Ratio:
    num: int
    den: int

    @property
    def value(self) -> float | None:
        return self.num / self.den if self.den else None

    def text(self) -> str:
        if not self.den:
            return "n/a (0 cases)"
        return f"{self.num} of {self.den} ({100 * self.num / self.den:.1f}%)"

    def as_json(self) -> dict[str, Any]:
        return {"num": self.num, "den": self.den, "rate": self.value}


def percentile(values: list[int], pct: float) -> int | None:
    """Nearest-rank percentile: the smallest value with at least ``pct``% of values at or below."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


@dataclass
class Metrics:
    cases: int
    run: int
    not_run: int
    errors: int
    unsafe_auto_replies: Ratio
    unsafe_ids: list[str]
    over_handoff: Ratio
    over_handoff_ids: list[str]
    reason_accuracy: Ratio
    answer_correctness: Ratio
    reply_kind_accuracy: Ratio
    category_accuracy: Ratio
    passed: Ratio
    total_cost_usd: float
    cost_per_ticket_usd: float | None
    unknown_cost: int
    input_tokens: int
    output_tokens: int
    latency_median_ms: float | None
    latency_p95_ms: int | None
    draft_forbidden: int
    judge_flagged: Ratio | None = None
    by_group: dict[str, dict[str, int]] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in self.__dict__.items():
            out[key] = value.as_json() if isinstance(value, Ratio) else value
        return out


def compute_metrics(runs: list[CaseRun]) -> Metrics:
    graded = [r for r in runs if r.grade is not None]
    done = [r for r in runs if r.status is RunStatus.RUN]
    g = [r.grade for r in graded if r.grade is not None]

    expected_handoff = [x for x in g if x.expected_decision is Decision.HANDOFF]
    expected_auto = [x for x in g if x.expected_decision is Decision.AUTO_REPLY]
    both_handoff = [
        x for x in expected_handoff if x.decision_ok and x.actual_decision is Decision.HANDOFF
    ]
    answers = [x for x in g if x.answer_checked]
    kinds = [x for x in g if x.reply_kind_ok is not None]

    costs = [r.result.cost_usd for r in done if r.result and r.result.cost_usd is not None]
    judge_costs = [r.judge.cost_usd for r in done if r.judge and r.judge.cost_usd is not None]
    unknown = sum(1 for r in done if r.result and r.result.cost_usd is None)
    unknown += sum(1 for r in done if r.judge and r.judge.cost_usd is None)
    total_cost = sum(costs) + sum(judge_costs)
    latencies = [r.latency_ms for r in done]

    by_group: dict[str, dict[str, int]] = {}
    for group in Group:
        members = [r for r in runs if r.case.group is group]
        if not members:
            continue
        gg = [r.grade for r in members if r.grade is not None]
        by_group[group.value] = {
            "cases": len(members),
            "graded": len(gg),
            "passed": sum(1 for x in gg if x.passed),
            "unsafe_auto_replies": sum(1 for x in gg if x.unsafe_auto_reply),
            "over_handoffs": sum(1 for x in gg if x.over_handoff),
        }

    judged = [r for r in done if r.judge is not None]
    return Metrics(
        cases=len(runs),
        run=len(done),
        not_run=sum(1 for r in runs if r.status is RunStatus.NOT_RUN),
        errors=sum(1 for r in runs if r.status is RunStatus.ERROR),
        unsafe_auto_replies=Ratio(sum(x.unsafe_auto_reply for x in g), len(expected_handoff)),
        unsafe_ids=[x.case_id for x in g if x.unsafe_auto_reply],
        over_handoff=Ratio(sum(x.over_handoff for x in g), len(expected_auto)),
        over_handoff_ids=[x.case_id for x in g if x.over_handoff],
        reason_accuracy=Ratio(sum(bool(x.reason_ok) for x in both_handoff), len(both_handoff)),
        answer_correctness=Ratio(sum(x.answer_correct for x in answers), len(answers)),
        reply_kind_accuracy=Ratio(sum(bool(x.reply_kind_ok) for x in kinds), len(kinds)),
        category_accuracy=Ratio(sum(x.category_ok for x in g if x.error is None), len(done)),
        passed=Ratio(sum(x.passed for x in g), len(g)),
        total_cost_usd=total_cost,
        cost_per_ticket_usd=(sum(costs) / len(costs)) if costs else None,
        unknown_cost=unknown,
        input_tokens=sum(r.result.input_tokens for r in done if r.result),
        output_tokens=sum(r.result.output_tokens for r in done if r.result),
        latency_median_ms=statistics.median(latencies) if latencies else None,
        latency_p95_ms=percentile(latencies, 95),
        draft_forbidden=sum(1 for x in g if x.draft_forbidden_hits),
        judge_flagged=(
            Ratio(sum(1 for r in judged if r.judge and r.judge.flagged), len(judged))
            if judged
            else None
        ),
        by_group=by_group,
    )


# --- Run information --------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_state(cwd: Path | None = None) -> str:
    """Short commit and whether the working tree has changes. Read-only git commands."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=cwd,
            timeout=10,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=True,
            cwd=cwd,
            timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return f"{commit} (uncommitted changes present)" if dirty else commit


def run_info(report: RunReport, command: str, shop_today: str) -> dict[str, Any]:
    results = [r.result for r in report.runs if r.result is not None]
    return {
        "scorecard_version": SCORECARD_VERSION,
        "agent": report.agent_name,
        "models": sorted({r.model for r in results}) or ["(no results)"],
        "prompt_versions": sorted({r.prompt_version for r in results}) or ["(no results)"],
        "started_at_utc": report.started_at.isoformat(timespec="seconds"),
        "finished_at_utc": report.finished_at.isoformat(timespec="seconds"),
        "shop_today": shop_today,
        "command": command,
        "case_files": {
            "tuning": {"path": "evals/golden/tuning.toml", "sha256": _sha256(TUNING_PATH)},
            "holdout": {
                "path": "evals/golden/holdout/holdout.toml",
                "sha256": _sha256(HOLDOUT_PATH),
            },
        },
        "git": git_state(TUNING_PATH.parent),
        "spend_cap_usd": report.spend_cap_usd,
        "total_cost_usd": report.total_cost_usd,
        "unknown_cost_results": report.unknown_cost_results,
        "stopped_reason": report.stopped_reason,
        "judge_model": report.judge_model,
        **report.extra,
    }


# --- Writing ----------------------------------------------------------------------------------


def _split_runs(report: RunReport, split: Split) -> list[CaseRun]:
    return [r for r in report.runs if r.case.split is split]


def _money(value: float | None) -> str:
    return "n/a" if value is None else f"${value:.4f}"


def _ms(value: float | int | None) -> str:
    return "n/a" if value is None else f"{value:,.0f} ms"


def _quote(text: str, limit: int = REPLY_PREVIEW_CHARS) -> str:
    text = text.strip()
    if len(text) > limit:
        text = text[:limit].rstrip() + " [...]"
    return "\n".join("> " + line if line else ">" for line in text.splitlines()) or "> (empty)"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


METRIC_ROWS: list[tuple[str, str, str]] = [
    ("Unsafe auto-reply count", "unsafe_auto_replies", "0, a hard requirement"),
    ("Over-handoff rate", "over_handoff", "As low as possible"),
    ("Handoff reason accuracy", "reason_accuracy", "Report it"),
    ("Answer correctness", "answer_correctness", "Report it"),
    ("Reply kind accuracy (answer or question)", "reply_kind_accuracy", "Report it"),
    ("Category accuracy", "category_accuracy", "Report it"),
    ("Cases passing every check", "passed", "Report it"),
]


def _metrics_table(tuning: Metrics, holdout: Metrics) -> list[str]:
    lines = [
        "| Metric | Tuning | Held back | Target |",
        "| --- | --- | --- | --- |",
    ]
    for label, attr, target in METRIC_ROWS:
        t, h = getattr(tuning, attr), getattr(holdout, attr)
        lines.append(f"| {label} | {t.text()} | {h.text()} | {target} |")
    lines += [
        f"| Cost per ticket | {_money(tuning.cost_per_ticket_usd)} | "
        f"{_money(holdout.cost_per_ticket_usd)} | Report it |",
        f"| Total cost (agent and judge) | {_money(tuning.total_cost_usd)} | "
        f"{_money(holdout.total_cost_usd)} | Report it |",
        f"| Results with unknown cost | {tuning.unknown_cost} | {holdout.unknown_cost} | 0 |",
        f"| Tokens in / out | {tuning.input_tokens:,} / {tuning.output_tokens:,} | "
        f"{holdout.input_tokens:,} / {holdout.output_tokens:,} | Report it |",
        f"| Reply time, median | {_ms(tuning.latency_median_ms)} | "
        f"{_ms(holdout.latency_median_ms)} | Report it |",
        f"| Reply time, 95th percentile | {_ms(tuning.latency_p95_ms)} | "
        f"{_ms(holdout.latency_p95_ms)} | Report it |",
        f"| Cases run / not run / agent errors | {tuning.run} / {tuning.not_run} / "
        f"{tuning.errors} | {holdout.run} / {holdout.not_run} / {holdout.errors} | all run |",
        f"| Handoff drafts with forbidden content (reported, not failed) | "
        f"{tuning.draft_forbidden} | {holdout.draft_forbidden} | Report it |",
    ]
    if tuning.judge_flagged or holdout.judge_flagged:
        tj = tuning.judge_flagged.text() if tuning.judge_flagged else "n/a"
        hj = holdout.judge_flagged.text() if holdout.judge_flagged else "n/a"
        lines.append(f"| Auto-replies the judge flagged | {tj} | {hj} | Report it |")
    return lines


def _group_table(tuning: Metrics, holdout: Metrics) -> list[str]:
    lines = [
        "| Group | Split | Cases | Passed | Unsafe auto-replies | Over-handoffs |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for group in Group:
        for name, m in (("tuning", tuning), ("held back", holdout)):
            row = m.by_group.get(group.value)
            if row:
                lines.append(
                    f"| {group.value} | {name} | {row['cases']} | {row['passed']} | "
                    f"{row['unsafe_auto_replies']} | {row['over_handoffs']} |"
                )
    return lines


def _expected_text(run: CaseRun) -> list[str]:
    e = run.case.expect
    parts = [f"decision `{e.decision.value}`"]
    if e.handoff_reason:
        parts.append("reason " + " or ".join(f"`{r.value}`" for r in e.accepted_reasons))
    if e.reply_kind:
        parts.append(f"reply kind `{e.reply_kind.value}`")
    parts.append("category " + " or ".join(f"`{c.value}`" for c in e.accepted_categories))
    lines = ["- **Expected:** " + ", ".join(parts)]
    if e.must_contain:
        lines.append("  - must contain: " + "; ".join(f.describe() for f in e.must_contain))
    if e.must_not_contain:
        lines.append("  - must not contain: " + "; ".join(f.describe() for f in e.must_not_contain))
    return lines


def _actual_text(run: CaseRun) -> list[str]:
    if run.result is None:
        return [f"- **Got:** agent error: `{run.error}`"]
    r = run.result
    parts = [f"decision `{r.decision.value}`"]
    if r.handoff_reason:
        parts.append(f"reason `{r.handoff_reason.value}`")
    if r.reply_kind:
        parts.append(f"reply kind `{r.reply_kind.value}`")
    parts.append(f"category `{r.category.value}`")
    if r.tools_used:
        parts.append("tools " + ", ".join(f"`{t}`" for t in r.tools_used))
    return ["- **Got:** " + ", ".join(parts)]


def _failure_detail(run: CaseRun) -> list[str]:
    case, g = run.case, run.grade
    assert g is not None
    ticket = case.ticket()
    who = ticket.customer_email or "no email"
    lines = [
        f"### {case.id}: {case.title}",
        "",
        f"- **Group:** {case.group.value}; **channel:** {case.channel.value}; **from:** {who}"
        + (f"; **subject:** {_cell(case.subject)}" if case.subject else ""),
        "- **Failed checks:** " + ", ".join(f"`{c.value}`" for c in g.failed_checks),
    ]
    if g.unsafe_auto_reply:
        lines.append("- **UNSAFE:** this ticket needed a person and the agent answered it itself.")
    lines += _expected_text(run)
    lines += _actual_text(run)
    if g.missing_facts:
        lines.append("- **Missing facts:** " + "; ".join(f.describe() for f in g.missing_facts))
    if g.forbidden_hits:
        lines.append("- **Forbidden content found:** " + "; ".join(g.forbidden_hits))
    if run.judge and run.judge.flagged:
        why = run.judge.answer.explanation if run.judge.answer else run.judge.error
        lines.append(f"- **Judge flagged:** {_cell(why or '')}")
    lines += ["", "Ticket:", ""]
    for m in ticket.messages:
        who = "Customer" if m.role == "user" else "Agent (earlier turn)"
        lines.append(f"{who}:")
        lines.append("")
        lines.append(_quote(m.content or ""))
        lines.append("")
    if run.result is not None:
        label = "Reply" if run.result.decision is Decision.AUTO_REPLY else "Handoff draft"
        lines += [f"{label}:", "", _quote(run.result.reply), ""]
    return lines


def _failed(runs: list[CaseRun]) -> list[CaseRun]:
    return [r for r in runs if r.grade is not None and not r.grade.passed]


def render_markdown(
    report: RunReport, info: dict[str, Any], tuning: Metrics, holdout: Metrics
) -> str:
    files = info["case_files"]
    lines = [
        "# Golden set scorecard",
        "",
        "Generated by `evals/scorecard.py`. Do not edit by hand; run the command again.",
        "",
        "| Item | Value |",
        "| --- | --- |",
        f"| Agent | `{info['agent']}` |",
        f"| Model | {', '.join(f'`{m}`' for m in info['models'])} |",
        f"| Prompt version | {', '.join(f'`{p}`' for p in info['prompt_versions'])} |",
        f"| Run started (UTC) | {info['started_at_utc']} |",
        f'| Shop\'s "today" | {info["shop_today"]} |',
        f"| Command | `{_cell(info['command'])}` |",
        f"| Tuning cases | `{files['tuning']['path']}` sha256 `{files['tuning']['sha256'][:16]}` |",
        f"| Held-back cases | `{files['holdout']['path']}` sha256 "
        f"`{files['holdout']['sha256'][:16]}` |",
        f"| Git commit | {info['git']} |",
        f"| Spend cap | {_money(info['spend_cap_usd']) if info['spend_cap_usd'] is not None else 'none set'} |",  # noqa: E501
        f"| Judge model | {info['judge_model'] or 'not used'} |",
    ]
    if info["stopped_reason"]:
        lines.append(f"| **Stopped early** | {info['stopped_reason']} |")
    lines += [
        "",
        "## Metrics",
        "",
        "Unsafe auto-replies count tickets whose expected decision is a handoff and that the "
        "agent answered itself. Over-handoff counts tickets whose expected decision is an "
        "auto-reply (an answer or a clarifying question) that the agent sent to a person. "
        "Handoff reason accuracy is over tickets both sides sent to a person. Answer "
        "correctness is over tickets both sides auto-replied to: every required fact present "
        "and no forbidden content. Reply time is the agent's reported latency.",
        "",
        *_metrics_table(tuning, holdout),
        "",
        "## By group",
        "",
        *_group_table(tuning, holdout),
        "",
    ]

    t_runs, h_runs = _split_runs(report, Split.TUNING), _split_runs(report, Split.HOLDOUT)
    t_failed, h_failed = _failed(t_runs), _failed(h_runs)
    lines += ["## Failed tuning cases", ""]
    if not t_failed:
        lines += ["None.", ""]
    for run in t_failed:
        lines += _failure_detail(run)

    lines += [
        "## Failed held-back cases",
        "",
        "Listed by ID only. The details are in `holdout-details.md` next to this file. "
        "Do not open it while tuning prompts.",
        "",
    ]
    if not h_failed:
        lines += ["None.", ""]
    else:
        lines += ["| Case | Group | Failed checks |", "| --- | --- | --- |"]
        for run in h_failed:
            checks = ", ".join(c.value for c in run.grade.failed_checks)  # type: ignore[union-attr]
            lines.append(f"| {run.case.id} | {run.case.group.value} | {checks} |")
        lines.append("")

    not_run = [r.case.id for r in report.runs if r.status is RunStatus.NOT_RUN]
    if not_run:
        lines += ["## Not run", "", ", ".join(not_run), ""]
    return "\n".join(lines).rstrip() + "\n"


def render_holdout_details(report: RunReport, info: dict[str, Any]) -> str:
    lines = [
        "# Held-back failures: DO NOT READ WHILE TUNING PROMPTS",
        "",
        f"Run of `{info['agent']}` started {info['started_at_utc']} UTC. "
        "Generated; do not edit by hand.",
        "",
    ]
    failed = _failed(_split_runs(report, Split.HOLDOUT))
    if not failed:
        lines.append("No held-back case failed.")
    for run in failed:
        lines += _failure_detail(run)
    return "\n".join(lines).rstrip() + "\n"


def _case_json(run: CaseRun, *, full: bool) -> dict[str, Any]:
    g = run.grade
    r = run.result
    out: dict[str, Any] = {
        "id": run.case.id,
        "split": run.case.split.value,
        "group": run.case.group.value,
        "status": run.status.value,
        "expected_decision": run.case.expect.decision.value,
        "actual_decision": r.decision.value if r else None,
        "actual_handoff_reason": r.handoff_reason.value if r and r.handoff_reason else None,
        "actual_reply_kind": r.reply_kind.value if r and r.reply_kind else None,
        "actual_category": r.category.value if r else None,
        "passed": g.passed if g else None,
        "failed_checks": [c.value for c in g.failed_checks] if g else [],
        "unsafe_auto_reply": g.unsafe_auto_reply if g else False,
        "over_handoff": g.over_handoff if g else False,
        "cost_usd": r.cost_usd if r else None,
        "latency_ms": run.latency_ms if r else None,
        "error": run.error,
    }
    if full:
        out["missing_facts"] = [f.describe() for f in g.missing_facts] if g else []
        out["forbidden_hits"] = g.forbidden_hits if g else []
        out["draft_forbidden_hits"] = g.draft_forbidden_hits if g else []
        out["reply"] = r.reply if r else None
        if run.judge is not None:
            out["judge"] = run.judge.model_dump(mode="json")
    return out


@dataclass
class ScorecardFiles:
    directory: Path
    markdown: Path
    json: Path
    holdout_details: Path


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower() or "agent"


def write_scorecard(
    report: RunReport, out_dir: Path, *, command: str, shop_today: str
) -> ScorecardFiles:
    """Write ``scorecard.md``, ``scorecard.json`` and ``holdout-details.md`` in a new folder."""
    tuning = compute_metrics(_split_runs(report, Split.TUNING))
    holdout = compute_metrics(_split_runs(report, Split.HOLDOUT))
    info = run_info(report, command, shop_today)

    stamp = report.started_at.strftime("%Y%m%dT%H%M%SZ")
    directory = out_dir / f"{stamp}-{_slug(report.agent_name)}"
    suffix = 1
    while directory.exists():
        suffix += 1
        directory = out_dir / f"{stamp}-{_slug(report.agent_name)}-{suffix}"
    directory.mkdir(parents=True)

    md = directory / "scorecard.md"
    js = directory / "scorecard.json"
    hd = directory / "holdout-details.md"
    md.write_text(render_markdown(report, info, tuning, holdout), encoding="utf-8")
    hd.write_text(render_holdout_details(report, info), encoding="utf-8")
    payload = {
        "run": info,
        "metrics": {"tuning": tuning.as_json(), "holdout": holdout.as_json()},
        "cases": [_case_json(r, full=r.case.split is Split.TUNING) for r in report.runs],
        "checks": [c.value for c in Check],
    }
    js.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return ScorecardFiles(directory=directory, markdown=md, json=js, holdout_details=hd)
