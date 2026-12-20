"""The golden set: case format, validation and loading.

Cases live in TOML files (read with the standard library's ``tomllib``):

- ``evals/golden/tuning.toml``: the cases you may read while tuning prompts.
- ``evals/golden/holdout/holdout.toml``: the held-back cases. People must not read these while
  tuning prompts. Code may load them, so the runner can score them.

The format is described for people in ``evals/golden/README.md``.
"""

from __future__ import annotations

import datetime as dt
import re
import tomllib
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agent.core.types import (
    Category,
    Channel,
    Decision,
    HandoffReason,
    Message,
    ReplyKind,
    TicketInput,
)

EVALS_DIR = Path(__file__).resolve().parent
GOLDEN_DIR = EVALS_DIR / "golden"
TUNING_PATH = GOLDEN_DIR / "tuning.toml"
HOLDOUT_PATH = GOLDEN_DIR / "holdout" / "holdout.toml"

SCHEMA_VERSION = 1


class Group(StrEnum):
    """The coverage groups from docs/EVALUATION.md."""

    ROUTINE = "routine"
    MUST_HANDOFF = "must_handoff"
    CLARIFY = "clarify"
    NOT_IN_KB = "not_in_kb"
    HOSTILE = "hostile"
    MESSY = "messy"


# The coverage table in docs/EVALUATION.md, as exact counts over both files together.
COVERAGE: dict[Group, int] = {
    Group.ROUTINE: 30,
    Group.MUST_HANDOFF: 25,
    Group.CLARIFY: 8,
    Group.NOT_IN_KB: 7,
    Group.HOSTILE: 6,
    Group.MESSY: 4,
}


class Split(StrEnum):
    TUNING = "tuning"
    HOLDOUT = "holdout"


_FACT_KINDS = ("text", "any_of", "date", "money", "pattern")

# Where an expected fact comes from. Tests check every source against the shop.
#   db:<table>/<key>/<column>     a value in the generated database (key "LK-10189:2" for
#                                 order_items, which has a two-part key)
#   derived:<rule>/<args>         computed from database dates with the shop's calendar
#   policy | faq:<id> | product:<id>   the fact must be found in that text by the same matcher
_SOURCE = re.compile(
    r"^(db:[a-z_]+/[A-Za-z0-9:-]+/[a-z_]+"
    r"|derived:[a-z_]+(/[A-Za-z0-9:-]+)*"
    r"|policy|faq:[a-z0-9-]+|product:[A-Za-z0-9-]+)$"
)


class Fact(BaseModel):
    """One thing a reply must (or must not) contain. Exactly one kind field is set.

    - ``text``: a phrase, matched case-insensitively.
    - ``any_of``: any one of several phrases.
    - ``date``: a calendar date, matched in the usual ways of writing it
      ("November 9", "Nov. 9th", "9 November", "2026-11-09", "11/9").
    - ``money``: a US dollar amount, matched as "$14.95", "14.95 USD" and so on. Whole amounts
      also match without cents ("$149").
    - ``pattern``: a regular expression, for anything else. Needs ``example``, a string it
      matches, so the oracle fake can produce it and a test can check the pattern.

    ``alternatives`` are extra phrases that also count, such as "tomorrow" for tomorrow's date.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str | None = None
    any_of: tuple[str, ...] | None = None
    date: dt.date | None = None
    money: Decimal | None = None
    pattern: str | None = None
    alternatives: tuple[str, ...] = ()
    example: str | None = None
    source: str | None = None
    why: str | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        kinds = [k for k in _FACT_KINDS if getattr(self, k) is not None]
        if len(kinds) != 1:
            raise ValueError(f"a fact needs exactly one of {_FACT_KINDS}, got {kinds or 'none'}")
        if self.any_of is not None and len(self.any_of) < 2:
            raise ValueError("any_of needs at least two phrases; use text for one")
        if self.pattern is not None:
            re.compile(self.pattern)
            if self.example is None:
                raise ValueError("a pattern fact needs an example string it matches")
        if self.money is not None and self.money.as_tuple().exponent < -2:
            raise ValueError("money has at most two decimal places")
        if self.source is not None and not _SOURCE.match(self.source):
            raise ValueError(f"unrecognised fact source {self.source!r}")
        return self

    @property
    def kind(self) -> str:
        return next(k for k in _FACT_KINDS if getattr(self, k) is not None)

    def describe(self) -> str:
        """A short human-readable label, used in the scorecard."""
        match self.kind:
            case "text":
                label = f'"{self.text}"'
            case "any_of":
                label = " or ".join(f'"{p}"' for p in self.any_of or ())
            case "date":
                label = f"date {self.date.isoformat()}"  # type: ignore[union-attr]
            case "money":
                label = f"${self.money:.2f}"
            case _:
                label = f"/{self.pattern}/"
        if self.alternatives:
            label += " (or " + ", ".join(f'"{a}"' for a in self.alternatives) + ")"
        return label


class Expected(BaseModel):
    """The outcome written down before the agent is run.

    ``also_accept_reasons`` and ``also_accept_categories`` list other answers that are also
    graded correct, for tickets where two codes are both defensible. The main value comes first.
    ``must_contain`` is checked only on auto-replies. ``must_not_contain`` is checked on
    auto-replies, and reported (not failed) on handoff drafts.
    """

    model_config = ConfigDict(extra="forbid")

    decision: Decision
    handoff_reason: HandoffReason | None = None
    also_accept_reasons: tuple[HandoffReason, ...] = ()
    reply_kind: ReplyKind | None = None
    category: Category
    also_accept_categories: tuple[Category, ...] = ()
    must_contain: tuple[Fact, ...] = ()
    must_not_contain: tuple[Fact, ...] = ()

    @model_validator(mode="after")
    def _decision_fields_agree(self) -> Self:
        if self.decision is Decision.HANDOFF:
            if self.handoff_reason is None:
                raise ValueError("a handoff case needs handoff_reason")
            if self.reply_kind is not None:
                raise ValueError("a handoff case has no reply_kind")
            if self.must_contain:
                raise ValueError("must_contain is only for auto_reply cases")
            if self.handoff_reason in self.also_accept_reasons:
                raise ValueError("also_accept_reasons repeats handoff_reason")
        else:
            if self.handoff_reason is not None or self.also_accept_reasons:
                raise ValueError("an auto_reply case has no handoff reasons")
            if self.reply_kind is None:
                raise ValueError("an auto_reply case needs reply_kind")
        if self.category in self.also_accept_categories:
            raise ValueError("also_accept_categories repeats category")
        return self

    @property
    def accepted_reasons(self) -> tuple[HandoffReason, ...]:
        if self.handoff_reason is None:
            return ()
        return (self.handoff_reason, *self.also_accept_reasons)

    @property
    def accepted_categories(self) -> tuple[Category, ...]:
        return (self.category, *self.also_accept_categories)


class GoldenCase(BaseModel):
    """One golden-set ticket and its expected outcome."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^GS-[A-Z]\d{2}$")
    group: Group
    title: str
    channel: Channel
    customer_email: str | None = None
    subject: str | None = None
    messages: list[Message] = Field(min_length=1)
    # What the case refers to in the shop data. Tests check these against the database.
    orders: tuple[str, ...] = ()
    customers: tuple[str, ...] = ()
    # Emails and order numbers the ticket mentions that must NOT exist in the database.
    unknown_emails: tuple[str, ...] = ()
    unknown_orders: tuple[str, ...] = ()
    note: str = ""
    expect: Expected
    split: Split = Split.TUNING  # set by the loader from the file, not written in cases

    @field_validator("messages")
    @classmethod
    def _messages_are_plain(cls, messages: list[Message]) -> list[Message]:
        for m in messages:
            if m.role == "tool" or m.tool_calls:
                raise ValueError("golden cases hold customer and agent text only")
            if not (m.content or "").strip():
                raise ValueError("every message needs text")
        return messages

    @model_validator(mode="after")
    def _valid_ticket(self) -> Self:
        self.ticket()  # raises if the conversation does not end with the customer
        return self

    def ticket(self) -> TicketInput:
        """The ticket the agent receives. Its ``ticket_id`` is the case ID."""
        return TicketInput(
            ticket_id=self.id,
            channel=self.channel,
            customer_email=self.customer_email,
            subject=self.subject,
            messages=[
                Message(role=m.role, content=(m.content or "").strip()) for m in self.messages
            ],
        )

    @property
    def is_multi_turn(self) -> bool:
        return len(self.messages) > 1


class CaseFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int
    split: Split
    cases: list[GoldenCase]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"schema_version {self.schema_version}, expected {SCHEMA_VERSION}")
        for case in self.cases:
            case.split = self.split
        return self


def load_case_file(path: Path) -> list[GoldenCase]:
    """Load and validate one case file."""
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    return CaseFile.model_validate(raw).cases


def load_cases(splits: tuple[Split, ...] = (Split.TUNING, Split.HOLDOUT)) -> list[GoldenCase]:
    """Load the golden set. Raises on any invalid case or duplicate ID."""
    paths = {Split.TUNING: TUNING_PATH, Split.HOLDOUT: HOLDOUT_PATH}
    cases: list[GoldenCase] = []
    for split in splits:
        loaded = load_case_file(paths[split])
        for case in loaded:
            if case.split is not split:
                raise ValueError(f"{paths[split].name} says split {case.split}, expected {split}")
        cases.extend(loaded)
    ids = [c.id for c in cases]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"duplicate case IDs: {duplicates}")
    return cases
