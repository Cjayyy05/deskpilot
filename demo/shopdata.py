"""Read the shop database, read-only, into plain objects the ticket generator can choose from.

The generator never writes to the database. It opens it with SQLite's read-only URI mode.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from agent.domains.shop.catalog import PRODUCTS_BY_SKU
from agent.domains.shop.content import DEFAULT_DB_PATH

__all__ = ["DEFAULT_DB_PATH", "Customer", "Item", "Order", "Shipment", "ShopData", "load_shop"]


@dataclass(frozen=True)
class Customer:
    customer_id: str
    first_name: str
    last_name: str
    email: str
    city: str
    state: str


@dataclass(frozen=True)
class Item:
    line_no: int
    sku: str
    name: str
    quantity: int
    personalization: str
    status: str
    warranty_months: int
    final_sale: bool


@dataclass(frozen=True)
class Shipment:
    shipment_id: str
    tracking_number: str
    shipped_on: date | None
    estimated_delivery: date | None
    delivered_on: date | None
    status: str
    last_event_on: date | None


@dataclass
class Order:
    order_id: str
    customer_id: str
    placed_on: date
    status: str
    shipping_method: str
    total_cents: int
    payment_method: str
    cancelled_on: date | None
    items: list[Item] = field(default_factory=list)
    shipments: list[Shipment] = field(default_factory=list)
    refund_dates: list[date] = field(default_factory=list)
    return_requested: list[date] = field(default_factory=list)

    @property
    def first_shipped_on(self) -> date | None:
        dates = [s.shipped_on for s in self.shipments if s.shipped_on]
        return min(dates) if dates else None

    @property
    def delivered_on(self) -> date | None:
        """The date the whole order arrived, or None if any shipment is still out."""
        if not self.shipments or any(s.delivered_on is None for s in self.shipments):
            return None
        return max(s.delivered_on for s in self.shipments if s.delivered_on)

    @property
    def has_warranty_item(self) -> bool:
        return any(i.warranty_months > 0 for i in self.items)


@dataclass
class ShopData:
    today: date
    customers: dict[str, Customer]
    orders: dict[str, Order]
    path: Path

    @property
    def emails(self) -> set[str]:
        return {c.email.lower() for c in self.customers.values()}

    def orders_of(self, customer_id: str) -> list[Order]:
        return [o for o in self.orders.values() if o.customer_id == customer_id]


def _d(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def load_shop(path: Path = DEFAULT_DB_PATH) -> ShopData:
    """Load customers and orders. Raises FileNotFoundError with the build command if missing."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"{path} does not exist. Build it first: "
            "uv run --no-sync python -m agent.domains.shop.build_db"
        )
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        today = date.fromisoformat(
            conn.execute("SELECT value FROM meta WHERE key = 'today'").fetchone()[0]
        )
        customers = {
            r["customer_id"]: Customer(
                r["customer_id"], r["first_name"], r["last_name"], r["email"], r["city"], r["state"]
            )
            for r in conn.execute("SELECT * FROM customers ORDER BY customer_id")
        }
        orders: dict[str, Order] = {}
        for r in conn.execute("SELECT * FROM orders ORDER BY order_id"):
            orders[r["order_id"]] = Order(
                order_id=r["order_id"],
                customer_id=r["customer_id"],
                placed_on=date.fromisoformat(r["placed_on"]),
                status=r["status"],
                shipping_method=r["shipping_method"],
                total_cents=r["total_cents"],
                payment_method=r["payment_method"],
                cancelled_on=_d(r["cancelled_on"]),
            )
        for r in conn.execute("SELECT * FROM order_items ORDER BY order_id, line_no"):
            product = PRODUCTS_BY_SKU[r["sku"]]
            orders[r["order_id"]].items.append(
                Item(
                    line_no=r["line_no"],
                    sku=r["sku"],
                    name=product.name,
                    quantity=r["quantity"],
                    personalization=r["personalization"] or "",
                    status=r["status"],
                    warranty_months=product.warranty_months,
                    final_sale=product.final_sale,
                )
            )
        for r in conn.execute("SELECT * FROM shipments ORDER BY shipment_id"):
            orders[r["order_id"]].shipments.append(
                Shipment(
                    shipment_id=r["shipment_id"],
                    tracking_number=r["tracking_number"],
                    shipped_on=_d(r["shipped_on"]),
                    estimated_delivery=_d(r["estimated_delivery"]),
                    delivered_on=_d(r["delivered_on"]),
                    status=r["status"],
                    last_event_on=_d(r["last_event_on"]),
                )
            )
        for r in conn.execute("SELECT order_id, issued_on FROM refunds ORDER BY refund_id"):
            orders[r["order_id"]].refund_dates.append(date.fromisoformat(r["issued_on"]))
        for r in conn.execute("SELECT order_id, requested_on FROM returns ORDER BY return_id"):
            orders[r["order_id"]].return_requested.append(date.fromisoformat(r["requested_on"]))
    finally:
        conn.close()
    return ShopData(today=today, customers=customers, orders=orders, path=path)
