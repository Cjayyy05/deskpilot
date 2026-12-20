"""Larkspoke Goods tools: read-only lookups over the shop database, and the two terminal tools.

Read tools (run by `ShopToolExecutor`):

- `get_order(order_id, email)`: one order, only when the email is the one on that order.
- `find_customer_orders(email)`: the orders of the customer with exactly that email.
- `search_knowledge_base(query)`: keyword search over the policy and knowledge base. Not
  offered to the model by default, because the whole knowledge base is in the prompt (see
  `build_tool_specs`).

Terminal tools (handled by the pipeline, never by the executor):

- `send_reply(reply, category, reply_kind)`
- `hand_off_to_human(reason, draft_reply, category)`

Rules enforced here, in code:

- Identity. A name is never enough. `get_order` returns the same "not found" answer whether
  the order does not exist or the email does not match, so it never confirms that someone
  else's order exists. `find_customer_orders` matches the whole email address (ignoring case
  and surrounding spaces, since email addresses are not case-sensitive in practice).
- No writes. The database is opened read-only (`mode=ro` and `PRAGMA query_only`).
- Today. Return windows, warranty and "lost parcel" facts are worked out from the shop's
  today (`clock.SHOP_TODAY` via the pipeline, or the database's `meta.today`), never from the
  computer's clock.

Money is given to the model as dollar strings such as "$177.95", so it never has to convert
cents itself.
"""

from __future__ import annotations

import json
import re
import sqlite3
from calendar import monthrange
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from agent.core.types import Category, HandoffReason, ReplyKind, ToolCall, ToolSpec
from agent.domains.shop import catalog
from agent.domains.shop.clock import add_business_days, business_days_between
from agent.domains.shop.content import (
    DEFAULT_DB_PATH,
    KnowledgeBaseEntry,
    load_knowledge_base,
    load_policy,
)

SEND_REPLY = "send_reply"
HAND_OFF = "hand_off_to_human"
TERMINAL_TOOLS = frozenset({SEND_REPLY, HAND_OFF})

GET_ORDER = "get_order"
FIND_CUSTOMER_ORDERS = "find_customer_orders"
SEARCH_KNOWLEDGE_BASE = "search_knowledge_base"
READ_TOOLS = frozenset({GET_ORDER, FIND_CUSTOMER_ORDERS, SEARCH_KNOWLEDGE_BASE})

ORDER_ID_PATTERN = re.compile(r"^\s*#?\s*(?:LK)?\s*-?\s*(\d{5})\s*$", re.IGNORECASE)
NOT_FOUND_MESSAGE = (
    "No order matches that order number together with that email address. Do not say "
    "whether the order number exists. Ask the customer to check both, once."
)
NO_ORDERS_MESSAGE = "No orders found for that email address."


# --- Tool specs -------------------------------------------------------------------

_EMAIL_PARAM = {
    "type": "string",
    "description": "The email address the customer gave for the order, exactly as given.",
}

GET_ORDER_SPEC = ToolSpec(
    name=GET_ORDER,
    description=(
        "Look up one order. Needs the order number (like LK-10042) and the email address used "
        "for the order. Returns 'not found' if the two do not belong together. Includes items, "
        "shipments and tracking, refunds, returns, dispatch/delivery estimates, and "
        "return-window and warranty dates worked out from the shop's today."
    ),
    parameters={
        "type": "object",
        "properties": {
            "order_id": {"type": "string", "description": "Order number, like LK-10042."},
            "email": _EMAIL_PARAM,
        },
        "required": ["order_id", "email"],
        "additionalProperties": False,
    },
)

FIND_CUSTOMER_ORDERS_SPEC = ToolSpec(
    name=FIND_CUSTOMER_ORDERS,
    description=(
        "List the orders placed with one email address, newest first, as short summaries. "
        "Use it when the customer gives their email but not the order number. Call get_order "
        "with the order number and the same email for full details."
    ),
    parameters={
        "type": "object",
        "properties": {"email": _EMAIL_PARAM},
        "required": ["email"],
        "additionalProperties": False,
    },
)

SEARCH_KNOWLEDGE_BASE_SPEC = ToolSpec(
    name=SEARCH_KNOWLEDGE_BASE,
    description="Search the shop policy, FAQ and product catalog by keywords.",
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string", "description": "A few keywords."}},
        "required": ["query"],
        "additionalProperties": False,
    },
)

_CATEGORY_PARAM = {
    "type": "string",
    "enum": [c.value for c in Category],
    "description": "What the ticket is about.",
}

SEND_REPLY_SPEC = ToolSpec(
    name=SEND_REPLY,
    description=(
        "Send a reply to the customer and close the ticket. Only for answers fully supported "
        "by the policy, the knowledge base or a tool result, or for one clarifying question. "
        "Never for anything on the handoff list."
    ),
    parameters={
        "type": "object",
        "properties": {
            "reply": {"type": "string", "description": "The full reply, plain text."},
            "category": _CATEGORY_PARAM,
            "reply_kind": {
                "type": "string",
                "enum": [k.value for k in ReplyKind],
                "description": "'answer', or 'clarifying_question' when asking the customer "
                "for missing details such as the order number and email.",
            },
        },
        "required": ["reply", "category", "reply_kind"],
        "additionalProperties": False,
    },
)

HAND_OFF_SPEC = ToolSpec(
    name=HAND_OFF,
    description=(
        "Pass the ticket to a human on the support team, with a reason code and a draft "
        "reply the human can edit and send. Use this whenever a handoff rule applies or you "
        "are unsure."
    ),
    parameters={
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "enum": [r.value for r in HandoffReason],
                "description": "The handoff reason code.",
            },
            "draft_reply": {
                "type": "string",
                "description": "A draft reply to the customer for the human to review. Include "
                "the facts you found. Promise nothing the support team has not done.",
            },
            "category": _CATEGORY_PARAM,
        },
        "required": ["reason", "draft_reply", "category"],
        "additionalProperties": False,
    },
)


def build_tool_specs(*, include_search: bool = False) -> list[ToolSpec]:
    """The tools offered to the model, read tools first and terminal tools last."""
    specs = [GET_ORDER_SPEC, FIND_CUSTOMER_ORDERS_SPEC]
    if include_search:
        specs.append(SEARCH_KNOWLEDGE_BASE_SPEC)
    return [*specs, SEND_REPLY_SPEC, HAND_OFF_SPEC]


# --- Helpers ----------------------------------------------------------------------


def normalize_order_id(value: str) -> str | None:
    """'LK-10042', 'lk10042', '#10042' or '10042' becomes 'LK-10042'. Anything else is None."""
    match = ORDER_ID_PATTERN.match(value or "")
    return f"LK-{match.group(1)}" if match else None


def normalize_email(value: str) -> str:
    return (value or "").strip().lower()


def money(cents: int | None) -> str | None:
    if cents is None:
        return None
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}${cents // 100:,}.{cents % 100:02d}"


def add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year, month = start.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def _d(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _warranty_label(months: int) -> str:
    if months == 0:
        return "none beyond the 30-day return window"
    if months % 12 == 0:
        years = months // 12
        return f"{years} year" + ("s" if years > 1 else "")
    return f"{months} months"


class ToolArgumentError(ValueError):
    """The model called a tool with missing or malformed arguments."""


def _require_str(args: dict[str, Any], name: str) -> str:
    if "_invalid_arguments" in args:
        raise ToolArgumentError("the arguments were not a valid JSON object")
    value = args.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(f"'{name}' is required and must be a non-empty string")
    return value.strip()


# --- Executor ---------------------------------------------------------------------


class ShopToolExecutor:
    """Runs the read tools against the shop's SQLite database. Satisfies `ToolExecutor`.

    Expected problems (not found, bad arguments, unknown tool) come back as JSON results.
    A real failure, such as a missing or broken database, raises.
    """

    def __init__(
        self,
        db_path: Path = DEFAULT_DB_PATH,
        *,
        today: date | None = None,
        knowledge_base: list[KnowledgeBaseEntry] | None = None,
        policy: str | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        if not self.db_path.is_file():
            raise FileNotFoundError(
                f"shop database not found at {self.db_path}. Build it with: "
                "uv run python -m agent.domains.shop.build_db"
            )
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = 'today'").fetchone()
        if row is None:
            raise ValueError(f"{self.db_path} has no meta.today; rebuild the database")
        self.db_today = date.fromisoformat(row["value"])
        self.today = today or self.db_today
        self._knowledge_base = knowledge_base
        self._policy = policy

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """A read-only connection, closed afterwards. One per lookup: SQLite opens fast."""
        conn = sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON")
            yield conn
        finally:
            conn.close()

    def execute(self, call: ToolCall) -> str:
        try:
            if call.name == GET_ORDER:
                result = self.get_order(
                    _require_str(call.arguments, "order_id"), _require_str(call.arguments, "email")
                )
            elif call.name == FIND_CUSTOMER_ORDERS:
                result = self.find_customer_orders(_require_str(call.arguments, "email"))
            elif call.name == SEARCH_KNOWLEDGE_BASE:
                result = self.search_knowledge_base(_require_str(call.arguments, "query"))
            elif call.name in TERMINAL_TOOLS:
                result = {"error": f"{call.name} ends the ticket and is not run as a lookup"}
            else:
                result = {"error": f"unknown tool '{call.name}'"}
        except ToolArgumentError as exc:
            result = {"error": f"bad arguments for {call.name}: {exc}"}
        return json.dumps(result, ensure_ascii=False)

    # --- get_order ---

    def get_order(self, order_id: str, email: str) -> dict[str, Any]:
        normalized = normalize_order_id(order_id)
        if normalized is None:
            return {
                "found": False,
                "message": "That is not a valid order number. Order numbers look like LK-10042.",
            }
        with self._connect() as conn:
            order = conn.execute(
                """
                SELECT o.*, c.first_name AS customer_first_name
                FROM orders o JOIN customers c ON c.customer_id = o.customer_id
                WHERE o.order_id = ? AND lower(c.email) = ?
                """,
                (normalized, normalize_email(email)),
            ).fetchone()
            if order is None:
                return {"found": False, "message": NOT_FOUND_MESSAGE}
            items = conn.execute(
                """
                SELECT i.*, p.name, p.warranty_months, p.final_sale
                FROM order_items i JOIN products p ON p.sku = i.sku
                WHERE i.order_id = ? ORDER BY i.line_no
                """,
                (normalized,),
            ).fetchall()
            shipments = conn.execute(
                "SELECT * FROM shipments WHERE order_id = ? ORDER BY shipment_id", (normalized,)
            ).fetchall()
            refunds = conn.execute(
                "SELECT * FROM refunds WHERE order_id = ? ORDER BY refund_id", (normalized,)
            ).fetchall()
            returns = conn.execute(
                "SELECT * FROM returns WHERE order_id = ? ORDER BY return_id", (normalized,)
            ).fetchall()
        return self._order_view(order, items, shipments, refunds, returns)

    def _order_view(self, order, items, shipments, refunds, returns) -> dict[str, Any]:
        today = self.today
        delivered_by_shipment = {s["shipment_id"]: _d(s["delivered_on"]) for s in shipments}
        method = catalog.SHIPPING_METHODS[order["shipping_method"]]
        view: dict[str, Any] = {
            "found": True,
            "shop_today": today.isoformat(),
            "order_id": order["order_id"],
            "customer_first_name": order["customer_first_name"],
            "placed_on": order["placed_on"],
            "status": order["status"],
            "can_still_be_changed_or_cancelled": order["status"] == "processing",
            "shipping_method": method.label,
            "subtotal": money(order["subtotal_cents"]),
            "shipping": money(order["shipping_cents"]),
            "total": money(order["total_cents"]),
            "payment_method": order["payment_method"],
            "ship_to": {
                "name": order["ship_to_name"],
                "city": order["ship_to_city"],
                "state": order["ship_to_state"],
            },
        }
        if order["status"] == "processing":
            placed_on = date.fromisoformat(order["placed_on"])
            dispatch_on = add_business_days(placed_on, catalog.DISPATCH_BUSINESS_DAYS)
            view["dispatch_expected_on"] = dispatch_on.isoformat()
            view["estimated_delivery"] = add_business_days(
                dispatch_on, method.max_business_days
            ).isoformat()
        if order["cancelled_on"]:
            view["cancelled_on"] = order["cancelled_on"]
            view["cancel_reason"] = order["cancel_reason"]

        view["items"] = []
        for item in items:
            entry: dict[str, Any] = {
                "line_no": item["line_no"],
                "sku": item["sku"],
                "name": item["name"],
                "quantity": item["quantity"],
                "unit_price": money(item["unit_price_cents"]),
                "status": item["status"],
                "final_sale": bool(item["final_sale"]),
                "warranty": _warranty_label(item["warranty_months"]),
            }
            if item["personalization"]:
                entry["personalization"] = item["personalization"]
            if item["shipment_id"]:
                entry["shipment_id"] = item["shipment_id"]
            if item["expected_ship_on"]:
                entry["expected_ship_on"] = item["expected_ship_on"]
            delivered = delivered_by_shipment.get(item["shipment_id"])
            if delivered is not None and item["status"] in ("delivered", "returned"):
                last_day = delivered + timedelta(days=catalog.RETURN_WINDOW_DAYS)
                entry["delivered_on"] = delivered.isoformat()
                entry["return_window_last_day"] = last_day.isoformat()
                entry["return_window_open"] = today <= last_day and item["status"] == "delivered"
                if entry["return_window_open"]:
                    entry["return_window_days_left_including_today"] = (last_day - today).days + 1
                if item["warranty_months"]:
                    ends = add_months(delivered, item["warranty_months"])
                    entry["warranty_ends_on"] = ends.isoformat()
                    entry["warranty_active"] = today <= ends
            view["items"].append(entry)

        view["shipments"] = []
        for s in shipments:
            last_event_on = _d(s["last_event_on"])
            estimate = _d(s["revised_estimate"]) or _d(s["estimated_delivery"])
            quiet_days = business_days_between(last_event_on, today) if last_event_on else 0
            entry = {
                "shipment_id": s["shipment_id"],
                "carrier": s["carrier"],
                "tracking_number": s["tracking_number"],
                "tracking_url": s["tracking_url"],
                "shipped_on": s["shipped_on"],
                "estimated_delivery": s["estimated_delivery"],
                "status": s["status"],
                "last_event": s["last_event"],
                "last_event_on": s["last_event_on"],
            }
            if s["revised_estimate"]:
                entry["revised_estimate"] = s["revised_estimate"]
            if s["delivered_on"]:
                entry["delivered_on"] = s["delivered_on"]
            else:
                entry["business_days_since_last_tracking_update"] = quiet_days
                entry["past_estimated_delivery"] = estimate is not None and today > estimate
                entry["treat_as_lost"] = quiet_days >= catalog.LOST_AFTER_BUSINESS_DAYS
            view["shipments"].append(entry)

        view["refunds"] = [
            {
                "refund_id": r["refund_id"],
                "amount": money(r["amount_cents"]),
                "reason": r["reason"],
                "issued_on": r["issued_on"],
            }
            for r in refunds
        ]
        view["returns"] = [
            {
                "return_id": r["return_id"],
                "line_no": r["line_no"],
                "reason": r["reason"],
                "requested_on": r["requested_on"],
                "received_on": r["received_on"],
                "label_fee": money(r["label_fee_cents"]),
                "refund_id": r["refund_id"],
            }
            for r in returns
        ]
        return view

    # --- find_customer_orders ---

    def find_customer_orders(self, email: str) -> dict[str, Any]:
        normalized = normalize_email(email)
        with self._connect() as conn:
            customer = conn.execute(
                "SELECT customer_id, first_name FROM customers WHERE lower(email) = ?",
                (normalized,),
            ).fetchone()
            if customer is None:
                return {"email": normalized, "orders": [], "message": NO_ORDERS_MESSAGE}
            orders = conn.execute(
                """
                SELECT order_id, placed_on, status, total_cents FROM orders
                WHERE customer_id = ? ORDER BY placed_on DESC, order_id DESC
                """,
                (customer["customer_id"],),
            ).fetchall()
            items = conn.execute(
                """
                SELECT i.order_id, p.name, i.quantity FROM order_items i
                JOIN products p ON p.sku = i.sku JOIN orders o ON o.order_id = i.order_id
                WHERE o.customer_id = ? ORDER BY i.order_id, i.line_no
                """,
                (customer["customer_id"],),
            ).fetchall()
        if not orders:
            # Same answer as an unknown email, so it does not reveal that an account exists.
            return {"email": normalized, "orders": [], "message": NO_ORDERS_MESSAGE}
        names: dict[str, list[str]] = {}
        for row in items:
            label = row["name"] if row["quantity"] == 1 else f"{row['name']} x{row['quantity']}"
            names.setdefault(row["order_id"], []).append(label)
        return {
            "email": normalized,
            "customer_first_name": customer["first_name"],
            "orders": [
                {
                    "order_id": o["order_id"],
                    "placed_on": o["placed_on"],
                    "status": o["status"],
                    "total": money(o["total_cents"]),
                    "items": names.get(o["order_id"], []),
                }
                for o in orders
            ],
        }

    # --- search_knowledge_base ---

    def search_knowledge_base(self, query: str, *, limit: int = 3) -> dict[str, Any]:
        passages = self._passages()
        terms = _terms(query)
        scored = []
        for passage in passages:
            words = _terms(passage["title"] + " " + passage["text"])
            score = sum(words.count(t) for t in set(terms)) + 2 * sum(
                1 for t in set(terms) if t in _terms(passage["title"])
            )
            if score:
                scored.append((score, passage))
        scored.sort(key=lambda pair: -pair[0])
        return {"query": query, "results": [p for _, p in scored[:limit]]}

    def _passages(self) -> list[dict[str, str]]:
        entries = (
            self._knowledge_base if self._knowledge_base is not None else load_knowledge_base()
        )
        passages = [{"id": e.entry_id, "title": e.title, "text": e.body} for e in entries]
        policy = self._policy if self._policy is not None else load_policy()
        for section in re.split(r"\n(?=## )", policy):
            title = section.splitlines()[0].lstrip("# ").strip()
            passages.append({"id": f"policy:{title}", "title": title, "text": section.strip()})
        return passages


_STOPWORDS = frozenset(
    "a an and are be can do does for how i in is it my of on or the to what when where "
    "will with you your".split()
)


def _terms(value: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", value.lower()) if w not in _STOPWORDS]
