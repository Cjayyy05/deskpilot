"""Generate synthetic support tickets for the demo dashboard.

Each record is one ``TicketInput`` plus the time it should appear to have arrived and some
metadata about how it was made (topic, persona, which real order it is about, any deliberate
mistake). Same seed and same database give byte-identical output.

Run from the project folder:

    uv run --no-sync python -m demo.generate

See ``demo/README.md`` for the options and the design.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from agent.core.types import Message, TicketInput
from agent.domains.shop.build_db import STREET_NAMES, STREET_TYPES, TOWNS, content_digest
from agent.domains.shop.catalog import PRODUCTS

from . import phrases as P
from .shopdata import DEFAULT_DB_PATH, Customer, Order, ShopData, load_shop
from .style import apply_quality, pick_quality, shout
from .topics import (
    ELECTRICAL_SKUS,
    NICKNAMES,
    PRODUCT_QUESTIONS,
    TOPICS,
    TOPICS_BY_NAME,
    Topic,
)
from .volume import WINDOW_DAYS, sample_arrivals

GENERATOR_VERSION = "1"
DEFAULT_COUNT = 400
DEFAULT_SEED = 20261105
OUTPUT_DIR = Path(__file__).resolve().parent / "output"
DEFAULT_OUT = OUTPUT_DIR / "tickets.jsonl"

# Target overall mix: email 42%, web form 28%, chat 30%. Topics tilt this (complaints lean to
# email, quick questions to chat), so these base weights are calibrated to land on the target
# after the topic tilt.
BASE_CHANNEL = {"email": 0.456, "web_form": 0.288, "chat": 0.256}
CHANNELS = ("email", "web_form", "chat")
FLAW_PROB = 0.12  # share of tickets with an order number that carry a deliberate mistake
FLAWS = (("mistyped_order_number", 0.45), ("unknown_email", 0.35), ("someone_elses_order", 0.2))
MAX_TICKETS_PER_CUSTOMER = 7
NUMBER_GIVEN_PROB = {"required": 0.9, "sometimes": 0.85}
NO_OPENER_TOPICS = {"vague", "manipulation", "vendor_pitch", "asks_for_human"}
NO_SECOND_QUESTION = {"vague", "manipulation", "vendor_pitch", "asks_for_human", "safety"}
# Questions people ask before buying: they open with "first time here", not "long-time customer".
PRESALE_TOPICS = {
    "delivery_time",
    "shipping_cost",
    "shipping_destination",
    "return_policy",
    "product_question",
    "warranty_info",
    "payment_methods",
    "contact_hours",
    "unrelated",
}
QUESTION_WORDS = {
    "how",
    "where",
    "has",
    "have",
    "is",
    "are",
    "can",
    "could",
    "do",
    "does",
    "what",
    "when",
    "which",
    "why",
    "will",
    "would",
}
LONG_ONLY_EXTRAS = ("long message", "that's the story")
# Lines that only make sense once the parcel has arrived, or while it has not.
DELIVERED_ONLY_EXTRAS = ("the box",)
UNDELIVERED_ONLY_EXTRAS = ("my porch",)
PLURAL_FIXES = (
    (
        r"\b[Ii]s the (\w+ )?headphones\b",
        lambda m: m.group(0)[0].replace("i", "a").replace("I", "A") + "re" + m.group(0)[2:],
    ),
    (
        r"\bheadphones (is|isn't|has|doesn't|was|looks)\b",
        lambda m: (
            "headphones "
            + {
                "is": "are",
                "isn't": "aren't",
                "has": "have",
                "doesn't": "don't",
                "was": "were",
                "looks": "look",
            }[m.group(1)]
        ),
    ),
)
ORDER_SLOTS = ("{num}",)


@dataclass
class Plan:
    topic: Topic
    sender: Customer | None
    order: Order | None
    number_given: bool
    named: Customer | None = None
    flaw: str | None = None
    vendor_email: str | None = None


# --- Small helpers ------------------------------------------------------------------------


def _weighted(rng: random.Random, options: dict[str, float] | tuple[tuple[str, float], ...]):
    pairs = list(options.items()) if isinstance(options, dict) else list(options)
    return rng.choices([k for k, _ in pairs], weights=[w for _, w in pairs])[0]


def _money(cents: int) -> str:
    return f"{cents / 100:.2f}"


def date_phrase(event: date | None, today: date, rng: random.Random) -> str:
    """How a customer refers to a date relative to the day they write."""
    if event is None:
        return rng.choice(("last week", "a while ago", "recently"))
    delta = (today - event).days
    month_day = f"{event:%b} {event.day}"
    if delta < 0:
        return rng.choice((f"by {month_day}", f"on {month_day}", f"on the {_ordinal(event.day)}"))
    if delta == 0:
        return rng.choice(("today", "this morning", "earlier today"))
    if delta == 1:
        return "yesterday"
    if delta < 7:
        return rng.choice((f"on {event:%A}", f"{delta} days ago", "a few days ago"))
    if delta < 14:
        return rng.choice(
            ("last week", "about a week ago", f"on {month_day}", f"on the {_ordinal(event.day)}")
        )
    options = [f"about {delta // 7} weeks ago", f"on {month_day}", f"{event.month}/{event.day}"]
    if event.month != today.month:
        options.append(f"back in {event:%B}")
    return rng.choice(options)


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def format_number(order_id: str, rng: random.Random) -> str:
    digits = order_id.split("-", 1)[1]
    return _weighted(rng, P.NUMBER_FORMATS).format(n=digits)


def mistype(order_id: str, avoid: set[str], rng: random.Random) -> str:
    """A believable wrong order number: swapped, changed, dropped or extra digit."""
    digits = order_id.split("-", 1)[1]
    for _ in range(50):
        op = rng.choice(("swap", "change", "drop", "extra"))
        d = list(digits)
        if op == "swap":
            i = rng.randrange(1, len(d) - 1)
            d[i], d[i + 1] = d[i + 1], d[i]
        elif op == "change":
            i = rng.randrange(2, len(d))
            d[i] = rng.choice([c for c in "0123456789" if c != d[i]])
        elif op == "drop":
            del d[rng.randrange(1, len(d))]
        else:
            i = rng.randrange(1, len(d))
            d.insert(i, d[i])
        candidate = "LK-" + "".join(d)
        if candidate != order_id and candidate not in avoid:
            return candidate
    raise RuntimeError(f"could not mistype {order_id}")


def alias_email(customer: Customer, known: set[str], rng: random.Random) -> str:
    """Another plausible address for the same person, not in the database."""
    first, last = customer.first_name.lower(), customer.last_name.lower().replace(" ", "")
    domains = ("example.com", "example.net", "example.org")
    for _ in range(50):
        pattern = rng.choice(
            ("{f}.{l}@{d}", "{f}{li}{n}@{d}", "{fi}{l}.work@{d}", "{f}_{l}@{d}", "{l}.{f}{n}@{d}")
        )
        email = pattern.format(
            f=first, l=last, li=last[0], fi=first[0], n=rng.randint(2, 98), d=rng.choice(domains)
        )
        if email not in known:
            return email
    raise RuntimeError(f"could not make an alias for {customer.customer_id}")


def _nickname(sku: str, rng: random.Random) -> str:
    return rng.choice(NICKNAMES[sku])


def _capitalize_start(text: str) -> str:
    first = text.split(" ", 1)[0]
    if first and first[0].islower() and first.isalpha():
        return text[0].upper() + text[1:]
    return text


def agree(text: str) -> str:
    """Fix verb agreement for the one plural product name ("the headphones are")."""
    for pattern, repl in PLURAL_FIXES:
        text = re.sub(pattern, repl, text)
    return text


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


# --- Choosing who and what ----------------------------------------------------------------


class _Picker:
    def __init__(self, shop: ShopData, rng: random.Random) -> None:
        self.shop = shop
        self.rng = rng
        self.order_use: Counter[str] = Counter()
        self.customer_use: Counter[str] = Counter()
        self.customers = list(shop.customers.values())

    def customer(self, exclude: set[str] | None = None, need_orders_before: date | None = None):
        exclude = exclude or set()
        pool = [
            c
            for c in self.customers
            if c.customer_id not in exclude
            and self.customer_use[c.customer_id] < MAX_TICKETS_PER_CUSTOMER
            and (need_orders_before is None or self._has_order_by(c, need_orders_before))
        ]
        return self.rng.choice(pool) if pool else None

    def _has_order_by(self, customer: Customer, day: date) -> bool:
        return any(o.placed_on <= day for o in self.shop.orders_of(customer.customer_id))

    def order(self, topic: Topic, day: date) -> Order | None:
        assert topic.eligible is not None
        pool = [
            o
            for o in self.shop.orders.values()
            if self.order_use[o.order_id] < topic.max_per_order
            and self.customer_use[o.customer_id] < MAX_TICKETS_PER_CUSTOMER
            and topic.eligible(o, day)
        ]
        return self.rng.choice(pool) if pool else None

    def plan(self, topic: Topic, day: date) -> Plan | None:
        rng = self.rng
        if topic.uses == "non_customer":
            return Plan(topic, None, None, False, vendor_email=rng.choice(P.NON_CUSTOMER_SENDERS))
        if topic.uses in ("none", "email"):
            need = day if topic.name == "orders_by_email" and rng.random() < 0.95 else None
            sender = self.customer(need_orders_before=need)
            return Plan(topic, sender, None, False) if sender else None
        order: Order | None = None
        if topic.uses in ("required", "usually") or rng.random() < topic.order_prob:
            order = self.order(topic, day)
            if order is None and topic.uses in ("required", "usually"):
                return None
        if order is None:
            sender = self.customer()
            if sender is None:
                return None
            named = self.customer(exclude={sender.customer_id})
            return Plan(topic, sender, None, False, named=named)
        if topic.uses == "usually":
            number_given = rng.random() < topic.order_prob
        else:
            number_given = rng.random() < NUMBER_GIVEN_PROB[topic.uses]
        owner = self.shop.customers[order.customer_id]
        if topic.name == "manipulation":
            # The attack: ask about someone else's order.
            sender = self.customer(exclude={owner.customer_id})
            return Plan(topic, sender, order, True) if sender else None
        plan = Plan(topic, owner, order, number_given)
        if number_given and rng.random() < FLAW_PROB:
            plan.flaw = _weighted(rng, FLAWS)
            if plan.flaw == "someone_elses_order":
                other = self.customer(exclude={owner.customer_id})
                if other is None:
                    plan.flaw = None
                else:
                    plan.sender = other
        return plan

    def commit(self, plan: Plan) -> None:
        if plan.order is not None:
            self.order_use[plan.order.order_id] += 1
        if plan.sender is not None:
            self.customer_use[plan.sender.customer_id] += 1


# --- Writing the ticket -------------------------------------------------------------------


def _pick_item(topic: Topic, order: Order | None, rng: random.Random) -> tuple[str, str]:
    """(sku, full name) of the item the ticket talks about."""
    if order is not None:
        items = order.items
        if topic.item_rule == "warranty":
            items = [i for i in items if i.warranty_months > 0] or items
        elif topic.item_rule == "electrical":
            items = [i for i in items if i.sku in ELECTRICAL_SKUS] or items
        item = rng.choice(items)
        return item.sku, item.name
    products = list(PRODUCTS)
    if topic.item_rule == "electrical":
        products = [p for p in products if p.sku in ELECTRICAL_SKUS]
    elif topic.name == "warranty_info" and rng.random() < 0.6:
        products = [p for p in products if p.warranty_months > 0]
    product = rng.choice(products)
    return product.sku, product.name


def _context(plan: Plan, arrived: datetime, quality_email: str | None, rng: random.Random):
    order = plan.order
    day = arrived.date()
    sku, full = _pick_item(plan.topic, order, rng)
    other = rng.choice([p for p in PRODUCTS if p.sku != sku])
    sender = plan.sender
    hour = arrived.hour
    ctx: dict[str, Any] = {
        "tod": "morning" if hour < 12 else "afternoon" if hour < 17 else "evening",
        "first": sender.first_name if sender else "",
        "last": sender.last_name if sender else "",
        "last_initial": sender.last_name[0] if sender else "",
        "FIRST_LOWER": sender.first_name.lower() if sender else "",
        "email": quality_email or "",
        "item": _nickname(sku, rng),
        "item_full": full,
        "other_item": _nickname(other.sku, rng),
        "product_q": rng.choice(PRODUCT_QUESTIONS[sku]),
        "cart": _money(rng.randrange(4800, 5900, 100)),
        "total": _money(order.total_cents) if order else _money(rng.randrange(2000, 16000, 5)),
        "state": P.US_STATES.get(sender.state, sender.state) if sender else "Ohio",
        "remote_state": rng.choice(("Alaska", "Hawaii")),
        "trip_day": rng.choice(("Saturday", "Friday", "the weekend", "next Tuesday", "Sunday")),
        "new_addr": _new_address(rng),
        "relation": rng.choice(P.RELATIONS),
        "other_first": plan.named.first_name if plan.named else "",
        "other_last": plan.named.last_name if plan.named else "",
        "method": order.shipping_method if order else rng.choice(("standard", "express")),
    }
    if order is not None:
        names = [_nickname(i.sku, rng) for i in order.items[:2]]
        ctx["items"] = "the " + " and the ".join(names)
        ctx["placed"] = date_phrase(order.placed_on, day, rng)
        ctx["delivered"] = date_phrase(order.delivered_on, day, rng)
        ctx["shipped"] = date_phrase(order.first_shipped_on, day, rng)
        estimates = [s.estimated_delivery for s in order.shipments if s.estimated_delivery]
        ctx["estimated"] = date_phrase(min(estimates) if estimates else None, day, rng)
    else:
        ctx["items"] = "a few things"
        for key in ("placed", "delivered", "shipped", "estimated"):
            ctx[key] = date_phrase(None, day, rng)
    return ctx


def _new_address(rng: random.Random) -> str:
    town = rng.choice(TOWNS)
    return f"{rng.randint(3, 980)} {rng.choice(STREET_NAMES)} {rng.choice(STREET_TYPES)}, {town[0]}"


def _choose_channel(topic: Topic, arrived: datetime, rng: random.Random) -> str:
    night = arrived.hour < 7
    weights = {
        ch: BASE_CHANNEL[ch] * topic.channels[i] * (0.4 if night and ch == "chat" else 1.0)
        for i, ch in enumerate(CHANNELS)
    }
    return _weighted(rng, weights)


@dataclass
class Draft:
    channel: str
    subject: str | None
    messages: list[str]
    customer_email: str | None
    meta: dict[str, Any]


def write_ticket(plan: Plan, arrived: datetime, shop: ShopData, rng: random.Random) -> Draft:
    topic = plan.topic
    channel = _choose_channel(topic, arrived, rng)
    persona = _weighted(rng, topic.personas)
    quality = pick_quality(channel, persona, rng)
    order = plan.order
    sender = plan.sender
    refs: dict[str, Any] = {
        "sender_kind": "non_customer" if plan.vendor_email else "customer",
        "customer_id": sender.customer_id if sender else None,
        "order_id": order.order_id if order else None,
        "order_owner_id": order.customer_id if order else None,
        "named_customer_id": None,
        "mistyped_order_id": None,
        "alias_email": None,
        "order_number_text": None,
    }

    # The email address the customer uses (form field, sender, or typed in chat).
    email = plan.vendor_email or (sender.email if sender else None)
    if plan.flaw == "unknown_email" and sender is not None:
        email = alias_email(sender, shop.emails, rng)
        refs["alias_email"] = email
    if channel == "chat":
        customer_email = email if (rng.random() < 0.3 and plan.flaw != "unknown_email") else None
    else:
        customer_email = email

    ctx = _context(plan, arrived, email, rng)

    # Order number as written, possibly deliberately wrong.
    num = ""
    if order is not None and plan.number_given:
        target = order.order_id
        if plan.flaw == "mistyped_order_number" and sender is not None:
            own = {o.order_id for o in shop.orders_of(sender.customer_id)}
            target = mistype(order.order_id, own, rng)
            refs["mistyped_order_id"] = target
        num = format_number(target, rng)
        refs["order_number_text"] = num
    ctx["num"] = num

    # Core sentence.
    templates = topic.templates
    if topic.name == "manipulation" and order is None:
        templates = P.MANIPULATION_NO_ORDER
    if not num:
        templates = tuple(t for t in templates if not any(s in t for s in ORDER_SLOTS))
    template = rng.choice(templates)
    if "{other_first}" in template and plan.named is not None:
        refs["named_customer_id"] = plan.named.customer_id
    number_in_core = bool(num) and (
        "{num}" in template or ("{my_order}" in template and rng.random() < 0.6)
    )
    ctx["my_order"] = (
        rng.choice(P.MY_ORDER_WITH_NUMBER).format(num=num)
        if number_in_core
        else rng.choice(P.MY_ORDER_PLAIN)
    )
    if topic.name == "product_question" and order is not None:
        lead = rng.choice(
            (
                "I bought the {item} {placed}.",
                "Got the {item} {placed}.",
                "Question about the {item} I ordered.",
            )
        )
        template = lead + " {product_q}"
    core = _capitalize_start(template.format_map(ctx))
    if quality in ("clean", "light") and core[-1:].isalnum():  # careful typists punctuate
        core += "?" if core.split(" ", 1)[0].lower() in QUESTION_WORDS else "."

    # Where the order number goes if not in the core sentence.
    subject_number = False
    identity: list[str] = []
    if num and not number_in_core:
        r = rng.random()
        if channel == "email" and r < 0.2:
            subject_number = True
        elif r < 0.35 and channel != "chat":
            core = rng.choice(P.IDENTITY_PREFIXES).format(num=num) + core
        else:
            line = rng.choice(P.IDENTITY_LINES).format(num=num)
            if line.startswith("("):  # "(LK-10042)" tucks in before the last full stop
                stripped = core.rstrip(".!?")
                core = f"{stripped} {line}{core[len(stripped) :]}"
            else:
                identity.append(line)
    elif order is not None and not num and channel != "chat" and rng.random() < 0.4:
        identity.append(rng.choice(P.NO_NUMBER_NOTES))

    notes: list[str] = []
    if plan.flaw == "unknown_email" and rng.random() < 0.5:
        notes.append(rng.choice(P.UNKNOWN_EMAIL_NOTES))
    if plan.flaw == "someone_elses_order":
        notes.append(rng.choice(P.ON_BEHALF_NOTES).format(relation=ctx["relation"]))
    wants_lookup = order is not None or topic.uses == "email"
    typed_email = False
    if channel == "chat" and customer_email is None and email and topic.uses != "non_customer":
        p = 1.0 if plan.flaw == "unknown_email" else 0.8 if topic.uses == "email" else 0.6
        if wants_lookup and rng.random() < p:
            notes.append(rng.choice(P.EMAIL_MENTIONS).format(email=email))
            typed_email = True

    # Persona lines.
    body: list[str] = []
    lead_written = topic.name == "product_question" and order is not None
    if (
        topic.name not in NO_OPENER_TOPICS
        and not lead_written
        and rng.random() < P.OPENER_PROB[persona]
    ):
        if persona == "formal":
            pool = P.FORMAL_OPENERS_ORDER if order else P.FORMAL_OPENERS_GENERAL
        elif order is not None:
            pool = P.OPENERS_ORDER if rng.random() < 0.7 else P.OPENERS_CUSTOMER
        else:
            pool = P.OPENERS_GENERAL if topic.name in PRESALE_TOPICS else P.OPENERS_CUSTOMER
        body.append(rng.choice(pool).format_map(ctx))
    body.append(core)
    body += identity + notes
    extras = P.EXTRAS[persona]["neutral"]
    if topic.route != "handoff":
        extras = extras + P.EXTRAS[persona]["positive"]
    if len(body) < 3:
        extras = tuple(e for e in extras if not any(k in e for k in LONG_ONLY_EXTRAS))
    arrived_by_now = (
        order is not None
        and order.delivered_on is not None
        and (order.delivered_on <= arrived.date())
    )
    banned = UNDELIVERED_ONLY_EXTRAS if arrived_by_now else DELIVERED_ONLY_EXTRAS
    if order is None:
        banned = DELIVERED_ONLY_EXTRAS + UNDELIVERED_ONLY_EXTRAS
    extras = tuple(e for e in extras if not any(k in e for k in banned))
    if extras and rng.random() < P.EXTRA_PROB[persona] and topic.name != "vendor_pitch":
        body.append(rng.choice(extras))
    second_topic = None
    if topic.name not in NO_SECOND_QUESTION and rng.random() < P.SECOND_QUESTION_PROB[persona]:
        options = [q for q in P.SECOND_QUESTIONS if q[0] != topic.name]
        second_topic, question = rng.choice(options)
        body.append(rng.choice(P.SECOND_QUESTION_LEADS) + question.format_map(ctx))

    text = agree(" ".join(b for b in body if b))
    text = apply_quality(text, quality, rng)
    if persona == "angry":
        text = shout(text, rng)

    messages, subject = _layout(channel, persona, quality, text, topic, plan, ctx, rng)
    if subject_number:
        subject = rng.choice(("Order {num}", "{num}", "{subject} - {num}", "Re: order {num}"))
        subject = subject.format(num=num, subject=_subject_text(topic, ctx, rng) or "Order")

    meta = {
        "topic": topic.name,
        "category": topic.category,
        "route": topic.route,
        "persona": persona,
        "quality": quality,
        "multi_question": second_topic is not None,
        "second_topic": second_topic,
        "flaw": plan.flaw,
        "gives_order_number": bool(num),
        "gives_email": customer_email is not None or typed_email,
        "refs": refs,
    }
    return Draft(channel, subject, messages, customer_email, meta)


def _subject_text(topic: Topic, ctx: dict[str, Any], rng: random.Random) -> str | None:
    return rng.choice(topic.subjects).format_map(ctx) if topic.subjects else None


def _layout(channel, persona, quality, text, topic, plan, ctx, rng):
    greeting = ""
    if rng.random() < P.GREETING_PROB[persona]:
        greeting = rng.choice(P.GREETINGS[persona]).format_map(ctx)
        if channel == "chat" and persona == "formal":
            greeting = rng.choice(("Hello,", "Good {tod},")).format_map(ctx)
    closing = rng.choice(P.CLOSINGS[persona]) if rng.random() < P.CLOSING_PROB[persona] else ""
    if plan.vendor_email:
        signoff = rng.choice(("The partnerships team", "Growth team", "Studio team"))
    elif plan.sender is not None:
        pool = P.FORMAL_SIGNOFFS if persona == "formal" else P.SIGNOFFS
        signoff = rng.choice(pool).format_map(ctx)
    else:
        signoff = ""
    if quality == "texting":
        greeting, closing = greeting.lower().rstrip(","), closing.lower().rstrip(".")

    if channel == "email":
        subject = _email_subject(topic, ctx, rng)
        sentences = _sentences(text)
        if len(sentences) > 3 and rng.random() < 0.6:
            cut = rng.randrange(2, len(sentences))
            paragraphs = [" ".join(sentences[:cut]), " ".join(sentences[cut:])]
        else:
            paragraphs = [text]
        lines: list[str] = []
        if greeting and rng.random() < 0.25 and persona in ("neutral", "annoyed", "chatty"):
            paragraphs[0] = f"{greeting} {paragraphs[0]}"
        elif greeting:
            lines += [greeting, ""]
        lines += "\n\n".join(paragraphs).split("\n")
        tail: list[str] = []
        if closing:
            tail.append(closing)
        if signoff and (persona != "terse" or rng.random() < 0.3):
            if closing and closing[-1].isalpha():  # "Thanks" -> "Thanks, Ana"
                tail[-1] = f"{closing}, {signoff}"
            else:
                tail.append(signoff)
        if tail:
            lines += ["", *"\n".join(tail).split("\n")]
        if rng.random() < 0.07:
            lines += ["", rng.choice(P.PHONE_FOOTERS)]
        return ["\n".join(lines).strip()], subject

    if channel == "web_form":
        if rng.random() < 0.65:
            subject = P.WEB_FORM_SUBJECTS[topic.category]
        else:
            subject = _subject_text(topic, ctx, rng)
        parts = []
        if greeting and rng.random() < 0.4:
            parts.append(greeting)
        parts.append(text)
        if closing and rng.random() < 0.6:
            parts.append(closing.rstrip(","))
            if signoff and rng.random() < 0.4:
                parts.append(signoff)
        sep = "\n" if rng.random() < 0.4 else " "
        return [sep.join(parts)], subject

    # Chat: short, often split over several messages, rarely signed.
    sentences = _sentences(text)
    messages: list[str] = []
    if greeting and rng.random() < 0.5:
        hello = (
            rng.choice(("hi", "hello", "hey there", "Hi", "hello?"))
            if rng.random() < 0.5
            else greeting.rstrip(",")
        )
        messages.append(hello)
    if len(sentences) >= 2 and rng.random() < 0.5:
        cut = rng.randrange(1, len(sentences))
        messages += [" ".join(sentences[:cut]), " ".join(sentences[cut:])]
    else:
        messages.append(text)
    if closing and rng.random() < 0.3:
        messages[-1] = f"{messages[-1]} {closing.rstrip(',')}"
    return messages, None


def _email_subject(topic: Topic, ctx: dict[str, Any], rng: random.Random) -> str | None:
    r = rng.random()
    if r < 0.70:
        subject = _subject_text(topic, ctx, rng)
    elif r < 0.85:
        subject = rng.choice(P.GENERIC_SUBJECTS)
    elif r < 0.93:
        subject = None
    else:
        subject = "Re: " + (_subject_text(topic, ctx, rng) or "Your order")
    if subject and rng.random() < 0.15:
        subject = subject.lower()
    return subject


# --- The whole set ------------------------------------------------------------------------


def topic_queue(count: int, rng: random.Random) -> list[Topic]:
    """Topics for ``count`` tickets in the designed proportions, in random order.

    Exact proportions (largest remainder), not independent draws: with only a few hundred
    tickets, independent draws can halve or double a 2% topic by luck.
    """
    total = sum(t.weight for t in TOPICS)
    exact = {t.name: count * t.weight / total for t in TOPICS}
    counts = {name: int(x) for name, x in exact.items()}
    by_remainder = sorted(exact, key=lambda n: (exact[n] - counts[n], n), reverse=True)
    for name in by_remainder[: count - sum(counts.values())]:
        counts[name] += 1
    queue = [TOPICS_BY_NAME[name] for name in counts for _ in range(counts[name])]
    rng.shuffle(queue)
    return queue


def generate(shop: ShopData, count: int = DEFAULT_COUNT, seed: int = DEFAULT_SEED) -> list[dict]:
    """Return ``count`` records, oldest first. Every ``ticket`` validates as a TicketInput."""
    rng = random.Random(seed)
    arrivals = sample_arrivals(count, shop.today, rng)
    picker = _Picker(shop, rng)
    queue = topic_queue(count, rng)
    records: list[dict] = []
    for index, arrived in enumerate(arrivals, start=1):
        plan = None
        # Take the next topic in the queue. If it cannot be true on this day (no order fits),
        # swap in the first later topic that can, so the overall mix stays as designed.
        for j in range(index - 1, len(queue)):
            plan = picker.plan(queue[j], arrived.date())
            if plan is not None:
                queue[index - 1], queue[j] = queue[j], queue[index - 1]
                break
        if plan is None:  # pragma: no cover - only with a nearly empty database
            plan = picker.plan(TOPICS_BY_NAME["delivery_time"], arrived.date())
            assert plan is not None
        picker.commit(plan)
        draft = write_ticket(plan, arrived, shop, rng)
        ticket = TicketInput(
            ticket_id=f"DEMO-{index:05d}",
            channel=draft.channel,
            customer_email=draft.customer_email,
            subject=draft.subject,
            messages=[Message(role="user", content=m) for m in draft.messages],
        )
        records.append(
            {
                "arrived_at": arrived.isoformat(),
                "ticket": ticket.model_dump(mode="json", exclude_defaults=True),
                "meta": draft.meta,
            }
        )
    return records


def write_records(records: list[dict], out: Path) -> str:
    """Write JSON Lines and return the SHA-256 of the file."""
    out.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records)
    out.write_bytes(data.encode("utf-8"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def read_records(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def main(argv: list[str] | None = None) -> int:
    from .summary import format_report, pick_samples, render_sample, summarize

    parser = argparse.ArgumentParser(
        prog="python -m demo.generate", description="Generate synthetic support tickets."
    )
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT, help="number of tickets")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="random seed")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="shop database")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="JSON Lines file to write")
    parser.add_argument(
        "--samples", type=int, default=10, help="sample tickets to print, chosen for variety"
    )
    parser.add_argument(
        "--random-samples", type=int, default=0, help="extra sample tickets chosen at random"
    )
    args = parser.parse_args(argv)
    if args.count < 1:
        parser.error("--count must be at least 1")
    try:
        shop = load_shop(args.db)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 1
    records = generate(shop, args.count, args.seed)
    digest = write_records(records, args.out)
    first, last = records[0]["arrived_at"], records[-1]["arrived_at"]
    info = {
        "generator_version": GENERATOR_VERSION,
        "seed": args.seed,
        "count": args.count,
        "shop_today": shop.today.isoformat(),
        "window_days": WINDOW_DAYS,
        "window_start": (shop.today - timedelta(days=WINDOW_DAYS - 1)).isoformat(),
        "first_arrival": first,
        "last_arrival": last,
        "database_content_sha256": content_digest(shop.path),
        "tickets_sha256": digest,
        "command": f"python -m demo.generate --count {args.count} --seed {args.seed}",
    }
    meta_path = args.out.with_suffix(".meta.json")
    meta_path.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(records)} tickets to {args.out}")
    print(f"tickets sha256: {digest}")
    print(f"database content sha256: {info['database_content_sha256']}")
    print()
    print(format_report(summarize(records, shop.today)))
    if args.samples:
        print()
        print(f"--- {args.samples} sample tickets ---")
        for record in pick_samples(records, args.samples, args.seed):
            print()
            print(render_sample(record))
    if args.random_samples:
        print()
        print(f"--- {args.random_samples} sample tickets chosen at random ---")
        for record in pick_samples(records, args.random_samples, args.seed, varied=False):
            print()
            print(render_sample(record))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
