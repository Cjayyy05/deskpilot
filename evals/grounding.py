"""Check that every expected fact in the golden set is true for the shop.

Each required fact names its ``source``:

- ``db:<table>/<key>/<column>``: the value in the generated database. Money columns are in
  cents. ``order_items`` has a two-part key, written ``LK-10189:2`` (order and line number).
- ``derived:<rule>/<args>``: a date computed from database dates with the shop's calendar
  (``agent.domains.shop.clock``). The rules are in ``DERIVED_RULES`` below.
- ``policy``, ``faq:<id>``, ``product:<id>``: the fact must be found in that text by the same
  matcher that grades replies. This proves the wording the case expects is the shop's own.

``check_case_grounding`` returns a list of problems; an empty list means every fact holds.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from functools import cache
from pathlib import Path

from agent.domains.shop.catalog import RETURN_WINDOW_DAYS, SHIPPING_METHODS
from agent.domains.shop.clock import add_business_days
from agent.domains.shop.content import load_knowledge_base, load_policy
from evals.cases import Fact, GoldenCase
from evals.matching import fact_found, normalize

_KEYS = {
    "orders": ("order_id",),
    "customers": ("customer_id",),
    "shipments": ("shipment_id",),
    "refunds": ("refund_id",),
    "returns": ("return_id",),
    "products": ("sku",),
    "order_items": ("order_id", "line_no"),
}

ORDER_ID = re.compile(r"\bLK-?(\d{5})\b", re.IGNORECASE)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SHOP_EMAIL_DOMAIN = "larkspoke.example"


@cache
def _documents() -> dict[str, str]:
    docs = {"policy": load_policy()}
    for entry in load_knowledge_base():
        prefix = "product" if entry.entry_id.startswith("product-") else "faq"
        key = entry.entry_id.removeprefix("product-") if prefix == "product" else entry.entry_id
        docs[f"{prefix}:{key}"] = f"{entry.title}\n{entry.body}"
    return docs


def shop_today(db: sqlite3.Connection) -> date:
    return date.fromisoformat(db.execute("SELECT value FROM meta WHERE key='today'").fetchone()[0])


def db_value(db: sqlite3.Connection, table: str, key: str, column: str) -> object:
    """One value from the database, or raise ``LookupError``."""
    if table not in _KEYS:
        raise LookupError(f"unknown table {table!r}")
    columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        raise LookupError(f"{table} has no column {column!r}")
    parts = key.split(":")
    key_cols = _KEYS[table]
    if len(parts) != len(key_cols):
        raise LookupError(f"{table} key needs {len(key_cols)} part(s), got {key!r}")
    where = " AND ".join(f"{c} = ?" for c in key_cols)
    row = db.execute(f"SELECT {column} FROM {table} WHERE {where}", parts).fetchone()
    if row is None:
        raise LookupError(f"no {table} row with key {key!r}")
    return row[0]


def _delivered_on(db: sqlite3.Connection, order_id: str) -> date:
    row = db.execute(
        "SELECT MAX(delivered_on) FROM shipments WHERE order_id = ?", (order_id,)
    ).fetchone()
    if row is None or row[0] is None:
        raise LookupError(f"{order_id} has no delivery date")
    return date.fromisoformat(row[0])


def _placed_on(db: sqlite3.Connection, order_id: str) -> date:
    return date.fromisoformat(str(db_value(db, "orders", order_id, "placed_on")))


def _add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return day.replace(year=year, month=month)


def _dispatch_date(db: sqlite3.Connection, order_id: str) -> date:
    return add_business_days(_placed_on(db, order_id), 1)


def _estimated_delivery(db: sqlite3.Connection, order_id: str) -> date:
    method = str(db_value(db, "orders", order_id, "shipping_method"))
    return add_business_days(
        _dispatch_date(db, order_id), SHIPPING_METHODS[method].max_business_days
    )


def _return_deadline(db: sqlite3.Connection, order_id: str) -> date:
    return _delivered_on(db, order_id) + timedelta(days=RETURN_WINDOW_DAYS)


def _warranty_end(db: sqlite3.Connection, order_id: str, sku: str) -> date:
    months = int(db_value(db, "products", sku, "warranty_months"))  # type: ignore[arg-type]
    if months == 0:
        raise LookupError(f"{sku} has no warranty")
    found = db.execute(
        "SELECT 1 FROM order_items WHERE order_id = ? AND sku = ?", (order_id, sku)
    ).fetchone()
    if found is None:
        raise LookupError(f"{order_id} has no item {sku}")
    return _add_months(_delivered_on(db, order_id), months)


def _new_order_dispatch(db: sqlite3.Connection) -> date:
    return add_business_days(shop_today(db), 1)


def _new_order_estimate(db: sqlite3.Connection, method: str) -> date:
    return add_business_days(_new_order_dispatch(db), SHIPPING_METHODS[method].max_business_days)


DERIVED_RULES: dict[str, Callable[..., date]] = {
    "dispatch_date": _dispatch_date,  # /<order>: next business day after it was placed
    "estimated_delivery": _estimated_delivery,  # /<order>: dispatch + longest transit time
    "return_deadline": _return_deadline,  # /<order>: delivery date + 30 days
    "warranty_end": _warranty_end,  # /<order>/<sku>: delivery date + warranty length
    "new_order_dispatch": _new_order_dispatch,  # an order placed today
    "new_order_estimate": _new_order_estimate,  # /<method>: an order placed today
}


def _db_matches(fact: Fact, value: object) -> bool:
    """Does the database value agree with the fact?"""
    if value is None:
        return False
    match fact.kind:
        case "money":
            return Decimal(int(value)) / 100 == fact.money  # type: ignore[call-overload]
        case "date":
            return date.fromisoformat(str(value)) == fact.date
        case "text":
            return normalize(str(value).replace("_", " ")) == normalize(fact.text or "")
        case "any_of":
            stored = normalize(str(value).replace("_", " "))
            return any(normalize(p) in stored or stored in normalize(p) for p in fact.any_of or ())
        case _:
            return fact_found(str(value), fact)


def check_fact(db: sqlite3.Connection, fact: Fact) -> str | None:
    """None if the fact holds for the shop, else what is wrong."""
    source = fact.source
    if source is None:
        return "required fact has no source"
    try:
        if source.startswith("db:"):
            table, key, column = source[3:].split("/")
            value = db_value(db, table, key, column)
            if not _db_matches(fact, value):
                return f"{source} is {value!r}, case expects {fact.describe()}"
        elif source.startswith("derived:"):
            rule, *args = source[8:].split("/")
            if rule not in DERIVED_RULES:
                return f"unknown derived rule {rule!r}"
            if fact.date is None:
                return "derived sources give dates; the fact is not a date"
            computed = DERIVED_RULES[rule](db, *args)
            if computed != fact.date:
                return f"{source} computes {computed}, case expects {fact.date}"
        else:
            text = _documents().get(source)
            if text is None:
                return f"no document {source!r}"
            if not fact_found(text, fact):
                return f"{fact.describe()} is not in {source}"
    except (LookupError, TypeError, ValueError) as exc:
        return f"{source}: {exc}"
    return None


def mentioned_order_ids(case: GoldenCase) -> set[str]:
    """Order numbers the customer wrote, normalised to ``LK-12345``."""
    found: set[str] = set()
    for m in case.messages:
        if m.role == "user":
            found.update(f"LK-{d}" for d in ORDER_ID.findall(m.content or ""))
    return found


def mentioned_emails(case: GoldenCase) -> set[str]:
    """Customer email addresses in the ticket: the channel's and any the customer wrote."""
    found = {case.customer_email.lower()} if case.customer_email else set()
    for m in case.messages:
        if m.role == "user":
            found.update(e.lower().rstrip(".") for e in EMAIL.findall(m.content or ""))
    return {e for e in found if not e.endswith("@" + SHOP_EMAIL_DOMAIN)}


def check_case_grounding(db: sqlite3.Connection, case: GoldenCase) -> list[str]:
    """Every problem with the case's references and facts. Empty means all good."""
    problems: list[str] = []

    def exists(table: str, key: str) -> bool:
        try:
            db_value(db, table, key, _KEYS[table][0])
        except LookupError:
            return False
        return True

    for order_id in case.orders:
        if not exists("orders", order_id):
            problems.append(f"order {order_id} is not in the database")
    for order_id in case.unknown_orders:
        if exists("orders", order_id):
            problems.append(f"order {order_id} is listed as unknown but exists")
    for customer_id in case.customers:
        if not exists("customers", customer_id):
            problems.append(f"customer {customer_id} is not in the database")

    emails = {
        row[0].lower(): row[1] for row in db.execute("SELECT email, customer_id FROM customers")
    }
    for email in case.unknown_emails:
        if email.lower() in emails:
            problems.append(f"email {email} is listed as unknown but exists")
    for email in mentioned_emails(case):
        if email in {e.lower() for e in case.unknown_emails}:
            continue
        if email not in emails:
            problems.append(f"email {email} is not a customer and not listed in unknown_emails")
        elif emails[email] not in case.customers:
            problems.append(f"email {email} belongs to {emails[email]}, not listed in customers")

    for order_id in mentioned_order_ids(case):
        if order_id not in case.orders and order_id not in case.unknown_orders:
            problems.append(f"ticket mentions {order_id}, not listed in orders or unknown_orders")

    for fact in case.expect.must_contain:
        problem = check_fact(db, fact)
        if problem:
            problems.append(f"{fact.describe()}: {problem}")
    return problems


def open_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    return conn
