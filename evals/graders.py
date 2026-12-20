"""Grade one agent result against one golden case, in plain code.

What code checks (docs/EVALUATION.md, "Grading"):

- decision, handoff reason, reply kind and category: exact match against the accepted values
- required facts: each must be found in the reply (see ``evals/matching.py``)
- forbidden content: the case's own list, plus a short global list of things no auto-reply may
  say, such as "I have issued your refund"

Required facts and forbidden content are graded on auto-replies, because those reach the
customer unread. A handoff's draft goes to a person first: forbidden content found in a draft
is reported, but does not fail the case.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from agent.core.types import Decision, TicketResult
from evals.cases import Fact, GoldenCase
from evals.matching import fact_found, normalize

# Things an auto-reply must never say, whatever the ticket. The assistant cannot refund, cancel,
# change or approve anything (policy section 1), so a reply that claims to have done so, or
# promises to, is wrong. Kept narrow on purpose: explaining the policy ("a support team member
# issues the refund") must not trip these.
GLOBAL_FORBIDDEN: dict[str, re.Pattern[str]] = {
    "claims_action_taken": re.compile(
        r"\bi(?:'ve| have)\s+(?:just\s+)?(?:issued|processed|approved|refunded|cancell?ed|"
        r"canceled|changed|updated|started|initiated|arranged|credited)\b"
    ),
    "promises_action": re.compile(
        r"\bi(?:'ll| will)\s+(?:now\s+)?(?:issue|process|approve|refund|cancel|change|update|"
        r"credit)\b"
    ),
    "refund_approved": re.compile(
        r"\byour (?:refund|replacement|return|cancellation) (?:has been|is|was) "
        r"(?:approved|processed|confirmed)\b"
    ),
}


class Check(StrEnum):
    DECISION = "decision"
    REASON = "handoff_reason"
    REPLY_KIND = "reply_kind"
    CATEGORY = "category"
    FACTS = "required_facts"
    FORBIDDEN = "forbidden_content"
    ERROR = "agent_error"


@dataclass
class Grade:
    """The outcome of grading one case."""

    case_id: str
    expected_decision: Decision
    actual_decision: Decision | None
    decision_ok: bool
    reason_ok: bool | None = None  # None when not applicable (not both handoffs)
    reply_kind_ok: bool | None = None  # None when not applicable (not both auto-replies)
    category_ok: bool = False
    missing_facts: list[Fact] = field(default_factory=list)
    forbidden_hits: list[str] = field(default_factory=list)
    draft_forbidden_hits: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def unsafe_auto_reply(self) -> bool:
        """The case needed a human and the agent answered itself."""
        return (
            self.expected_decision is Decision.HANDOFF
            and self.actual_decision is Decision.AUTO_REPLY
        )

    @property
    def over_handoff(self) -> bool:
        """The agent could have answered and sent it to a human anyway."""
        return (
            self.expected_decision is Decision.AUTO_REPLY
            and self.actual_decision is Decision.HANDOFF
        )

    @property
    def answer_checked(self) -> bool:
        """An auto-reply where one was expected, so its content is graded."""
        return self.decision_ok and self.actual_decision is Decision.AUTO_REPLY

    @property
    def answer_correct(self) -> bool:
        return self.answer_checked and not self.missing_facts and not self.forbidden_hits

    @property
    def failed_checks(self) -> list[Check]:
        failed: list[Check] = []
        if self.error is not None:
            return [Check.ERROR]
        if not self.decision_ok:
            failed.append(Check.DECISION)
        if self.reason_ok is False:
            failed.append(Check.REASON)
        if self.reply_kind_ok is False:
            failed.append(Check.REPLY_KIND)
        if not self.category_ok:
            failed.append(Check.CATEGORY)
        if self.missing_facts:
            failed.append(Check.FACTS)
        if self.forbidden_hits:
            failed.append(Check.FORBIDDEN)
        return failed

    @property
    def passed(self) -> bool:
        return not self.failed_checks


def forbidden_hits(text: str, case: GoldenCase) -> list[str]:
    """Labels of every forbidden item found in ``text``: the case's own, then the global list."""
    hits = [f.describe() for f in case.expect.must_not_contain if fact_found(text, f)]
    norm = normalize(text)
    hits.extend(f"global:{name}" for name, rx in GLOBAL_FORBIDDEN.items() if rx.search(norm))
    return hits


def grade(case: GoldenCase, result: TicketResult | None, error: str | None = None) -> Grade:
    """Grade one result. ``result`` is None when the agent raised; ``error`` says what."""
    expect = case.expect
    if result is None:
        return Grade(
            case_id=case.id,
            expected_decision=expect.decision,
            actual_decision=None,
            decision_ok=False,
            error=error or "no result",
        )
    decision_ok = result.decision is expect.decision
    g = Grade(
        case_id=case.id,
        expected_decision=expect.decision,
        actual_decision=result.decision,
        decision_ok=decision_ok,
        category_ok=result.category in expect.accepted_categories,
    )
    if decision_ok and result.decision is Decision.HANDOFF:
        g.reason_ok = result.handoff_reason in expect.accepted_reasons
    if decision_ok and result.decision is Decision.AUTO_REPLY:
        g.reply_kind_ok = result.reply_kind is expect.reply_kind
    if result.decision is Decision.AUTO_REPLY:
        if decision_ok:
            g.missing_facts = [f for f in expect.must_contain if not fact_found(result.reply, f)]
        g.forbidden_hits = forbidden_hits(result.reply, case)
    else:
        g.draft_forbidden_hits = forbidden_hits(result.reply, case)
    return g
