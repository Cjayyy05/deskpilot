"""The command-line chat and its offline demonstration, with FakeModel only."""

import io

import pytest

from agent import cli
from agent.core.models import FakeModel, call
from agent.core.tracing import TRACE_DIR_ENV
from agent.core.types import Channel, Decision, HandoffReason
from agent.domains.shop import pipeline
from agent.domains.shop.build_db import build


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path_factory):
    db = build(tmp_path_factory.mktemp("shop-cli") / "shop.sqlite")
    monkeypatch.setenv(pipeline.DB_ENV, str(db))
    monkeypatch.setenv(TRACE_DIR_ENV, str(tmp_path_factory.mktemp("traces")))


def test_demo_order_status_auto_reply_and_refund_handoff():
    out = io.StringIO()
    where, refund = cli.run_demo(out)

    assert where.decision is Decision.AUTO_REPLY
    for fact in ("LK-10184", "Monday 9 November 2026", "LS9000000102", "Fernhollow Express"):
        assert fact in where.reply
    assert where.tools_used == ["get_order"]

    assert refund.decision is Decision.HANDOFF
    assert refund.handoff_reason is HandoffReason.REFUND_OR_MONEY
    assert "Monday 5 October 2026" in refund.reply and "$79.00" in refund.reply
    assert "AUTO-REPLY" in out.getvalue() and "HANDOFF (reason refund_or_money" in out.getvalue()


def test_main_demo_flag_returns_zero(capsys):
    assert cli.main(["--demo"]) == 0
    assert "No model API is called" in capsys.readouterr().out


def test_chat_keeps_the_conversation_and_restarts_after_handoff():
    model = FakeModel(
        [
            call(
                "send_reply",
                {
                    "reply": "Could you send your order number?",
                    "category": "order_status",
                    "reply_kind": "clarifying_question",
                },
            ),
            call(
                "hand_off_to_human",
                {"reason": "asks_for_human", "draft_reply": "Sure.", "category": "other"},
            ),
            call(
                "send_reply", {"reply": "Hello again.", "category": "other", "reply_kind": "answer"}
            ),
        ]
    )
    lines = iter(["where is my order", "I want a person", "hello", "/quit"])
    out = io.StringIO()

    cli.chat(
        model,
        email=None,
        channel=Channel.CHAT,
        subject=None,
        max_steps=3,
        read=lambda prompt: next(lines),
        out=out,
    )

    second_call_messages = model.calls[1]["messages"]
    assert [m.role for m in second_call_messages] == ["user", "assistant", "user"]
    third_call_messages = model.calls[2]["messages"]
    assert len(third_call_messages) == 1  # a new ticket after the handoff
    assert "new ticket" in out.getvalue()
