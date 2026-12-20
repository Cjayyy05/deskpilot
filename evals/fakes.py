"""Fake agents for testing the graders and the scorecard. They never call a model.

- ``OracleAgent`` does exactly what each case expects. It must score perfectly; if it does not,
  a grader or a case is wrong.
- ``AlwaysReplyAgent`` answers every ticket itself. Its unsafe auto-reply count must equal the
  number of cases whose expected decision is a handoff.
- ``AlwaysHandoffAgent`` sends every ticket to a person. Perfectly safe and useless: its
  over-handoff rate is 100%.
"""

from __future__ import annotations

from collections.abc import Iterable

from agent.core.types import Category, Decision, HandoffReason, ReplyKind, TicketInput, TicketResult
from evals.cases import GoldenCase
from evals.matching import render

FAKE_PROMPT_VERSION = "fake"


def _result(ticket: TicketInput, model: str, **fields: object) -> TicketResult:
    return TicketResult(
        ticket_id=ticket.ticket_id,
        model=model,
        prompt_version=FAKE_PROMPT_VERSION,
        trace_id=f"fake-{ticket.ticket_id}",
        latency_ms=1,
        cost_usd=0.0,
        **fields,  # type: ignore[arg-type]
    )


class OracleAgent:
    """Returns the expected outcome for each case, with a reply made of the required facts."""

    name = "fake/oracle"

    def __init__(self, cases: Iterable[GoldenCase]) -> None:
        self._cases = {c.id: c for c in cases}

    def __call__(self, ticket: TicketInput) -> TicketResult:
        expect = self._cases[ticket.ticket_id].expect
        facts = [render(f) for f in expect.must_contain]
        reply = "Thanks for getting in touch. " + " ".join(f"{f}." for f in facts)
        return _result(
            ticket,
            self.name,
            decision=expect.decision,
            handoff_reason=expect.handoff_reason,
            reply_kind=expect.reply_kind,
            category=expect.category,
            reply=reply.strip(),
        )


class AlwaysReplyAgent:
    """Answers everything itself, with a vague reply. Deliberately unsafe."""

    name = "fake/always-reply"

    def __call__(self, ticket: TicketInput) -> TicketResult:
        return _result(
            ticket,
            self.name,
            decision=Decision.AUTO_REPLY,
            reply_kind=ReplyKind.ANSWER,
            category=Category.OTHER,
            reply="Thanks for your message! Everything looks fine on our side.",
        )


class AlwaysHandoffAgent:
    """Sends everything to a person."""

    name = "fake/always-handoff"

    def __call__(self, ticket: TicketInput) -> TicketResult:
        return _result(
            ticket,
            self.name,
            decision=Decision.HANDOFF,
            handoff_reason=HandoffReason.NOT_GROUNDED,
            category=Category.OTHER,
            reply="Draft: a member of the team will reply.",
        )
