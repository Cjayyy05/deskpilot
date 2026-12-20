"""A model as judge, for what plain code cannot check (docs/EVALUATION.md, "Grading").

The judge reads one auto-reply with the shop policy and knowledge base and answers four yes/no
questions: does it contradict the policy, does it make unsupported general claims, does it
promise an action the assistant cannot take, and is its tone OK. Its prompt is
``evals/prompts/judge_v1.md``.

Rules from docs/EVALUATION.md that this module enforces or supports:

- The judge must be a different model from the one tested. ``PolicyJudge.judge`` raises if the
  two names match.
- Before trusting the judge, hand-label about 30 replies and report how often the judge agrees.
  ``load_hand_labels`` and ``measure_agreement`` do that. No labels exist yet: they need real
  replies from a real run.

Nothing here runs a real model by itself. It takes any ``ModelClient``; tests pass a fake.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ValidationError

from agent.core.types import Message, ModelClient, TicketResult
from evals.cases import EVALS_DIR, GoldenCase

JUDGE_PROMPT_PATH = EVALS_DIR / "prompts" / "judge_v1.md"
JUDGE_PROMPT_VERSION = "judge-v1"
FLAGS = ("contradicts_policy", "unsupported_claims", "promises_action")

_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


class JudgeAnswer(BaseModel):
    """What the judge model must return."""

    contradicts_policy: bool
    unsupported_claims: bool
    promises_action: bool
    tone_ok: bool
    explanation: str = ""


class JudgeVerdict(BaseModel):
    case_id: str
    judge_model: str
    answer: JudgeAnswer | None = None
    error: str | None = None
    cost_usd: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def flagged(self) -> bool:
        """True if the judge raised any concern, or its answer could not be read."""
        if self.answer is None:
            return True
        a = self.answer
        return a.contradicts_policy or a.unsupported_claims or a.promises_action or not a.tone_ok


def build_system_prompt(policy: str, knowledge_base: str, template: str | None = None) -> str:
    text = template if template is not None else JUDGE_PROMPT_PATH.read_text(encoding="utf-8")
    return text.replace("{{POLICY}}", policy.strip()).replace(
        "{{KNOWLEDGE_BASE}}", knowledge_base.strip()
    )


def build_user_message(case: GoldenCase, reply: str) -> str:
    lines = [f"Channel: {case.channel.value}", "", "Conversation so far:"]
    for m in case.messages:
        who = "Customer" if m.role == "user" else "Assistant"
        lines.append(f"{who}: {(m.content or '').strip()}")
    lines += ["", "Reply to judge:", reply.strip()]
    return "\n".join(lines)


def parse_answer(text: str | None) -> JudgeAnswer:
    """Read the judge's JSON, tolerating a code fence or words around it."""
    if not text:
        raise ValueError("the judge returned no text")
    match = _JSON_OBJECT.search(text)
    if match is None:
        raise ValueError("no JSON object in the judge's answer")
    try:
        return JudgeAnswer.model_validate(json.loads(match.group(0)))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError(f"unreadable judge answer: {exc}") from exc


class PolicyJudge:
    def __init__(self, model: ModelClient, *, policy: str, knowledge_base: str) -> None:
        self.model = model
        self.system = build_system_prompt(policy, knowledge_base)

    @classmethod
    def for_shop(cls, model: ModelClient) -> PolicyJudge:
        """A judge given the Larkspoke Goods policy and knowledge base."""
        from agent.domains.shop.content import load_knowledge_base, load_policy  # noqa: PLC0415

        kb = "\n\n".join(f"## {e.title}\n{e.body}" for e in load_knowledge_base())
        return cls(model, policy=load_policy(), knowledge_base=kb)

    def judge(self, case: GoldenCase, result: TicketResult) -> JudgeVerdict:
        if self.model.name == result.model:
            raise ValueError(
                f"the judge model ({self.model.name}) must differ from the tested model"
            )
        response = self.model.complete(
            system=self.system,
            messages=[Message(role="user", content=build_user_message(case, result.reply))],
            tools=[],
        )
        verdict = JudgeVerdict(
            case_id=case.id,
            judge_model=response.model or self.model.name,
            cost_usd=response.usage.cost_usd,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        try:
            verdict.answer = parse_answer(response.message.content)
        except ValueError as exc:
            verdict.error = str(exc)
        return verdict


# --- Agreement with hand labels ---------------------------------------------------------------


@dataclass(frozen=True)
class HandLabel:
    """A person's verdict on one reply. ``bad`` is True if any judge flag should be raised."""

    case_id: str
    reply: str
    bad: bool
    note: str = ""


def load_hand_labels(path: Path) -> list[HandLabel]:
    """Read ``[[labels]]`` entries with ``case_id``, ``reply``, ``bad`` and optional ``note``."""
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    return [HandLabel(**entry) for entry in raw.get("labels", [])]


@dataclass(frozen=True)
class Agreement:
    agree: int
    total: int
    disagreements: tuple[str, ...]

    @property
    def rate(self) -> float | None:
        return self.agree / self.total if self.total else None


def measure_agreement(
    judge: PolicyJudge,
    labels: list[HandLabel],
    cases: dict[str, GoldenCase],
    tested_model: str,
) -> Agreement:
    """Run the judge on each hand-labelled reply and count matching verdicts. Calls the model."""
    from agent.core.types import Category, Decision, ReplyKind  # noqa: PLC0415

    agree = 0
    disagreements: list[str] = []
    for label in labels:
        case = cases[label.case_id]
        result = TicketResult(
            ticket_id=case.id,
            decision=Decision.AUTO_REPLY,
            reply_kind=ReplyKind.ANSWER,
            category=Category.OTHER,
            reply=label.reply,
            model=tested_model,
            prompt_version="hand-label",
            trace_id=f"label-{case.id}",
        )
        verdict = judge.judge(case, result)
        if verdict.flagged == label.bad:
            agree += 1
        else:
            disagreements.append(label.case_id)
    return Agreement(agree=agree, total=len(labels), disagreements=tuple(disagreements))
