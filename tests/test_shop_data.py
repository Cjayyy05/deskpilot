"""The generated shop database: reproducible, the right size, consistent, and every awkward
case present. Builds into a temporary folder, so it never touches data/shop.sqlite."""

import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from agent.domains.shop import catalog
from agent.domains.shop.build_db import (
    AWKWARD_CASES,
    DEFAULT_SEED,
    build,
    content_digest,
    file_digest,
    main,
)
from agent.domains.shop.clock import SHOP_TODAY, add_business_days, business_days_between
from agent.domains.shop.content import SHOP_DIR

TODAY = SHOP_TODAY


@pytest.fixture(scope="module")
def db_path(tmp_path_factory) -> Path:
    return build(tmp_path_factory.mktemp("shop") / "shop.sqlite")


@pytest.fixture(scope="module")
def db(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


def one(db, sql, *params):
    row = db.execute(sql, params).fetchone()
    assert row is not None, (sql, params)
    return row


def rows(db, sql, *params):
    return db.execute(sql, params).fetchall()


def d(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def order(db, order_id):
    return one(db, "SELECT * FROM orders WHERE order_id = ?", order_id)


def items(db, order_id):
    return rows(db, "SELECT * FROM order_items WHERE order_id = ? ORDER BY line_no", order_id)


def shipments(db, order_id):
    return rows(db, "SELECT * FROM shipments WHERE order_id = ? ORDER BY shipment_id", order_id)


def return_deadline(delivered_on: date) -> date:
    return delivered_on + timedelta(days=catalog.RETURN_WINDOW_DAYS)


# --- Reproducibility ------------------------------------------------------------------------


def test_same_seed_builds_identical_databases(tmp_path):
    first = build(tmp_path / "a.sqlite")
    second = build(tmp_path / "b.sqlite")
    assert content_digest(first) == content_digest(second)
    assert file_digest(first) == file_digest(second)


def test_rebuild_replaces_an_existing_file(tmp_path):
    path = tmp_path / "shop.sqlite"
    path.write_bytes(b"not a database")
    build(path)
    assert content_digest(path) == content_digest(build(tmp_path / "fresh.sqlite"))


def test_other_seed_changes_random_data_but_not_awkward_cases(tmp_path):
    default = build(tmp_path / "default.sqlite")
    other = build(tmp_path / "other.sqlite", seed=DEFAULT_SEED + 1)
    assert content_digest(default) != content_digest(other)

    def snapshot(path):
        conn = sqlite3.connect(path)
        try:
            out = []
            for kind, ident, _ in AWKWARD_CASES.values():
                if kind == "order":
                    for table in ("orders", "order_items", "shipments", "refunds", "returns"):
                        out.append(
                            conn.execute(
                                f"SELECT * FROM {table} WHERE order_id = ? ORDER BY 1, 2", (ident,)
                            ).fetchall()
                        )
                else:
                    out.append(
                        conn.execute(
                            "SELECT * FROM customers WHERE customer_id = ?", (ident,)
                        ).fetchall()
                    )
            return out
        finally:
            conn.close()

    assert snapshot(default) == snapshot(other)


def test_build_command_prints_digests(tmp_path, capsys):
    assert main(["--out", str(tmp_path / "cli.sqlite")]) == 0
    out = capsys.readouterr().out
    assert re.search(r"content sha256: [0-9a-f]{64}", out)
    assert "today=2026-11-05" in out


def test_other_today_requires_no_awkward_cases(tmp_path):
    with pytest.raises(SystemExit):
        main(["--out", str(tmp_path / "x.sqlite"), "--today", "2027-01-15"])
    path = tmp_path / "y.sqlite"
    assert main(["--out", str(path), "--today", "2027-01-15", "--no-awkward-cases"]) == 0
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT value FROM meta WHERE key='today'").fetchone()[0] == (
            "2027-01-15"
        )
        latest = conn.execute("SELECT MAX(placed_on) FROM orders").fetchone()[0]
        assert latest <= "2027-01-15"
    finally:
        conn.close()


# --- Size and meta ---------------------------------------------------------------------------


def test_meta_records_today_and_seed(db):
    meta = dict(rows(db, "SELECT key, value FROM meta"))
    assert meta["today"] == TODAY.isoformat()
    assert meta["seed"] == str(DEFAULT_SEED)
    assert meta["shop_name"] == "Larkspoke Goods"
    assert meta["return_window_days"] == str(catalog.RETURN_WINDOW_DAYS)


def test_counts_are_in_range(db):
    count = {
        t: one(db, f"SELECT COUNT(*) FROM {t}")[0]
        for t in ("products", "customers", "orders", "order_items", "shipments")
    }
    assert count["products"] == 20
    assert 60 <= count["customers"] <= 100
    assert 180 <= count["orders"] <= 220
    assert count["order_items"] >= count["orders"]
    assert count["shipments"] >= 150


def test_every_order_has_items(db):
    empty = rows(
        db,
        "SELECT order_id FROM orders WHERE order_id NOT IN (SELECT order_id FROM order_items)",
    )
    assert empty == []


def test_every_status_appears(db):
    statuses = {r[0] for r in rows(db, "SELECT DISTINCT status FROM orders")}
    assert statuses == {
        "processing", "partially_shipped", "shipped", "delivered", "cancelled", "returned",
    }  # fmt: skip
    methods = {r[0] for r in rows(db, "SELECT DISTINCT shipping_method FROM orders")}
    assert methods == set(catalog.SHIPPING_METHODS)


# --- Synthetic data --------------------------------------------------------------------------


def test_customer_data_is_synthetic(db):
    for c in rows(db, "SELECT * FROM customers"):
        assert re.fullmatch(r"[a-z0-9.]+@example\.(com|net|org)", c["email"]), c["email"]
        if c["phone"] is not None:
            assert re.fullmatch(r"\+1 \d{3}-555-01\d\d", c["phone"]), c["phone"]


def test_tracking_links_use_a_reserved_domain(db):
    for s in rows(db, "SELECT tracking_number, tracking_url FROM shipments"):
        assert s["tracking_number"].startswith("LS")
        assert s["tracking_url"] == f"https://track.example.com/{s['tracking_number']}"


# --- Consistency with the policy -------------------------------------------------------------


def test_order_money_adds_up(db):
    for o in rows(db, "SELECT * FROM orders"):
        lines = items(db, o["order_id"])
        subtotal = sum(i["unit_price_cents"] * i["quantity"] for i in lines)
        assert o["subtotal_cents"] == subtotal
        assert o["shipping_cents"] == catalog.shipping_cost_cents(o["shipping_method"], subtotal)
        assert o["total_cents"] == subtotal + o["shipping_cents"]
        for i in lines:
            assert i["unit_price_cents"] == catalog.PRODUCTS_BY_SKU[i["sku"]].price_cents


def test_no_date_is_after_today(db):
    checks = [
        ("orders", "placed_on"), ("orders", "cancelled_on"), ("shipments", "shipped_on"),
        ("shipments", "delivered_on"), ("shipments", "last_event_on"),
        ("refunds", "issued_on"), ("returns", "requested_on"), ("returns", "received_on"),
        ("customers", "created_on"),
    ]  # fmt: skip
    for table, column in checks:
        latest = one(db, f"SELECT MAX({column}) FROM {table}")[0]
        assert latest is None or latest <= TODAY.isoformat(), (table, column, latest)


def test_shipments_follow_dispatch_and_delivery_rules(db):
    for s in rows(db, "SELECT s.*, o.placed_on, o.shipping_method FROM shipments s "
                      "JOIN orders o USING (order_id)"):  # fmt: skip
        method = catalog.SHIPPING_METHODS[s["shipping_method"]]
        assert s["carrier"] == method.carrier
        assert d(s["shipped_on"]) == add_business_days(d(s["placed_on"]), 1)
        assert d(s["estimated_delivery"]) == add_business_days(
            d(s["shipped_on"]), method.max_business_days
        )
        if s["delivered_on"]:
            assert s["status"] == "delivered"
            transit = business_days_between(d(s["shipped_on"]), d(s["delivered_on"]))
            assert method.min_business_days <= transit <= method.max_business_days
            assert d(s["delivered_on"]).weekday() < 5


def test_order_status_matches_items_and_shipments(db):
    for o in rows(db, "SELECT * FROM orders"):
        item_statuses = {i["status"] for i in items(db, o["order_id"])}
        ships = shipments(db, o["order_id"])
        status = o["status"]
        if status == "processing":
            assert item_statuses == {"awaiting_dispatch"} and not ships
            assert add_business_days(d(o["placed_on"]), 1) > TODAY
        elif status == "cancelled":
            assert item_statuses == {"cancelled"} and not ships
            assert o["cancelled_on"] and o["cancel_reason"]
        elif status == "delivered":
            assert item_statuses == {"delivered"}
            assert all(s["status"] == "delivered" for s in ships)
        elif status == "shipped":
            assert item_statuses == {"shipped"}
            assert all(s["delivered_on"] is None for s in ships)
        elif status == "partially_shipped":
            assert "backordered" in item_statuses and "shipped" in item_statuses
        elif status == "returned":
            assert item_statuses == {"returned"}


def test_refunds_follow_the_policy(db):
    for r in rows(db, "SELECT r.*, o.total_cents, o.subtotal_cents, o.cancelled_on "
                      "FROM refunds r JOIN orders o USING (order_id)"):  # fmt: skip
        if r["reason"] == "cancellation":
            assert r["amount_cents"] == r["total_cents"]
            assert business_days_between(d(r["cancelled_on"]), d(r["issued_on"])) <= (
                catalog.CANCELLATION_REFUND_BUSINESS_DAYS
            )
        else:
            assert r["amount_cents"] == r["subtotal_cents"] - catalog.RETURN_LABEL_FEE_CENTS


def test_returns_were_started_inside_the_window(db):
    for rt in rows(db, "SELECT rt.*, s.delivered_on, rf.issued_on FROM returns rt "
                       "JOIN order_items i USING (order_id, line_no) "
                       "JOIN shipments s ON s.shipment_id = i.shipment_id "
                       "JOIN refunds rf ON rf.refund_id = rt.refund_id"):  # fmt: skip
        assert d(rt["requested_on"]) <= return_deadline(d(rt["delivered_on"]))
        assert business_days_between(d(rt["received_on"]), d(rt["issued_on"])) <= (
            catalog.RETURN_REFUND_BUSINESS_DAYS
        )


def test_final_sale_items_are_never_returned(db):
    returned = rows(db, "SELECT rt.return_id FROM returns rt JOIN order_items i "
                        "USING (order_id, line_no) JOIN products p USING (sku) "
                        "WHERE p.final_sale = 1")  # fmt: skip
    assert returned == []


def test_express_never_goes_to_alaska_or_hawaii(db):
    bad = rows(db, "SELECT order_id FROM orders WHERE ship_to_state IN ('AK', 'HI') "
                   "AND shipping_method != 'standard'")  # fmt: skip
    assert bad == []


def test_only_the_awkward_cases_are_delayed_or_lost(db):
    """Random orders must not create extra delayed or lost parcels that tests do not expect."""
    in_transit = rows(db, "SELECT * FROM shipments WHERE delivered_on IS NULL")
    late = {s["order_id"] for s in in_transit if d(s["estimated_delivery"]) < TODAY}
    stale = {
        s["order_id"]
        for s in in_transit
        if business_days_between(d(s["last_event_on"]), TODAY) >= catalog.LOST_AFTER_BUSINESS_DAYS
    }
    delayed = {s["order_id"] for s in in_transit if s["status"] == "delayed"}
    assert late == {"LK-10184", "LK-10162"}
    assert stale == {"LK-10162"}
    assert delayed == {"LK-10184"}
    partial = {r[0] for r in rows(db, "SELECT order_id FROM orders WHERE status = ?",
                                  "partially_shipped")}  # fmt: skip
    assert partial == {"LK-10189"}


# --- The awkward cases ------------------------------------------------------------------------


def test_every_awkward_case_exists(db):
    for name, (kind, ident, _) in AWKWARD_CASES.items():
        if kind == "order":
            assert order(db, ident), name
        else:
            assert one(db, "SELECT * FROM customers WHERE customer_id = ?", ident), name


def test_every_awkward_case_is_documented():
    text = (SHOP_DIR / "awkward_cases.md").read_text(encoding="utf-8")
    for _, ident, _ in AWKWARD_CASES.values():
        assert ident in text


def test_delayed_order(db):
    o = order(db, "LK-10184")
    assert o["customer_id"] == "C-1007"
    assert o["status"] == "shipped" and o["shipping_method"] == "express"
    assert o["total_cents"] == 17795
    (s,) = shipments(db, "LK-10184")
    assert s["status"] == "delayed"
    assert s["estimated_delivery"] == "2026-10-30"
    assert d(s["estimated_delivery"]) < TODAY
    assert s["delivered_on"] is None
    assert s["revised_estimate"] == "2026-11-09"
    assert "weather" in s["last_event"]


def test_partly_shipped_order(db):
    o = order(db, "LK-10189")
    assert o["status"] == "partially_shipped"
    assert o["customer_id"] == "C-1043"
    first, second = items(db, "LK-10189")
    assert (first["sku"], first["status"]) == ("LS-BAG-01", "shipped")
    assert first["shipment_id"] == "SH-10189-1"
    assert (second["sku"], second["status"]) == ("LS-ELE-04", "backordered")
    assert second["shipment_id"] is None
    assert second["expected_ship_on"] == "2026-11-12"
    (s,) = shipments(db, "LK-10189")
    assert s["status"] == "in_transit" and s["estimated_delivery"] == "2026-11-09"


@pytest.mark.parametrize(
    ("order_id", "customer_id", "delivered", "days_left"),
    [
        ("LK-10136", "C-1018", "2026-10-05", -1),  # past the window: closed yesterday
        ("LK-10143", "C-1025", "2026-10-06", 0),  # today is the last day
        ("LK-10141", "C-1066", "2026-10-07", 1),  # just inside: one day left
    ],
)
def test_return_window_edges(db, order_id, customer_id, delivered, days_left):
    o = order(db, order_id)
    assert o["customer_id"] == customer_id
    assert o["status"] == "delivered"
    (s,) = shipments(db, order_id)
    assert s["delivered_on"] == delivered
    assert (return_deadline(d(delivered)) - TODAY).days == days_left
    assert rows(db, "SELECT * FROM returns WHERE order_id = ?", order_id) == []


def test_cancelled_order(db):
    o = order(db, "LK-10171")
    assert o["status"] == "cancelled"
    assert o["cancelled_on"] == "2026-10-19"
    assert shipments(db, "LK-10171") == []
    (r,) = rows(db, "SELECT * FROM refunds WHERE order_id = 'LK-10171'")
    assert (r["amount_cents"], r["reason"], r["issued_on"]) == (14900, "cancellation", "2026-10-20")


def test_similar_names_are_different_customers(db):
    sarah = one(db, "SELECT * FROM customers WHERE customer_id = 'C-1007'")
    sara = one(db, "SELECT * FROM customers WHERE customer_id = 'C-1043'")
    assert (sarah["first_name"], sarah["last_name"]) == ("Sarah", "Lindqvist")
    assert (sara["first_name"], sara["last_name"]) == ("Sara", "Lindquist")
    assert sarah["email"] != sara["email"]
    for cid in ("C-1007", "C-1043"):
        assert one(db, "SELECT COUNT(*) FROM orders WHERE customer_id = ?", cid)[0] == 2


def test_two_customers_share_a_name(db):
    found = rows(db, "SELECT * FROM customers WHERE first_name = 'Daniel' AND last_name = 'Okafor' "
                     "ORDER BY customer_id")  # fmt: skip
    assert [c["customer_id"] for c in found] == ["C-1018", "C-1066"]
    assert [c["state"] for c in found] == ["TX", "GA"]
    duplicates = rows(db, "SELECT first_name, last_name FROM customers "
                          "GROUP BY 1, 2 HAVING COUNT(*) > 1")  # fmt: skip
    assert [tuple(r) for r in duplicates] == [("Daniel", "Okafor")]


def test_processing_order_below_free_shipping(db):
    o = order(db, "LK-10200")
    assert o["status"] == "processing"
    assert o["placed_on"] == TODAY.isoformat()
    assert (o["subtotal_cents"], o["shipping_cents"], o["total_cents"]) == (5800, 595, 6395)
    assert shipments(db, "LK-10200") == []


def test_final_sale_item_inside_window(db):
    tag, tote = items(db, "LK-10174")
    assert tag["sku"] == "LS-TRV-02" and tag["personalization"] == "IB"
    assert catalog.PRODUCTS_BY_SKU[tag["sku"]].final_sale
    assert not catalog.PRODUCTS_BY_SKU[tote["sku"]].final_sale
    (s,) = shipments(db, "LK-10174")
    assert return_deadline(d(s["delivered_on"])) == date(2026, 11, 25)


def test_lost_in_transit(db):
    o = order(db, "LK-10162")
    assert o["status"] == "shipped"
    (s,) = shipments(db, "LK-10162")
    assert s["status"] == "in_transit" and s["delivered_on"] is None
    assert s["last_event_on"] == "2026-10-16"
    assert business_days_between(d(s["last_event_on"]), TODAY) == 14


def test_warranty_cases(db):
    lamp = shipments(db, "LK-09871")[0]
    assert lamp["delivered_on"] == "2026-02-09"
    assert items(db, "LK-09871")[0]["sku"] == "LS-ELE-01"  # 24-month warranty
    assert d(lamp["delivered_on"]) + timedelta(days=catalog.RETURN_WINDOW_DAYS) < TODAY
    pad = shipments(db, "LK-09412")[0]
    assert pad["delivered_on"] == "2025-09-22"
    assert items(db, "LK-09412")[0]["sku"] == "LS-ELE-02"  # 12-month warranty
    assert date(2026, 9, 22) < TODAY  # one year after delivery has passed


def test_free_shipping_threshold_exact(db):
    o = order(db, "LK-10152")
    assert o["shipping_method"] == "standard"
    assert (o["subtotal_cents"], o["shipping_cents"]) == (6000, 0)


def test_returned_and_refunded(db):
    o = order(db, "LK-10113")
    assert o["status"] == "returned" and o["total_cents"] == 16395
    (rt,) = rows(db, "SELECT * FROM returns WHERE order_id = 'LK-10113'")
    assert rt["label_fee_cents"] == 650 and rt["received_on"] == "2026-10-02"
    (rf,) = rows(db, "SELECT * FROM refunds WHERE order_id = 'LK-10113'")
    assert (rf["amount_cents"], rf["issued_on"]) == (14250, "2026-10-07")


def test_in_transit_on_time(db):
    (s,) = shipments(db, "LK-10195")
    assert s["status"] == "in_transit"
    assert s["estimated_delivery"] == "2026-11-06"


def test_many_orders_and_no_orders(db):
    assert one(db, "SELECT COUNT(*) FROM orders WHERE customer_id = 'C-1036'")[0] == 6
    assert one(db, "SELECT COUNT(*) FROM orders WHERE customer_id = 'C-1080'")[0] == 0
