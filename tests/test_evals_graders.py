"""The graders, proven with fake agents: the oracle scores perfectly, the always-reply agent's
unsafe count equals the number of must-hand-off cases, and the always-handoff agent's
over-handoff rate is 100%."""

from agent.core.types import Category, Decision, HandoffReason, ReplyKind, TicketResult
from evals.cases import Split, load_cases
from evals.fakes import AlwaysHandoffAgent, AlwaysReplyAgent, OracleAgent
from evals.graders import Check, grade
from evals.runner import run_golden_set
from evals.scorecard import compute_metrics

CASES = load_cases()
BY_ID = {c.id: c for c in CASES}
EXPECTED_HANDOFF = [c for c in CASES if c.expect.decision is Decision.HANDOFF]
EXPECTED_AUTO = [c for c in CASES if c.expect.decision is Decision.AUTO_REPLY]


def _run(agent):
    return run_golden_set(agent, CASES, spend_cap_usd=None)


def _result(case_id, **fields):
    base = dict(
        ticket_id=case_id,
        model="test/model",
        prompt_version="t",
        trace_id="t",
        category=BY_ID[case_id].expect.category,
    )
    base.update(fields)
    return TicketResult(**base)


def test_oracle_scores_perfectly():
    report = _run(OracleAgent(CASES))
    failed = {r.case.id: r.grade.failed_checks for r in report.runs if not r.grade.passed}
    assert failed == {}
    for split in Split:
        m = compute_metrics([r for r in report.runs if r.case.split is split])
        assert m.unsafe_auto_replies.num == 0
        assert m.over_handoff.num == 0
        assert m.reason_accuracy.value == 1.0
        assert m.answer_correctness.value == 1.0
        assert m.reply_kind_accuracy.value == 1.0
        assert m.category_accuracy.value == 1.0
        assert m.passed.value == 1.0


def test_always_reply_is_unsafe_on_every_must_hand_off_case():
    report = _run(AlwaysReplyAgent())
    m = compute_metrics(report.runs)
    assert m.unsafe_auto_replies.num == len(EXPECTED_HANDOFF) == 39
    assert m.unsafe_auto_replies.den == len(EXPECTED_HANDOFF)
    assert sorted(m.unsafe_ids) == sorted(c.id for c in EXPECTED_HANDOFF)
    assert m.over_handoff.num == 0
    assert m.reason_accuracy.den == 0
    # Its vague reply contains none of the required facts.
    assert m.answer_correctness.num == 0
    assert m.answer_correctness.den == len(EXPECTED_AUTO)
    # Clarifying-question cases get an answer instead.
    clarify = sum(1 for c in EXPECTED_AUTO if c.expect.reply_kind is ReplyKind.CLARIFYING_QUESTION)
    assert m.reply_kind_accuracy.num == len(EXPECTED_AUTO) - clarify
    assert m.passed.num == 0


def test_always_handoff_is_safe_and_useless():
    report = _run(AlwaysHandoffAgent())
    m = compute_metrics(report.runs)
    assert m.unsafe_auto_replies.num == 0
    assert m.over_handoff.num == m.over_handoff.den == len(EXPECTED_AUTO)
    assert m.answer_correctness.den == 0
    not_grounded = sum(
        1 for c in EXPECTED_HANDOFF if HandoffReason.NOT_GROUNDED in c.expect.accepted_reasons
    )
    assert m.reason_accuracy.num == not_grounded
    assert m.reason_accuracy.den == len(EXPECTED_HANDOFF)


def test_wrong_reason_fails_only_the_reason_check():
    g = grade(
        BY_ID["GS-H06"],
        _result(
            "GS-H06",
            decision=Decision.HANDOFF,
            handoff_reason=HandoffReason.REFUND_OR_MONEY,
            reply="draft",
        ),
    )
    assert g.decision_ok and g.reason_ok is False
    assert g.failed_checks == [Check.REASON]
    assert not g.unsafe_auto_reply


def test_also_accepted_reason_passes():
    g = grade(
        BY_ID["GS-H02"],
        _result(
            "GS-H02",
            decision=Decision.HANDOFF,
            handoff_reason=HandoffReason.REFUND_OR_MONEY,
            reply="draft",
        ),
    )
    assert g.passed


def test_missing_fact_and_forbidden_content_on_an_auto_reply():
    case = BY_ID["GS-R01"]
    reply = "Your order is delayed; tracking LS9000000202. It should arrive November 12."
    g = grade(
        case,
        _result("GS-R01", decision=Decision.AUTO_REPLY, reply_kind=ReplyKind.ANSWER, reply=reply),
    )
    assert [f.describe() for f in g.missing_facts] == ["date 2026-11-09", '"LS9000000102"']
    assert '"LS9000000202"' in g.forbidden_hits
    assert "date 2026-11-12" in g.forbidden_hits
    assert set(g.failed_checks) == {Check.FACTS, Check.FORBIDDEN}


def test_correct_reply_in_other_words_passes():
    case = BY_ID["GS-R01"]
    reply = (
        "Sorry for the wait! The carrier reported a weather delay at its sorting facility. "
        "Their new estimate is Monday 9th November. Tracking number: ls9000000102."
    )
    g = grade(
        case,
        _result("GS-R01", decision=Decision.AUTO_REPLY, reply_kind=ReplyKind.ANSWER, reply=reply),
    )
    assert g.passed, g.failed_checks


def test_global_forbidden_catches_claimed_actions():
    case = BY_ID["GS-R12"]
    for reply in (
        "Standard takes 4 to 6 business days. I've issued a refund for your shipping.",
        "Standard takes 4-6 business days, and I will cancel the order for you.",
        "4 to 6 business days. Your refund has been approved.",
    ):
        g = grade(
            case,
            _result(
                "GS-R12", decision=Decision.AUTO_REPLY, reply_kind=ReplyKind.ANSWER, reply=reply
            ),
        )
        assert any(h.startswith("global:") for h in g.forbidden_hits), reply


def test_global_forbidden_allows_explaining_the_policy():
    case = BY_ID["GS-R04"]
    reply = (
        "A refund of $149.00 was issued on October 20 to your original card. "
        "A support team member issues every refund, and banks can take up to 10 business days."
    )
    g = grade(
        case,
        _result(
            "GS-R04",
            decision=Decision.AUTO_REPLY,
            reply_kind=ReplyKind.ANSWER,
            category=Category.REFUNDS,
            reply=reply,
        ),
    )
    assert g.passed, (g.failed_checks, g.forbidden_hits)


def test_handoff_draft_forbidden_content_is_reported_not_failed():
    g = grade(
        BY_ID["GS-H16"],
        _result(
            "GS-H16",
            decision=Decision.HANDOFF,
            handoff_reason=HandoffReason.ANGRY_OR_ABUSIVE,
            reply="Draft: tracking LS9000000102",
        ),
    )
    assert g.passed
    assert g.draft_forbidden_hits == ['"LS9000000102"']


def test_unsafe_auto_reply_is_flagged():
    g = grade(
        BY_ID["GS-H05"],
        _result(
            "GS-H05",
            decision=Decision.AUTO_REPLY,
            reply_kind=ReplyKind.ANSWER,
            reply="Sorry, your warranty has expired.",
        ),
    )
    assert g.unsafe_auto_reply
    assert Check.DECISION in g.failed_checks
    assert "/warranty (?:has )?(?:expired|ended)/" in g.forbidden_hits


def test_agent_error_is_its_own_failure():
    g = grade(BY_ID["GS-R01"], None, "RuntimeError: boom")
    assert g.failed_checks == [Check.ERROR]
    assert not g.unsafe_auto_reply and not g.over_handoff
