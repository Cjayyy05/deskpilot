"""Build the Larkspoke Goods SQLite database from scratch.

    uv run python -m agent.domains.shop.build_db

The database is synthetic. The same seed always produces identical data. Dates are placed
relative to the shop's fixed "today" (see ``clock.py``), which is stored in the ``meta`` table.
The hand-made awkward cases (``AWKWARD_CASES``) do not depend on the seed at all; only the
other ("random") customers and orders do. ``awkward_cases.md`` lists the cases.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from agent.domains.shop.catalog import (
    CANCELLATION_REFUND_BUSINESS_DAYS,
    CURRENCY,
    DISPATCH_BUSINESS_DAYS,
    PRODUCTS,
    PRODUCTS_BY_SKU,
    RETURN_LABEL_FEE_CENTS,
    RETURN_REFUND_BUSINESS_DAYS,
    RETURN_WINDOW_DAYS,
    SHIPPING_METHODS,
    SHOP_NAME,
    SHOP_TIMEZONE,
    shipping_cost_cents,
)
from agent.domains.shop.clock import SHOP_TODAY, add_business_days, is_business_day
from agent.domains.shop.content import DEFAULT_DB_PATH

GENERATOR_VERSION = "1"
DEFAULT_SEED = 20261105
SCHEMA_VERSION = 1

# Random orders take every order number from LK-10001 to LK-10200 that an awkward case does
# not hold. Two awkward cases are older orders numbered below that range.
ORDER_NUMBER_RANGE = range(10001, 10201)
CUSTOMER_NUMBER_RANGE = range(1001, 1081)
# Random orders are placed on days from (today - ORDER_HISTORY_DAYS) to today.
ORDER_HISTORY_DAYS = 120

SCHEMA = """
CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE products (
    sku             TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    category        TEXT NOT NULL,
    price_cents     INTEGER NOT NULL CHECK (price_cents > 0),
    warranty_months INTEGER NOT NULL CHECK (warranty_months >= 0),
    final_sale      INTEGER NOT NULL CHECK (final_sale IN (0, 1))
);

CREATE TABLE customers (
    customer_id   TEXT PRIMARY KEY,
    first_name    TEXT NOT NULL,
    last_name     TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    phone         TEXT,
    address_line1 TEXT NOT NULL,
    city          TEXT NOT NULL,
    state         TEXT NOT NULL,
    postal_code   TEXT NOT NULL,
    created_on    TEXT NOT NULL
);

CREATE TABLE orders (
    order_id            TEXT PRIMARY KEY,
    customer_id         TEXT NOT NULL REFERENCES customers (customer_id),
    placed_on           TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('processing', 'partially_shipped',
                            'shipped', 'delivered', 'cancelled', 'returned')),
    shipping_method     TEXT NOT NULL CHECK (shipping_method IN ('standard', 'express',
                            'overnight')),
    subtotal_cents      INTEGER NOT NULL,
    shipping_cents      INTEGER NOT NULL,
    total_cents         INTEGER NOT NULL,
    payment_method      TEXT NOT NULL CHECK (payment_method IN ('card', 'store_credit')),
    ship_to_name        TEXT NOT NULL,
    ship_to_line1       TEXT NOT NULL,
    ship_to_city        TEXT NOT NULL,
    ship_to_state       TEXT NOT NULL,
    ship_to_postal_code TEXT NOT NULL,
    cancelled_on        TEXT,
    cancel_reason       TEXT,
    CHECK (total_cents = subtotal_cents + shipping_cents)
);

CREATE TABLE shipments (
    shipment_id        TEXT PRIMARY KEY,
    order_id           TEXT NOT NULL REFERENCES orders (order_id),
    carrier            TEXT NOT NULL,
    tracking_number    TEXT NOT NULL UNIQUE,
    tracking_url       TEXT NOT NULL,
    shipped_on         TEXT NOT NULL,
    estimated_delivery TEXT NOT NULL,
    revised_estimate   TEXT,
    delivered_on       TEXT,
    status             TEXT NOT NULL CHECK (status IN ('in_transit', 'delayed', 'delivered')),
    last_event         TEXT NOT NULL,
    last_event_on      TEXT NOT NULL
);

CREATE TABLE order_items (
    order_id         TEXT NOT NULL REFERENCES orders (order_id),
    line_no          INTEGER NOT NULL,
    sku              TEXT NOT NULL REFERENCES products (sku),
    quantity         INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_cents INTEGER NOT NULL,
    personalization  TEXT,
    status           TEXT NOT NULL CHECK (status IN ('awaiting_dispatch', 'backordered',
                         'shipped', 'delivered', 'cancelled', 'returned')),
    shipment_id      TEXT REFERENCES shipments (shipment_id),
    expected_ship_on TEXT,
    PRIMARY KEY (order_id, line_no)
);

CREATE TABLE refunds (
    refund_id    TEXT PRIMARY KEY,
    order_id     TEXT NOT NULL REFERENCES orders (order_id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    reason       TEXT NOT NULL CHECK (reason IN ('cancellation', 'return')),
    issued_on    TEXT NOT NULL
);

CREATE TABLE returns (
    return_id       TEXT PRIMARY KEY,
    order_id        TEXT NOT NULL,
    line_no         INTEGER NOT NULL,
    reason          TEXT NOT NULL,
    requested_on    TEXT NOT NULL,
    received_on     TEXT,
    label_fee_cents INTEGER NOT NULL,
    refund_id       TEXT REFERENCES refunds (refund_id),
    FOREIGN KEY (order_id, line_no) REFERENCES order_items (order_id, line_no)
);

CREATE INDEX idx_orders_customer ON orders (customer_id);
CREATE INDEX idx_customers_last_name ON customers (last_name, first_name);
CREATE INDEX idx_shipments_order ON shipments (order_id);
"""

TABLES = (
    "meta",
    "products",
    "customers",
    "orders",
    "shipments",
    "order_items",
    "refunds",
    "returns",
)


# ---------------------------------------------------------------------------
# In-memory records
# ---------------------------------------------------------------------------


@dataclass
class Customer:
    customer_id: str
    first_name: str
    last_name: str
    email: str
    phone: str | None
    address_line1: str
    city: str
    state: str
    postal_code: str
    created_on: date | None = None


@dataclass
class Line:
    sku: str
    quantity: int = 1
    personalization: str | None = None
    status: str = "awaiting_dispatch"
    shipment_id: str | None = None
    expected_ship_on: date | None = None


@dataclass
class Shipment:
    shipment_id: str
    carrier: str
    tracking_number: str
    shipped_on: date
    estimated_delivery: date
    status: str
    last_event: str
    last_event_on: date
    delivered_on: date | None = None
    revised_estimate: date | None = None


@dataclass
class Refund:
    refund_id: str
    amount_cents: int
    reason: str
    issued_on: date


@dataclass
class Return:
    return_id: str
    line_no: int
    reason: str
    requested_on: date
    received_on: date | None
    label_fee_cents: int
    refund_id: str | None


@dataclass
class Order:
    order_id: str
    customer: Customer
    placed_on: date
    shipping_method: str
    lines: list[Line]
    status: str = "processing"
    payment_method: str = "card"
    cancelled_on: date | None = None
    cancel_reason: str | None = None
    shipments: list[Shipment] = field(default_factory=list)
    refunds: list[Refund] = field(default_factory=list)
    returns: list[Return] = field(default_factory=list)

    @property
    def number(self) -> str:
        return self.order_id.removeprefix("LK-")

    @property
    def subtotal_cents(self) -> int:
        return sum(PRODUCTS_BY_SKU[ln.sku].price_cents * ln.quantity for ln in self.lines)

    @property
    def shipping_cents(self) -> int:
        return shipping_cost_cents(self.shipping_method, self.subtotal_cents)

    @property
    def total_cents(self) -> int:
        return self.subtotal_cents + self.shipping_cents

    @property
    def dispatch_on(self) -> date:
        return add_business_days(self.placed_on, DISPATCH_BUSINESS_DAYS)


def tracking_url(tracking_number: str) -> str:
    return f"https://track.example.com/{tracking_number}"


def ship(
    order: Order,
    line_indexes: list[int],
    tracking_number: str,
    *,
    shipped_on: date | None = None,
    delivered_on: date | None = None,
    status: str | None = None,
    last_event: str | None = None,
    last_event_on: date | None = None,
    revised_estimate: date | None = None,
) -> Shipment:
    """Add a shipment to an order for the given lines. Defaults describe a normal parcel."""
    method = SHIPPING_METHODS[order.shipping_method]
    shipped_on = shipped_on or order.dispatch_on
    estimated = add_business_days(shipped_on, method.max_business_days)
    if status is None:
        status = "delivered" if delivered_on else "in_transit"
    if last_event is None:
        last_event = "Delivered" if delivered_on else "Picked up by carrier"
    if last_event_on is None:
        last_event_on = delivered_on or shipped_on
    shipment = Shipment(
        shipment_id=f"SH-{order.number}-{len(order.shipments) + 1}",
        carrier=method.carrier,
        tracking_number=tracking_number,
        shipped_on=shipped_on,
        estimated_delivery=estimated,
        status=status,
        last_event=last_event,
        last_event_on=last_event_on,
        delivered_on=delivered_on,
        revised_estimate=revised_estimate,
    )
    order.shipments.append(shipment)
    for i in line_indexes:
        order.lines[i].shipment_id = shipment.shipment_id
        order.lines[i].status = "delivered" if delivered_on else "shipped"
    return shipment


def cancel(order: Order, on: date, reason: str, refund_on: date) -> None:
    order.status = "cancelled"
    order.cancelled_on = on
    order.cancel_reason = reason
    for line in order.lines:
        line.status = "cancelled"
    order.refunds.append(
        Refund(f"RF-{order.number}-1", order.total_cents, "cancellation", refund_on)
    )


def return_all(
    order: Order, reason: str, requested_on: date, received_on: date, refund_on: date
) -> None:
    """Return every line of a delivered order, with the label fee taken off the refund."""
    refund_id = f"RF-{order.number}-{len(order.refunds) + 1}"
    order.refunds.append(
        Refund(refund_id, order.subtotal_cents - RETURN_LABEL_FEE_CENTS, "return", refund_on)
    )
    for i, line in enumerate(order.lines):
        line.status = "returned"
        # The single label fee is recorded against the first line.
        fee = RETURN_LABEL_FEE_CENTS if i == 0 else 0
        order.returns.append(
            Return(
                return_id=f"RT-{order.number}-{i + 1}",
                line_no=i + 1,
                reason=reason,
                requested_on=requested_on,
                received_on=received_on,
                label_fee_cents=fee,
                refund_id=refund_id,
            )
        )
    order.status = "returned"


# ---------------------------------------------------------------------------
# Awkward cases: hand-made, independent of the seed
# ---------------------------------------------------------------------------

# Name -> (kind, identifier, what makes it awkward). awkward_cases.md explains each one.
AWKWARD_CASES: dict[str, tuple[str, str, str]] = {
    "delayed_order": ("order", "LK-10184", "Express parcel past its estimate; carrier delay"),
    "partly_shipped_order": ("order", "LK-10189", "One item in transit, one backordered"),
    "past_return_window": ("order", "LK-10136", "Delivered 31 days ago; window closed yesterday"),
    "return_window_last_day": ("order", "LK-10143", "Delivered 30 days ago; today is the last day"),
    "just_inside_return_window": ("order", "LK-10141", "Delivered 29 days ago; one day left"),
    "cancelled_order": ("order", "LK-10171", "Cancelled before dispatch and refunded"),
    "similar_name_sarah": ("customer", "C-1007", "Sarah Lindqvist; compare C-1043"),
    "similar_name_sara": ("customer", "C-1043", "Sara Lindquist; compare C-1007"),
    "same_name_daniel_a": ("customer", "C-1018", "Daniel Okafor in Texas; same name as C-1066"),
    "same_name_daniel_b": ("customer", "C-1066", "Daniel Okafor in Georgia; same name as C-1018"),
    "processing_order": ("order", "LK-10200", "Placed today, not dispatched; still changeable"),
    "final_sale_item": ("order", "LK-10174", "Inside return window but has a personalized tag"),
    "lost_in_transit": ("order", "LK-10162", "No tracking update for 14 business days"),
    "warranty_active": (
        "order",
        "LK-09871",
        "Lamp delivered Feb 2026; outside returns, in warranty",
    ),
    "warranty_expired": ("order", "LK-09412", "Charging pad delivered Sep 2025; warranty over"),
    "free_shipping_threshold": ("order", "LK-10152", "Subtotal exactly $60.00; Standard is free"),
    "below_free_shipping": ("order", "LK-10200", "Subtotal $58.00; Standard costs $5.95"),
    "returned_and_refunded": ("order", "LK-10113", "Returned; refund minus $6.50 label fee"),
    "in_transit_on_time": ("order", "LK-10195", "Express parcel in transit, due tomorrow"),
    "many_orders_customer": ("customer", "C-1036", "Grace Whitfield, six orders"),
    "customer_without_orders": ("customer", "C-1080", "Owen Dalby, account with no orders"),
}


def _special_customers() -> dict[str, Customer]:
    # fmt: off
    rows = [
        ("C-1007", "Sarah", "Lindqvist", "sarah.lindqvist@example.com", "503",
         "214 Copperleaf Lane", "Alder Hollow", "OR", "97031", date(2025, 3, 14)),
        ("C-1043", "Sara", "Lindquist", "sara.lindquist@example.net", "612",
         "88 Quarry Bend Road", "Millbrook Rapids", "MN", "55418", date(2025, 11, 2)),
        ("C-1018", "Daniel", "Okafor", "daniel.okafor@example.com", "512",
         "1450 Saltgrass Drive", "Cedar Wells", "TX", "78745", date(2025, 6, 9)),
        ("C-1066", "Daniel", "Okafor", "d.okafor@example.org", "404",
         "37 Juniper Hollow Court", "Pine Ridge Crossing", "GA", "30307", date(2026, 4, 21)),
        ("C-1025", "Marcus", "Feld", "marcus.feld@example.com", "617",
         "9 Lanternfield Way", "Harrow Point", "MA", "02134", date(2025, 8, 30)),
        ("C-1031", "Imani", "Brooks", "imani.brooks@example.net", "312",
         "602 Wrenfield Avenue", "Lake Corvin", "IL", "60614", date(2026, 1, 17)),
        ("C-1052", "Tomasz", "Wierzbicki", "tomasz.w@example.org", "216",
         "75 Ironbark Street", "North Elmsford", "OH", "44113", date(2026, 2, 3)),
        ("C-1059", "Helen", "Achterberg", "helen.achterberg@example.com", "919",
         "1201 Bramwell Road", "Foxglove Mills", "NC", "27601", date(2025, 9, 10)),
        ("C-1012", "Ravi", "Menon", "ravi.menon@example.net", "206",
         "48 Tidewater Lane", "Seabright Hollow", "WA", "98103", date(2025, 12, 1)),
        ("C-1036", "Grace", "Whitfield", "grace.whitfield@example.com", "303",
         "310 Larchmont Terrace", "Silverpine", "CO", "80205", date(2025, 5, 22)),
        ("C-1080", "Owen", "Dalby", "owen.dalby@example.org", "802",
         "5 Mossy Gate Road", "Kestrel Falls", "VT", "05401", date(2026, 10, 2)),
    ]
    # fmt: on
    customers = {}
    for cid, first, last, email, area, line1, city, state, postal, created in rows:
        customers[cid] = Customer(
            cid, first, last, email, phone_for(cid, area), line1, city, state, postal, created
        )
    return customers


def phone_for(customer_id: str, area_code: str) -> str:
    """A fictional number: 555-0100 to 555-0199 is reserved for fiction in North America."""
    suffix = int(customer_id.removeprefix("C-")) % 100
    return f"+1 {area_code}-555-01{suffix:02d}"


def _special_orders(c: dict[str, Customer]) -> list[Order]:
    d = date
    orders: list[Order] = []

    # Sarah Lindqvist: an ordinary delivered order, and the delayed order.
    o = Order("LK-10061", c["C-1007"], d(2026, 8, 17), "standard", [Line("LS-KIT-03")])
    ship(o, [0], "LS9000000101", delivered_on=d(2026, 8, 25))
    o.status = "delivered"
    orders.append(o)

    o = Order(
        "LK-10184",
        c["C-1007"],
        d(2026, 10, 26),
        "express",
        [Line("LS-BAG-02"), Line("LS-TRV-01")],
    )
    ship(
        o,
        [0, 1],
        "LS9000000102",
        status="delayed",
        last_event="Delayed by severe weather at the regional sorting facility",
        last_event_on=d(2026, 11, 3),
        revised_estimate=d(2026, 11, 9),
    )
    o.status = "shipped"
    orders.append(o)

    # Sara Lindquist: a delivered order (two of one item, across Labor Day), and the
    # partly shipped order.
    o = Order("LK-10088", c["C-1043"], d(2026, 9, 2), "standard", [Line("LS-KIT-02", 2)])
    ship(o, [0], "LS9000000201", delivered_on=d(2026, 9, 10))
    o.status = "delivered"
    orders.append(o)

    o = Order(
        "LK-10189",
        c["C-1043"],
        d(2026, 10, 29),
        "standard",
        [Line("LS-BAG-01"), Line("LS-ELE-04")],
    )
    ship(
        o,
        [0],
        "LS9000000202",
        last_event="In transit to destination facility",
        last_event_on=d(2026, 11, 3),
    )
    o.lines[1].status = "backordered"
    o.lines[1].expected_ship_on = d(2026, 11, 12)
    o.status = "partially_shipped"
    orders.append(o)

    # Daniel Okafor (Texas): delivered 31 days ago, return window closed yesterday.
    o = Order("LK-10136", c["C-1018"], d(2026, 9, 28), "standard", [Line("LS-HOM-01")])
    ship(o, [0], "LS9000000301", delivered_on=d(2026, 10, 5))
    o.status = "delivered"
    orders.append(o)

    # Daniel Okafor (Georgia): delivered 29 days ago, one day left to start a return.
    o = Order(
        "LK-10141",
        c["C-1066"],
        d(2026, 9, 30),
        "standard",
        [Line("LS-DSK-01"), Line("LS-DSK-02")],
    )
    ship(o, [0, 1], "LS9000000401", delivered_on=d(2026, 10, 7))
    o.status = "delivered"
    orders.append(o)

    # Marcus Feld: delivered 30 days ago (today is the last day), and a cancelled order.
    o = Order("LK-10143", c["C-1025"], d(2026, 10, 1), "express", [Line("LS-ELE-03")])
    ship(o, [0], "LS9000000501", delivered_on=d(2026, 10, 6))
    o.status = "delivered"
    orders.append(o)

    o = Order("LK-10171", c["C-1025"], d(2026, 10, 19), "standard", [Line("LS-ELE-04")])
    cancel(o, d(2026, 10, 19), "Ordered by mistake", refund_on=d(2026, 10, 20))
    orders.append(o)

    # Imani Brooks: a final-sale tag inside the return window, and an order placed today.
    o = Order(
        "LK-10174",
        c["C-1031"],
        d(2026, 10, 19),
        "standard",
        [Line("LS-TRV-02", personalization="IB"), Line("LS-BAG-03")],
    )
    ship(o, [0, 1], "LS9000000601", delivered_on=d(2026, 10, 26))
    o.status = "delivered"
    orders.append(o)

    o = Order(
        "LK-10200",
        c["C-1031"],
        d(2026, 11, 5),
        "standard",
        [Line("LS-KIT-01"), Line("LS-TRV-03")],
    )
    orders.append(o)  # processing: dispatch is tomorrow

    # Tomasz Wierzbicki: tracking has not moved since 16 October.
    o = Order("LK-10162", c["C-1052"], d(2026, 10, 13), "standard", [Line("LS-ELE-01")])
    ship(
        o,
        [0],
        "LS9000000701",
        last_event="Departed sorting facility",
        last_event_on=d(2026, 10, 16),
    )
    o.status = "shipped"
    orders.append(o)

    # Helen Achterberg: two older orders, one in warranty and one out of it.
    o = Order(
        "LK-09412", c["C-1059"], d(2025, 9, 15), "standard", [Line("LS-ELE-02"), Line("LS-DSK-02")]
    )
    ship(o, [0, 1], "LS9000000801", delivered_on=d(2025, 9, 22))
    o.status = "delivered"
    orders.append(o)

    o = Order("LK-09871", c["C-1059"], d(2026, 2, 2), "standard", [Line("LS-ELE-01")])
    ship(o, [0], "LS9000000802", delivered_on=d(2026, 2, 9))
    o.status = "delivered"
    orders.append(o)

    # Ravi Menon: subtotal exactly at the free-shipping threshold, and a returned order.
    o = Order(
        "LK-10152", c["C-1012"], d(2026, 10, 7), "standard", [Line("LS-HOM-03"), Line("LS-HOM-02")]
    )
    ship(o, [0, 1], "LS9000000901", delivered_on=d(2026, 10, 14))
    o.status = "delivered"
    orders.append(o)

    o = Order("LK-10113", c["C-1012"], d(2026, 9, 14), "express", [Line("LS-ELE-04")])
    ship(o, [0], "LS9000000902", delivered_on=d(2026, 9, 18))
    return_all(
        o,
        "Changed my mind",
        requested_on=d(2026, 9, 28),
        received_on=d(2026, 10, 2),
        refund_on=d(2026, 10, 7),
    )
    orders.append(o)

    # Grace Whitfield: an Express parcel on time, due tomorrow. She also gets random orders.
    o = Order("LK-10195", c["C-1036"], d(2026, 11, 2), "express", [Line("LS-DSK-03")])
    ship(
        o,
        [0],
        "LS9000001001",
        last_event="Arrived at destination facility",
        last_event_on=d(2026, 11, 4),
    )
    o.status = "shipped"
    orders.append(o)

    return orders


# ---------------------------------------------------------------------------
# Random customers and orders: depend only on the seed
# ---------------------------------------------------------------------------

# fmt: off
FIRST_NAMES = (
    "Amara", "Benedikt", "Camila", "Dmitri", "Elena", "Farah", "Gideon", "Hana", "Ines", "Jonah",
    "Keiko", "Luca", "Maren", "Nadia", "Oscar", "Paloma", "Quentin", "Rosa", "Soren", "Talia",
    "Ulrich", "Vera", "Wesley", "Ximena", "Yusuf", "Zora", "Aditya", "Bianca", "Callum", "Delia",
    "Emeka", "Freya", "Hugo", "Ingrid", "Jasper", "Leila", "Mateo", "Nora", "Pavel", "Rania",
    "Simone", "Theo", "Uma", "Viktor", "Wren", "Yara", "Ansel", "Brigid", "Cyrus", "Dalia",
)
LAST_NAMES = (
    "Abernathy", "Balogun", "Castellanos", "Dragomir", "Eskildsen", "Fairweather", "Gallo",
    "Halvorsen", "Ibarra", "Jankowski", "Kowalczyk", "Larkin", "Moreau", "Nakagawa", "Oyelaran",
    "Petrakis", "Quaid", "Rasmussen", "Szabo", "Thorne", "Urquhart", "Valdivia", "Wexley",
    "Yamada", "Zielinski", "Ashdown", "Brannigan", "Cordova", "Delacroix", "Eberhardt", "Ferreira",
    "Grimaldi", "Hargreave", "Ishikawa", "Kaczmarek", "Lindgren", "Mbeki", "Novak", "Ostrander",
    "Pemberton", "Ramires", "Sandoval", "Tanaka", "Vasquez", "Winslow", "Achebe", "Bergstrom",
)
STREET_NAMES = (
    "Thistledown", "Fennick", "Quillon", "Brackenridge", "Hollowmere", "Ashgrove", "Saltmarsh",
    "Birchwick", "Tanager", "Emberly", "Driftwood", "Moorcroft", "Gableview", "Stillwater",
    "Oakhurst", "Marrowby", "Sedgefield", "Copperbeck", "Wickham Vale", "Lowmeadow",
)
STREET_TYPES = ("Lane", "Road", "Street", "Avenue", "Court", "Way", "Drive", "Terrace")
# Invented towns: (town, state, first three digits of the postal code), with a matching
# area code for the fictional phone number.
TOWNS = (
    ("Brindle Cove", "ME", "041"), ("Harlow Bend", "NY", "128"), ("Quarry Gap", "PA", "173"),
    ("Merriton", "NJ", "078"), ("Ashby Crossing", "VA", "229"), ("Palmetto Reach", "SC", "294"),
    ("Coral Haven", "FL", "334"), ("Elk Prairie", "KS", "674"), ("Willowmere", "MI", "494"),
    ("Granite Fork", "UT", "843"), ("Red Mesa Springs", "AZ", "863"), ("Sagebrook", "NV", "894"),
    ("Mistral Bay", "CA", "954"), ("Oriole Heights", "MD", "217"), ("Tamarack Falls", "WI", "545"),
    ("Bluestem", "NE", "688"), ("Lantern Ridge", "TN", "384"), ("Fallow Creek", "MO", "656"),
    ("Northwind Harbor", "AK", "996"), ("Kalani Point", "HI", "967"),
)
AREA_CODES = ("207", "315", "570", "908", "540", "843", "561", "785", "616", "435", "928", "775",
              "707", "301", "715", "308", "423", "573", "907", "808")
EMAIL_DOMAINS = ("example.com", "example.net", "example.org")
CANCEL_REASONS = ("Ordered by mistake", "No longer needed", "Found a different item",
                  "Wanted faster shipping")
RETURN_REASONS = ("Changed my mind", "Did not suit my space", "Ordered the wrong item",
                  "Bought as a gift, not needed")
DELIVERED_EVENTS = ("Delivered: left at front door", "Delivered: handed to resident",
                    "Delivered: left in parcel locker", "Delivered: left with reception")
IN_TRANSIT_EVENTS = ("Departed sorting facility", "Arrived at destination facility",
                     "In transit to destination facility", "Out for delivery")
# Surnames used by the awkward cases. Random customers never use these.
RESERVED_SURNAMES = frozenset({"Lindqvist", "Lindquist", "Okafor", "Feld", "Brooks", "Wierzbicki",
                               "Achterberg", "Menon", "Whitfield", "Dalby"})
# fmt: on


def _random_customers(rng: random.Random, ids: list[str]) -> list[Customer]:
    customers: list[Customer] = []
    used_names: set[tuple[str, str]] = set()
    used_emails: set[str] = set()
    for cid in ids:
        while True:
            first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
            if (first, last) not in used_names and last not in RESERVED_SURNAMES:
                break
        used_names.add((first, last))
        local = f"{first}.{last}".lower()
        email = f"{local}@{rng.choice(EMAIL_DOMAINS)}"
        n = 2
        while email in used_emails:
            email = f"{local}{n}@{rng.choice(EMAIL_DOMAINS)}"
            n += 1
        used_emails.add(email)
        town_index = rng.randrange(len(TOWNS))
        town, state, zip3 = TOWNS[town_index]
        phone = phone_for(cid, AREA_CODES[town_index]) if rng.random() < 0.8 else None
        line1 = f"{rng.randint(1, 2999)} {rng.choice(STREET_NAMES)} {rng.choice(STREET_TYPES)}"
        postal = f"{zip3}{rng.randint(0, 99):02d}"
        customers.append(Customer(cid, first, last, email, phone, line1, town, state, postal))
    return customers


def _random_orders(
    rng: random.Random,
    today: date,
    order_ids: list[str],
    random_customers: list[Customer],
    frequent_customer: Customer | None,
) -> list[Order]:
    """Orders whose state follows from their dates: nothing delayed, lost or part-shipped."""
    start = today - timedelta(days=ORDER_HISTORY_DAYS)
    placed_dates = sorted(
        start + timedelta(days=rng.randint(0, ORDER_HISTORY_DAYS)) for _ in order_ids
    )
    # Who placed each order: the frequent customer five times, every random customer at least
    # once, the rest at random. Shuffled so the forced ones are spread over time.
    owners: list[Customer] = []
    if frequent_customer is not None:
        owners += [frequent_customer] * 5
    owners += random_customers
    while len(owners) < len(order_ids):
        owners.append(rng.choice(random_customers))
    rng.shuffle(owners)

    skus = [p.sku for p in PRODUCTS]
    orders: list[Order] = []
    tracking_numbers: set[str] = set()

    def new_tracking_number() -> str:
        while True:
            tn = f"LS1{rng.randint(0, 999_999_999):09d}"
            if tn not in tracking_numbers:
                tracking_numbers.add(tn)
                return tn

    for order_id, placed_on, customer in zip(order_ids, placed_dates, owners, strict=True):
        if customer.state in ("AK", "HI"):
            method = "standard"
        else:
            method = rng.choices(("standard", "express", "overnight"), weights=(70, 22, 8))[0]
        n_lines = rng.choices((1, 2, 3), weights=(55, 32, 13))[0]
        lines = []
        for sku in rng.sample(skus, n_lines):
            if PRODUCTS_BY_SKU[sku].final_sale:
                initials = "".join(
                    rng.choice("ABCDEFGHJKLMNPRSTW") for _ in range(rng.randint(2, 3))
                )
                lines.append(Line(sku, 1, personalization=initials))
            else:
                lines.append(Line(sku, rng.choices((1, 2), weights=(88, 12))[0]))
        payment = "store_credit" if rng.random() < 0.05 else "card"
        order = Order(order_id, customer, placed_on, method, lines, payment_method=payment)
        spec = SHIPPING_METHODS[method]
        roll = rng.random()

        if roll < 0.05 and placed_on <= today - timedelta(days=5):
            refund_on = add_business_days(
                placed_on, rng.randint(1, CANCELLATION_REFUND_BUSINESS_DAYS)
            )
            cancel(order, placed_on, rng.choice(CANCEL_REASONS), refund_on)
        elif order.dispatch_on > today:
            order.status = "processing"
        else:
            transit = rng.randint(spec.min_business_days, spec.max_business_days)
            delivered_on = add_business_days(order.dispatch_on, transit)
            if delivered_on <= today:
                ship(
                    order,
                    list(range(len(lines))),
                    new_tracking_number(),
                    delivered_on=delivered_on,
                    last_event=rng.choice(DELIVERED_EVENTS),
                )
                order.status = "delivered"
                _maybe_return(rng, order, today)
            else:
                # Latest business day on or before today: tracking is fresh.
                last_on = today
                while not is_business_day(last_on):
                    last_on -= timedelta(days=1)
                last_on = max(last_on, order.dispatch_on)
                event = rng.choice(IN_TRANSIT_EVENTS) if last_on > order.dispatch_on else None
                ship(
                    order,
                    list(range(len(lines))),
                    new_tracking_number(),
                    last_event=event,
                    last_event_on=last_on,
                )
                order.status = "shipped"
        orders.append(order)
    return orders


def _maybe_return(rng: random.Random, order: Order, today: date) -> None:
    """Sometimes return a whole delivered order, entirely in the past and inside the window."""
    if rng.random() >= 0.07:
        return
    if any(PRODUCTS_BY_SKU[ln.sku].final_sale for ln in order.lines):
        return
    delivered_on = order.shipments[0].delivered_on
    assert delivered_on is not None
    requested_on = delivered_on + timedelta(days=rng.randint(1, RETURN_WINDOW_DAYS - 5))
    received_on = add_business_days(requested_on, rng.randint(4, 8))
    refund_on = add_business_days(received_on, rng.randint(1, RETURN_REFUND_BUSINESS_DAYS))
    if refund_on > today:
        return
    return_all(order, rng.choice(RETURN_REASONS), requested_on, received_on, refund_on)


# ---------------------------------------------------------------------------
# Assembly and writing
# ---------------------------------------------------------------------------


@dataclass
class ShopData:
    today: date
    seed: int
    customers: list[Customer]
    orders: list[Order]


def generate_data(
    seed: int = DEFAULT_SEED, today: date = SHOP_TODAY, awkward_cases: bool = True
) -> ShopData:
    if awkward_cases and today != SHOP_TODAY:
        raise ValueError(
            f"the awkward cases are written for {SHOP_TODAY.isoformat()}; "
            "use --no-awkward-cases to build for another date"
        )
    rng = random.Random(seed)
    special_customers = _special_customers() if awkward_cases else {}
    special_orders = _special_orders(special_customers) if awkward_cases else []

    customer_ids = [f"C-{n}" for n in CUSTOMER_NUMBER_RANGE if f"C-{n}" not in special_customers]
    random_customers = _random_customers(rng, customer_ids)

    taken = {o.order_id for o in special_orders}
    order_ids = [f"LK-{n}" for n in ORDER_NUMBER_RANGE if f"LK-{n}" not in taken]
    frequent = special_customers.get("C-1036")
    random_orders = _random_orders(rng, today, order_ids, random_customers, frequent)

    orders = sorted(special_orders + random_orders, key=lambda o: o.order_id)
    first_order: dict[str, date] = {}
    for o in orders:
        cid = o.customer.customer_id
        first_order[cid] = min(first_order.get(cid, o.placed_on), o.placed_on)
    for cust in random_customers:
        anchor = first_order.get(cust.customer_id, today)
        cust.created_on = anchor - timedelta(days=rng.randint(0, 400))

    customers = sorted(
        list(special_customers.values()) + random_customers, key=lambda c: c.customer_id
    )
    return ShopData(today=today, seed=seed, customers=customers, orders=orders)


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def write_database(data: ShopData, path: Path) -> None:
    """Write ``data`` to a new SQLite file at ``path``, replacing any file already there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        meta = {
            "shop_name": SHOP_NAME,
            "today": data.today.isoformat(),
            "seed": str(data.seed),
            "generator_version": GENERATOR_VERSION,
            "currency": CURRENCY,
            "timezone": SHOP_TIMEZONE,
            "return_window_days": str(RETURN_WINDOW_DAYS),
        }
        conn.executemany("INSERT INTO meta VALUES (?, ?)", sorted(meta.items()))
        conn.executemany(
            "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?)",
            [
                (p.sku, p.name, p.category, p.price_cents, p.warranty_months, int(p.final_sale))
                for p in PRODUCTS
            ],
        )
        conn.executemany(
            "INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    c.customer_id,
                    c.first_name,
                    c.last_name,
                    c.email,
                    c.phone,
                    c.address_line1,
                    c.city,
                    c.state,
                    c.postal_code,
                    _iso(c.created_on),
                )
                for c in data.customers
            ],
        )
        for o in data.orders:
            c = o.customer
            conn.execute(
                "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    o.order_id,
                    c.customer_id,
                    o.placed_on.isoformat(),
                    o.status,
                    o.shipping_method,
                    o.subtotal_cents,
                    o.shipping_cents,
                    o.total_cents,
                    o.payment_method,
                    f"{c.first_name} {c.last_name}",
                    c.address_line1,
                    c.city,
                    c.state,
                    c.postal_code,
                    _iso(o.cancelled_on),
                    o.cancel_reason,
                ),
            )
            for s in o.shipments:
                conn.execute(
                    "INSERT INTO shipments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        s.shipment_id,
                        o.order_id,
                        s.carrier,
                        s.tracking_number,
                        tracking_url(s.tracking_number),
                        s.shipped_on.isoformat(),
                        s.estimated_delivery.isoformat(),
                        _iso(s.revised_estimate),
                        _iso(s.delivered_on),
                        s.status,
                        s.last_event,
                        s.last_event_on.isoformat(),
                    ),
                )
            for n, ln in enumerate(o.lines, start=1):
                conn.execute(
                    "INSERT INTO order_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        o.order_id,
                        n,
                        ln.sku,
                        ln.quantity,
                        PRODUCTS_BY_SKU[ln.sku].price_cents,
                        ln.personalization,
                        ln.status,
                        ln.shipment_id,
                        _iso(ln.expected_ship_on),
                    ),
                )
            for r in o.refunds:
                conn.execute(
                    "INSERT INTO refunds VALUES (?, ?, ?, ?, ?)",
                    (r.refund_id, o.order_id, r.amount_cents, r.reason, r.issued_on.isoformat()),
                )
            for rt in o.returns:
                conn.execute(
                    "INSERT INTO returns VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rt.return_id,
                        o.order_id,
                        rt.line_no,
                        rt.reason,
                        rt.requested_on.isoformat(),
                        _iso(rt.received_on),
                        rt.label_fee_cents,
                        rt.refund_id,
                    ),
                )
        conn.commit()
        problems = conn.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise RuntimeError(f"foreign key problems: {problems[:5]}")
    finally:
        conn.close()


def content_digest(path: Path) -> str:
    """SHA-256 of the database's schema and rows, independent of SQLite's file layout."""
    conn = sqlite3.connect(path)
    try:
        h = hashlib.sha256()
        for (sql,) in conn.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type, name"
        ):
            h.update(sql.encode())
        for table in TABLES:
            columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            order_by = ", ".join(columns)
            for row in conn.execute(f"SELECT * FROM {table} ORDER BY {order_by}"):
                h.update(json.dumps([table, *row]).encode())
        return h.hexdigest()
    finally:
        conn.close()


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(
    path: Path = DEFAULT_DB_PATH,
    seed: int = DEFAULT_SEED,
    today: date = SHOP_TODAY,
    awkward_cases: bool = True,
) -> Path:
    """Generate the data and write it to ``path``. Returns the path."""
    write_database(generate_data(seed, today, awkward_cases), path)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"Build the {SHOP_NAME} demo database.")
    parser.add_argument("--out", type=Path, default=DEFAULT_DB_PATH, help="SQLite file to write")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="random seed")
    parser.add_argument(
        "--today",
        type=date.fromisoformat,
        default=SHOP_TODAY,
        help="the shop's 'today', YYYY-MM-DD (default %(default)s)",
    )
    parser.add_argument(
        "--no-awkward-cases",
        action="store_true",
        help="leave out the hand-made cases (required with a non-default --today)",
    )
    args = parser.parse_args(argv)
    try:
        path = build(args.out, args.seed, args.today, not args.no_awkward_cases)
    except ValueError as exc:
        parser.error(str(exc))
    conn = sqlite3.connect(path)
    try:
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
    finally:
        conn.close()
    print(f"Wrote {path}")
    print(f"today={args.today.isoformat()} seed={args.seed} generator_version={GENERATOR_VERSION}")
    print("rows: " + ", ".join(f"{t}={n}" for t, n in counts.items()))
    print(f"content sha256: {content_digest(path)}")
    print(f"file sha256:    {file_digest(path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
