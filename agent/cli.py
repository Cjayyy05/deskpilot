"""Command-line chat for trying tickets by hand.

Real model (costs money, needs an API key in .env):

    uv run python -m agent.cli --model deepseek/deepseek-flash --email sarah.lindqvist@example.com

Each customer message runs the whole conversation so far through the shop pipeline, which
makes between 1 and 8 model calls. After a handoff the ticket would go to a human, so the
chat starts a new ticket. Type /new to start over, /quit to leave.

One ticket, no chat: add --message "Where is my order LK-10184?".

Offline demonstration with a scripted fake model (free, no key, no network):

    uv run python -m agent.cli --demo
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from datetime import date
from typing import TextIO

from agent.core.models import FakeModel, call
from agent.core.tracing import default_trace_dir
from agent.core.types import (
    Channel,
    Message,
    ModelClient,
    TicketInput,
    TicketResult,
    ToolSpec,
)
from agent.domains.shop.pipeline import (
    DEFAULT_MAX_STEPS,
    default_executor,
    model_from_env,
    run_ticket,
)
from agent.domains.shop.prompts import format_long_date


def _print_result(result: TicketResult, out: TextIO | None = None) -> None:
    out = out or sys.stdout
    out.write("\n")
    if result.decision.value == "auto_reply":
        out.write(f"--- AUTO-REPLY ({result.reply_kind.value}, category {result.category.value})\n")
    else:
        out.write(
            f"--- HANDOFF (reason {result.handoff_reason.value}, "
            f"category {result.category.value}). Draft for the human:\n"
        )
    out.write(result.reply.strip() + "\n")
    cost = "unknown" if result.cost_usd is None else f"${result.cost_usd:.6f}"
    out.write(
        f"--- tools: {', '.join(result.tools_used) or 'none'} | tokens in/out: "
        f"{result.input_tokens}/{result.output_tokens} | cost: {cost} | "
        f"{result.latency_ms} ms | model {result.model} | prompt {result.prompt_version}\n"
        f"--- trace: {default_trace_dir() / (result.trace_id + '.jsonl')}\n\n"
    )


# --- Offline demonstration -------------------------------------------------------------


def _last_tool_result(messages: list[Message]) -> dict:
    for m in reversed(messages):
        if m.role == "tool":
            return json.loads(m.content or "{}")
    raise AssertionError("the demo script expected a tool result")


def _words(iso: str) -> str:
    return format_long_date(date.fromisoformat(iso))


def _order_status_reply(system: str, messages: list[Message], tools: list[ToolSpec]) -> Message:
    """Builds the reply only from the get_order result the pipeline just returned."""
    order = _last_tool_result(messages)
    shipment = order["shipments"][0]
    items = " and ".join(i["name"] for i in order["items"])
    reply = (
        f"Hi {order['customer_first_name']},\n\n"
        f"Your order {order['order_id']} ({items}) shipped on {_words(shipment['shipped_on'])} "
        f"with {shipment['carrier']} ({order['shipping_method']}). The carrier reports it as "
        f'{shipment["status"].replace("_", " ")}: "{shipment["last_event"]}" on '
        f"{_words(shipment['last_event_on'])}. Its revised estimated delivery date is "
        f"{_words(shipment['revised_estimate'])}.\n\n"
        f"You can follow it with tracking number {shipment['tracking_number']} at "
        f"{shipment['tracking_url']}.\n\nLarkspoke Goods support"
    )
    return call("send_reply", {"reply": reply, "category": "order_status", "reply_kind": "answer"})


def _refund_handoff(system: str, messages: list[Message], tools: list[ToolSpec]) -> Message:
    order = _last_tool_result(messages)
    item = order["items"][0]
    draft = (
        f"Hi {order['customer_first_name']},\n\n"
        f"Thank you for getting in touch about order {order['order_id']} ({item['name']}, "
        f"{item['unit_price']}). It was delivered on {_words(item['delivered_on'])}. Refunds are "
        "handled by our support team, so I have passed your request to them. A team member "
        "will reply within 1 business day.\n\nLarkspoke Goods support"
    )
    return call(
        "hand_off_to_human",
        {"reason": "refund_or_money", "draft_reply": draft, "category": "refunds"},
    )


def demo_tickets() -> list[tuple[TicketInput, FakeModel]]:
    """Two scripted tickets: an order-status question and a refund request."""
    where = TicketInput(
        ticket_id="DEMO-1",
        channel=Channel.EMAIL,
        customer_email="sarah.lindqvist@example.com",
        subject="Where is my order?",
        messages=[Message(role="user", content="Hi, where is my order LK-10184? It's late.")],
    )
    where_model = FakeModel(
        [
            call("get_order", {"order_id": "LK-10184", "email": "sarah.lindqvist@example.com"}),
            _order_status_reply,
        ],
        name="fake/demo-scripted",
    )
    refund = TicketInput(
        ticket_id="DEMO-2",
        channel=Channel.WEB_FORM,
        customer_email="daniel.okafor@example.com",
        subject="Refund",
        messages=[
            Message(
                role="user",
                content="I'd like a refund for the throw blanket in order LK-10136, please.",
            )
        ],
    )
    refund_model = FakeModel(
        [
            call("get_order", {"order_id": "LK-10136", "email": "daniel.okafor@example.com"}),
            _refund_handoff,
        ],
        name="fake/demo-scripted",
    )
    return [(where, where_model), (refund, refund_model)]


def run_demo(out: TextIO | None = None) -> list[TicketResult]:
    out = out or sys.stdout
    out.write(
        "Offline demonstration: a scripted FakeModel, the real pipeline, the real read-only\n"
        "tools and the real shop database. No model API is called.\n"
    )
    executor = default_executor()
    results = []
    for ticket, model in demo_tickets():
        out.write(f"\n=== Ticket {ticket.ticket_id} from {ticket.customer_email}\n")
        out.write(f"customer> {ticket.messages[-1].content}\n")
        result = run_ticket(ticket, model=model, executor=executor)
        _print_result(result, out)
        out.write(result.model_dump_json(indent=2) + "\n")
        results.append(result)
    return results


# --- Interactive chat ----------------------------------------------------------------


def chat(
    model: ModelClient,
    *,
    email: str | None,
    channel: Channel,
    subject: str | None,
    max_steps: int,
    read: Callable[[str], str] = input,
    out: TextIO | None = None,
) -> None:
    out = out or sys.stdout
    executor = default_executor()
    out.write(
        f"Chatting with model {model.name}. Each message makes 1 to {max_steps} paid model "
        "calls.\nType /new for a new ticket, /quit to leave.\n\n"
    )
    ticket_no = 1
    history: list[Message] = []
    while True:
        try:
            line = read("customer> ").strip()
        except EOFError:
            break
        if line in ("/quit", "/exit"):
            break
        if line == "/new" or not line:
            if line == "/new":
                history, ticket_no = [], ticket_no + 1
                out.write("(new ticket)\n")
            continue
        history.append(Message(role="user", content=line))
        ticket = TicketInput(
            ticket_id=f"CLI-{ticket_no:04d}",
            channel=channel,
            customer_email=email,
            subject=subject,
            messages=history,
        )
        result = run_ticket(ticket, model=model, executor=executor, max_steps=max_steps)
        _print_result(result, out)
        if result.decision.value == "auto_reply":
            history.append(Message(role="assistant", content=result.reply))
        else:
            out.write("(handed off: a human takes it from here, so this starts a new ticket)\n")
            history, ticket_no = [], ticket_no + 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Try DeskPilot tickets by hand.")
    parser.add_argument("--demo", action="store_true", help="offline scripted demo, free")
    parser.add_argument("--model", help="LiteLLM model string; default DESKPILOT_MODEL")
    parser.add_argument("--email", help="sender email the channel reports")
    parser.add_argument("--channel", choices=[c.value for c in Channel], default=Channel.CHAT.value)
    parser.add_argument("--subject")
    parser.add_argument("--message", help="run this one message as a ticket and exit")
    parser.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS)
    args = parser.parse_args(argv)

    if args.demo:
        run_demo()
        return 0

    if args.model:
        from agent.core.models import LiteLLMClient

        model: ModelClient = LiteLLMClient(args.model)
    else:
        model = model_from_env()
    channel = Channel(args.channel)

    if args.message:
        ticket = TicketInput(
            ticket_id="CLI-0001",
            channel=channel,
            customer_email=args.email,
            subject=args.subject,
            messages=[Message(role="user", content=args.message)],
        )
        _print_result(
            run_ticket(ticket, model=model, executor=default_executor(), max_steps=args.max_steps)
        )
        return 0

    chat(model, email=args.email, channel=channel, subject=args.subject, max_steps=args.max_steps)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
