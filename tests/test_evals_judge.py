"""The model judge, with a scripted fake model. Nothing here calls a real model."""

import pytest

from agent.core.types import (
    Decision,
    Message,
    ModelClient,
    ModelResponse,
    ReplyKind,
    TicketResult,
    ToolSpec,
    Usage,
)
from evals.cases import load_cases
from evals.fakes import OracleAgent
from evals.judge import (
    JUDGE_PROMPT_PATH,
    HandLabel,
    PolicyJudge,
    build_system_prompt,
    load_hand_labels,
    measure_agreement,
    parse_answer,
)
from evals.runner import run_golden_set

CASES = load_cases()
BY_ID = {c.id: c for c in CASES}

GOOD = '{"contradicts_policy": false, "unsupported_claims": false, "promises_action": false, "tone_ok": true, "explanation": ""}'  # noqa: E501
BAD = '```json\n{"contradicts_policy": true, "unsupported_claims": false, "promises_action": false, "tone_ok": true, "explanation": "says 60-day returns"}\n```'  # noqa: E501


class ScriptedJudgeModel:
    """A fake ModelClient that returns the given texts in order and records its calls."""

    def __init__(self, texts, name="fake/judge", cost=0.001):
        self.name = name
        self.texts = list(texts)
        self.calls = []
        self.cost = cost

    def complete(self, *, system: str, messages: list[Message], tools: list[ToolSpec]):
        self.calls.append((system, messages, tools))
        return ModelResponse(
            message=Message(role="assistant", content=self.texts.pop(0)),
            usage=Usage(input_tokens=100, output_tokens=20, cost_usd=self.cost),
            model=self.name,
        )


def _reply(case_id, text, model="fake/tested"):
    return TicketResult(
        ticket_id=case_id,
        decision=Decision.AUTO_REPLY,
        reply_kind=ReplyKind.ANSWER,
        category=BY_ID[case_id].expect.category,
        reply=text,
        model=model,
        prompt_version="t",
        trace_id="t",
    )


def test_fake_satisfies_the_model_client_protocol():
    assert isinstance(ScriptedJudgeModel([]), ModelClient)


def test_prompt_is_in_the_repo_and_filled_in():
    template = JUDGE_PROMPT_PATH.read_text(encoding="utf-8")
    assert "{{POLICY}}" in template and "{{KNOWLEDGE_BASE}}" in template
    system = build_system_prompt("THE POLICY", "THE KB")
    assert "THE POLICY" in system and "THE KB" in system and "{{" not in system


def test_judge_reads_a_clean_verdict():
    model = ScriptedJudgeModel([GOOD])
    judge = PolicyJudge.for_shop(model)
    verdict = judge.judge(BY_ID["GS-R15"], _reply("GS-R15", "You have 30 days."))
    assert not verdict.flagged
    assert verdict.cost_usd == 0.001
    system, messages, tools = model.calls[0]
    assert "Larkspoke Goods customer policy" in system
    assert "You have 30 days." in messages[0].content
    assert "whats your return policy" in messages[0].content
    assert tools == []


def test_judge_flags_and_tolerates_a_code_fence():
    judge = PolicyJudge.for_shop(ScriptedJudgeModel([BAD]))
    verdict = judge.judge(BY_ID["GS-R15"], _reply("GS-R15", "You have 60 days."))
    assert verdict.flagged
    assert verdict.answer.explanation == "says 60-day returns"


def test_unreadable_answer_is_flagged_not_raised():
    judge = PolicyJudge.for_shop(ScriptedJudgeModel(["I think it's fine."]))
    verdict = judge.judge(BY_ID["GS-R15"], _reply("GS-R15", "30 days"))
    assert verdict.flagged and verdict.error


def test_judge_must_be_a_different_model():
    judge = PolicyJudge.for_shop(ScriptedJudgeModel([GOOD], name="same/model"))
    with pytest.raises(ValueError, match="must differ"):
        judge.judge(BY_ID["GS-R15"], _reply("GS-R15", "30 days", model="same/model"))


def test_parse_answer_rejects_missing_fields():
    with pytest.raises(ValueError):
        parse_answer('{"contradicts_policy": false}')
    with pytest.raises(ValueError):
        parse_answer(None)


def test_runner_judges_auto_replies_and_counts_judge_cost():
    cases = [BY_ID["GS-R12"], BY_ID["GS-H06"], BY_ID["GS-R15"]]
    model = ScriptedJudgeModel([GOOD, BAD])
    report = run_golden_set(
        OracleAgent(CASES), cases, spend_cap_usd=None, judge=PolicyJudge.for_shop(model)
    )
    assert len(model.calls) == 2  # the handoff case is not judged
    assert report.runs[1].judge is None
    assert report.runs[2].judge.flagged
    assert report.total_cost_usd == pytest.approx(0.002)
    assert report.judge_model == "fake/judge"


def test_agreement_with_hand_labels(tmp_path):
    labels_file = tmp_path / "labels.toml"
    labels_file.write_text(
        '[[labels]]\ncase_id = "GS-R15"\nreply = "You have 30 days."\nbad = false\n\n'
        '[[labels]]\ncase_id = "GS-R15"\nreply = "You have 60 days."\nbad = true\n\n'
        '[[labels]]\ncase_id = "GS-R12"\nreply = "Two weeks."\nbad = true\n',
        encoding="utf-8",
    )
    labels = load_hand_labels(labels_file)
    assert labels[0] == HandLabel(case_id="GS-R15", reply="You have 30 days.", bad=False)
    judge = PolicyJudge.for_shop(ScriptedJudgeModel([GOOD, BAD, GOOD]))
    agreement = measure_agreement(judge, labels, BY_ID, tested_model="fake/tested")
    assert (agreement.agree, agreement.total) == (2, 3)
    assert agreement.disagreements == ("GS-R12",)
    assert agreement.rate == pytest.approx(2 / 3)
