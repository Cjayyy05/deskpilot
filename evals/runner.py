"""Run the golden set against any agent and grade every case.

The agent is any ``Callable[[TicketInput], TicketResult]``: the real shop pipeline, or a fake.
This module never imports the pipeline. ``load_pipeline_agent`` does, inside the function, only
when a real run is asked for.

Spending: the runner adds up ``cost_usd`` from every result (and every judge call) and stops
before the next ticket once the total reaches the cap from ``DESKPILOT_SPEND_CAP_USD``. The last
ticket before the stop can take the total slightly over the cap. If a cap is set and a result
reports no cost, the runner stops too, because it can no longer tell how much has been spent.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

from agent.core.types import Decision, ModelClient, TicketInput, TicketResult
from evals.cases import GoldenCase
from evals.graders import Grade, grade

if TYPE_CHECKING:
    from evals.judge import JudgeVerdict, PolicyJudge

SPEND_CAP_ENV = "DESKPILOT_SPEND_CAP_USD"

Agent = Callable[[TicketInput], TicketResult]


class RunStatus(StrEnum):
    RUN = "run"
    ERROR = "error"
    NOT_RUN = "not_run"


@dataclass
class CaseRun:
    case: GoldenCase
    status: RunStatus
    result: TicketResult | None = None
    error: str | None = None
    wall_ms: int = 0
    grade: Grade | None = None
    judge: JudgeVerdict | None = None

    @property
    def latency_ms(self) -> int:
        """The agent's own latency if it reported one, else the time the call took here."""
        if self.result is not None and self.result.latency_ms > 0:
            return self.result.latency_ms
        return self.wall_ms


@dataclass
class RunReport:
    agent_name: str
    runs: list[CaseRun]
    started_at: datetime
    finished_at: datetime
    spend_cap_usd: float | None
    total_cost_usd: float
    unknown_cost_results: int
    stopped_reason: str | None = None
    judge_model: str | None = None
    extra: dict[str, str] = field(default_factory=dict)


def spend_cap_from_env(environ: Mapping[str, str] | None = None) -> float | None:
    """The cap in US dollars, or None if the variable is unset or empty."""
    env = os.environ if environ is None else environ
    raw = (env.get(SPEND_CAP_ENV) or "").strip()
    if not raw:
        return None
    try:
        cap = float(raw)
    except ValueError as exc:
        raise ValueError(f"{SPEND_CAP_ENV} must be a number of US dollars, got {raw!r}") from exc
    if cap < 0:
        raise ValueError(f"{SPEND_CAP_ENV} must not be negative, got {raw!r}")
    return cap


def run_golden_set(
    agent: Agent,
    cases: Sequence[GoldenCase],
    *,
    agent_name: str | None = None,
    spend_cap_usd: float | None | Literal["env"] = "env",
    judge: PolicyJudge | None = None,
    on_case: Callable[[CaseRun], None] | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> RunReport:
    """Run every case through ``agent``, grade it, and stop at the spending cap."""
    cap = spend_cap_from_env() if spend_cap_usd == "env" else spend_cap_usd
    started = datetime.now(UTC)
    spent = 0.0
    unknown = 0
    stopped: str | None = None
    runs: list[CaseRun] = []

    for case in cases:
        if stopped is None and cap is not None and spent >= cap:
            stopped = f"spend cap reached: ${spent:.4f} recorded, cap ${cap:.4f}"
        if stopped is not None:
            runs.append(CaseRun(case=case, status=RunStatus.NOT_RUN))
            continue

        ticket = case.ticket()
        t0 = clock()
        try:
            result = agent(ticket)
            if not isinstance(result, TicketResult):
                raise TypeError(f"agent returned {type(result).__name__}, not TicketResult")
            if result.ticket_id != ticket.ticket_id:
                raise ValueError(f"agent answered ticket {result.ticket_id!r}")
        except Exception as exc:  # noqa: BLE001 - an agent failure is a graded outcome
            wall = int((clock() - t0) * 1000)
            run = CaseRun(
                case=case,
                status=RunStatus.ERROR,
                error=f"{type(exc).__name__}: {exc}",
                wall_ms=wall,
            )
            run.grade = grade(case, None, run.error)
            runs.append(run)
            if on_case:
                on_case(run)
            continue
        wall = int((clock() - t0) * 1000)

        if result.cost_usd is None:
            unknown += 1
        else:
            spent += result.cost_usd
        run = CaseRun(case=case, status=RunStatus.RUN, result=result, wall_ms=wall)
        run.grade = grade(case, result)

        if judge is not None and result.decision is Decision.AUTO_REPLY:
            run.judge = judge.judge(case, result)
            if run.judge.cost_usd is None:
                unknown += 1
            else:
                spent += run.judge.cost_usd

        runs.append(run)
        if on_case:
            on_case(run)
        if cap is not None and unknown:
            stopped = "a result reported no cost, so the spend cap cannot be enforced"

    return RunReport(
        agent_name=agent_name or getattr(agent, "name", None) or type(agent).__name__,
        runs=runs,
        started_at=started,
        finished_at=datetime.now(UTC),
        spend_cap_usd=cap,
        total_cost_usd=spent,
        unknown_cost_results=unknown,
        stopped_reason=stopped,
        judge_model=judge.model.name if judge is not None else None,
    )


def load_pipeline_agent(model_name: str | None = None) -> Agent:
    """The real shop pipeline, imported only now. Costs money when called; see the CLI."""
    from agent.domains.shop.pipeline import handle_ticket  # noqa: PLC0415 - lazy on purpose

    model: ModelClient | None = None
    if model_name:
        from agent.core.models import LiteLLMClient  # noqa: PLC0415

        model = LiteLLMClient(model=model_name)

    def run(ticket: TicketInput) -> TicketResult:
        return handle_ticket(ticket, model=model)

    run.name = f"pipeline:{model_name or os.environ.get('DESKPILOT_MODEL', 'default')}"  # type: ignore[attr-defined]
    return run
