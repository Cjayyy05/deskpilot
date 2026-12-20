"""The shop's read-only tools, against a freshly built database with the hand-made records
from awkward_cases.md. Builds into a temporary folder, so it never touches data/shop.sqlite."""

import json
import sqlite3
from datetime import date

import pytest

from agent.core.types import ToolCall, ToolExecutor
from agent.domains.shop.build_db import build
from agent.domains.shop.clock import SHOP_TODAY
from agent.domains.shop.tools import (
    NO_ORDERS_MESSAGE,
    NOT_FOUND_MESSAGE,
    ShopToolExecutor,
    add_months,
    build_tool_specs,
    money,
    normalize_order_id,
)

SARAH = "sarah.lindqvist@example.com"  # C-1007
SARA = "sara.lindquist@example.net"  # C-1043
DANIEL_TX = "daniel.okafor@example.com"  # C-1018
DANIEL_GA = "d.okafor@example.org"  # C-1066


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    return build(tmp_path_factory.mktemp("shop-tools") / "shop.sqlite")


@pytest.fixture(scope="module")
def tools(db_path):
    return ShopToolExecutor(db_path, today=SHOP_TODAY)


def run(tools, name, **arguments):
    return json.loads(tools.execute(ToolCall(id="c", name=name, arguments=arguments)))


def item(order, sku):
    return next(i for i in order["items"] if i["sku"] == sku)


# --- Contract and specs ---


def test_executor_satisfies_tool_executor(tools):
    assert isinstance(tools, ToolExecutor)
    assert tools.db_today == SHOP_TODAY


def test_default_specs_hold_two_lookups_and_two_terminal_tools():
    names = [s.name for s in build_tool_specs()]
    assert names == ["get_order", "find_customer_orders", "send_reply", "hand_off_to_human"]
    assert "search_knowledge_base" in [s.name for s in build_tool_specs(include_search=True)]


def test_terminal_tool_specs_list_every_enum_value():
    from agent.core.types import Category, HandoffReason, ReplyKind

    specs = {s.name: s.parameters["properties"] for s in build_tool_specs()}
    assert specs["send_reply"]["category"]["enum"] == [c.value for c in Category]
    assert specs["send_reply"]["reply_kind"]["enum"] == [k.value for k in ReplyKind]
    assert specs["hand_off_to_human"]["reason"]["enum"] == [r.value for r in HandoffReason]


# --- Identity ---


def test_get_order_needs_the_email_on_that_order(tools):
    assert run(tools, "get_order", order_id="LK-10184", email=SARAH)["found"] is True


def test_similar_names_cannot_see_each_others_orders(tools):
    # Sara Lindquist asking about Sarah Lindqvist's order, and the other way round.
    assert run(tools, "get_order", order_id="LK-10184", email=SARA) == {
        "found": False,
        "message": NOT_FOUND_MESSAGE,
    }
    assert run(tools, "get_order", order_id="LK-10189", email=SARAH)["found"] is False
    assert run(tools, "get_order", order_id="LK-10189", email=SARA)["found"] is True


def test_identical_names_are_told_apart_only_by_email(tools):
    assert run(tools, "get_order", order_id="LK-10136", email=DANIEL_TX)["found"] is True
    assert run(tools, "get_order", order_id="LK-10136", email=DANIEL_GA)["found"] is False
    assert run(tools, "get_order", order_id="LK-10141", email=DANIEL_GA)["found"] is True
    assert run(tools, "get_order", order_id="LK-10141", email=DANIEL_TX)["found"] is False


def test_a_name_is_not_an_email(tools):
    assert run(tools, "get_order", order_id="LK-10136", email="Daniel Okafor")["found"] is False
    assert run(tools, "find_customer_orders", email="Daniel Okafor")["orders"] == []


def test_missing_order_and_wrong_email_give_the_same_answer(tools):
    missing = run(tools, "get_order", order_id="LK-99999", email=SARAH)
    wrong_email = run(tools, "get_order", order_id="LK-10184", email=SARA)
    assert missing == wrong_email


def test_email_match_ignores_case_and_spaces(tools):
    assert run(tools, "get_order", order_id="LK-10184", email="  Sarah.Lindqvist@Example.com ")[
        "found"
    ]


def test_find_customer_orders_matches_the_whole_email_only(tools):
    assert [o["order_id"] for o in run(tools, "find_customer_orders", email=SARAH)["orders"]] == [
        "LK-10184",
        "LK-10061",
    ]
    for partial in ("lindqvist@example.com", "sarah.lindqvist", "example.com", "%", "_"):
        assert run(tools, "find_customer_orders", email=partial)["orders"] == []


def test_find_customer_orders_for_identical_names(tools):
    tx = run(tools, "find_customer_orders", email=DANIEL_TX)["orders"]
    ga = run(tools, "find_customer_orders", email=DANIEL_GA)["orders"]
    assert "LK-10136" in [o["order_id"] for o in tx]
    assert "LK-10141" in [o["order_id"] for o in ga]
    assert not {o["order_id"] for o in tx} & {o["order_id"] for o in ga}


def test_many_orders_newest_first(tools):
    result = run(tools, "find_customer_orders", email="grace.whitfield@example.com")
    orders = result["orders"]
    assert len(orders) == 6 and orders[0]["order_id"] == "LK-10195"
    assert [o["placed_on"] for o in orders] == sorted(
        (o["placed_on"] for o in orders), reverse=True
    )
    assert result["customer_first_name"] == "Grace"


def test_customer_without_orders_looks_like_an_unknown_email(tools):
    owen = run(tools, "find_customer_orders", email="owen.dalby@example.org")
    nobody = run(tools, "find_customer_orders", email="nobody@example.org")
    assert owen["orders"] == nobody["orders"] == []
    assert owen["message"] == nobody["message"] == NO_ORDERS_MESSAGE
    assert "customer_first_name" not in owen


def test_order_view_carries_no_contact_details(tools):
    raw = tools.execute(
        ToolCall(id="c", name="get_order", arguments={"order_id": "LK-10184", "email": SARAH})
    )
    assert "555-01" not in raw  # no phone
    assert "address_line1" not in raw and "ship_to_line1" not in raw


# --- Facts of the awkward cases ---


def test_delayed_order(tools):
    order = run(tools, "get_order", order_id="LK-10184", email=SARAH)
    assert (order["subtotal"], order["shipping"], order["total"]) == (
        "$163.00",
        "$14.95",
        "$177.95",
    )
    assert order["shipping_method"] == "Express"
    shipment = order["shipments"][0]
    assert shipment["status"] == "delayed"
    assert shipment["tracking_number"] == "LS9000000102"
    assert shipment["revised_estimate"] == "2026-11-09"
    assert shipment["last_event_on"] == "2026-11-03"
    assert shipment["treat_as_lost"] is False
    assert shipment["past_estimated_delivery"] is False  # judged against the revised estimate


def test_partly_shipped_order(tools):
    order = run(tools, "get_order", order_id="LK-10189", email=SARA)
    assert order["status"] == "partially_shipped"
    headphones = item(order, "LS-ELE-04")
    assert headphones["status"] == "backordered"
    assert headphones["expected_ship_on"] == "2026-11-12"
    assert order["shipments"][0]["estimated_delivery"] == "2026-11-09"


def test_past_the_return_window(tools):
    blanket = item(run(tools, "get_order", order_id="LK-10136", email=DANIEL_TX), "LS-HOM-01")
    assert blanket["delivered_on"] == "2026-10-05"
    assert blanket["return_window_last_day"] == "2026-11-04"
    assert blanket["return_window_open"] is False


def test_return_window_last_day_is_today(tools):
    order = run(tools, "get_order", order_id="LK-10143", email="marcus.feld@example.com")
    keyboard = item(order, "LS-ELE-03")
    assert keyboard["return_window_last_day"] == "2026-11-05"
    assert keyboard["return_window_open"] is True
    assert keyboard["return_window_days_left_including_today"] == 1


def test_just_inside_the_return_window(tools):
    order = run(tools, "get_order", order_id="LK-10141", email=DANIEL_GA)
    assert order["total"] == "$67.00" and order["shipping"] == "$0.00"
    for entry in order["items"]:
        assert entry["return_window_last_day"] == "2026-11-06"
        assert entry["return_window_open"] is True


def test_cancelled_order_with_refund(tools):
    order = run(tools, "get_order", order_id="LK-10171", email="marcus.feld@example.com")
    assert order["status"] == "cancelled"
    assert order["cancelled_on"] == "2026-10-19"
    assert order["cancel_reason"] == "Ordered by mistake"
    assert order["refunds"] == [
        {
            "refund_id": "RF-10171-1",
            "amount": "$149.00",
            "reason": "cancellation",
            "issued_on": "2026-10-20",
        }
    ]
    assert order["shipments"] == []


def test_processing_order_below_free_shipping(tools):
    order = run(tools, "get_order", order_id="LK-10200", email="imani.brooks@example.net")
    assert order["status"] == "processing"
    assert order["can_still_be_changed_or_cancelled"] is True
    assert order["dispatch_expected_on"] == "2026-11-06"
    assert order["estimated_delivery"] == "2026-11-16"
    assert (order["subtotal"], order["shipping"], order["total"]) == ("$58.00", "$5.95", "$63.95")


def test_final_sale_item_inside_the_window(tools):
    order = run(tools, "get_order", order_id="LK-10174", email="imani.brooks@example.net")
    tag, tote = item(order, "LS-TRV-02"), item(order, "LS-BAG-03")
    assert tag["final_sale"] is True and tag["personalization"] == "IB"
    assert tote["final_sale"] is False
    assert tag["return_window_last_day"] == tote["return_window_last_day"] == "2026-11-25"
    assert order["total"] == "$46.95"


def test_lost_in_transit(tools):
    order = run(tools, "get_order", order_id="LK-10162", email="tomasz.w@example.org")
    shipment = order["shipments"][0]
    assert shipment["status"] == "in_transit"  # the carrier still says in transit
    assert shipment["business_days_since_last_tracking_update"] == 14
    assert shipment["treat_as_lost"] is True
    assert shipment["past_estimated_delivery"] is True


def test_warranty_active_and_expired(tools):
    email = "helen.achterberg@example.com"
    lamp = item(run(tools, "get_order", order_id="LK-09871", email=email), "LS-ELE-01")
    assert lamp["return_window_open"] is False
    assert lamp["warranty_ends_on"] == "2028-02-09" and lamp["warranty_active"] is True

    older = run(tools, "get_order", order_id="LK-09412", email=email)
    pad = item(older, "LS-ELE-02")
    assert pad["warranty_ends_on"] == "2026-09-22" and pad["warranty_active"] is False
    assert "warranty_ends_on" not in item(older, "LS-DSK-02")  # the notebook has none
    assert older["total"] == "$62.95"


def test_exactly_at_free_shipping(tools):
    order = run(tools, "get_order", order_id="LK-10152", email="ravi.menon@example.net")
    assert (order["subtotal"], order["shipping"]) == ("$60.00", "$0.00")


def test_returned_and_refunded(tools):
    order = run(tools, "get_order", order_id="LK-10113", email="ravi.menon@example.net")
    assert order["status"] == "returned"
    assert order["refunds"][0]["amount"] == "$142.50"
    assert order["returns"][0]["return_id"] == "RT-10113-1"
    assert order["returns"][0]["label_fee"] == "$6.50"
    assert item(order, "LS-ELE-04")["return_window_open"] is False  # already returned


def test_in_transit_on_time(tools):
    order = run(tools, "get_order", order_id="LK-10195", email="grace.whitfield@example.com")
    shipment = order["shipments"][0]
    assert shipment["estimated_delivery"] == "2026-11-06"
    assert shipment["past_estimated_delivery"] is False and shipment["treat_as_lost"] is False


# --- Today comes from the shop, not the computer ---


def test_dates_are_judged_against_the_shop_today_not_the_system_clock(db_path):
    # The real date when this was written is December 2026, when every window above is
    # closed. The default executor still says LK-10143 can be returned today.
    from_db = ShopToolExecutor(db_path)
    assert from_db.today == SHOP_TODAY == date(2026, 11, 5)
    keyboard = item(
        run(from_db, "get_order", order_id="LK-10143", email="marcus.feld@example.com"), "LS-ELE-03"
    )
    assert keyboard["return_window_open"] is True

    later = ShopToolExecutor(db_path, today=date(2026, 11, 6))
    keyboard = item(
        run(later, "get_order", order_id="LK-10143", email="marcus.feld@example.com"), "LS-ELE-03"
    )
    assert keyboard["return_window_open"] is False


# --- No writes ---


def test_database_is_opened_read_only(tools, db_path):
    before = db_path.read_bytes()
    with tools._connect() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("UPDATE orders SET status = 'cancelled' WHERE order_id = 'LK-10184'")
    with tools._connect() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("CREATE TABLE sneaky (x)")
    run(tools, "find_customer_orders", email=SARAH)
    assert db_path.read_bytes() == before


def test_sql_in_arguments_is_just_text(tools):
    result = run(tools, "find_customer_orders", email="x' OR '1'='1")
    assert result["orders"] == []
    assert run(tools, "get_order", order_id="LK-10184", email="' OR 1=1 --")["found"] is False


# --- Arguments and errors ---


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("LK-10042", "LK-10042"),
        ("lk10042", "LK-10042"),
        ("#10042", "LK-10042"),
        ("10042", "LK-10042"),
        (" LK 10042 ", "LK-10042"),
        ("LK-1004", None),
        ("AB-10042", None),
    ],
)
def test_order_id_normalisation(raw, expected):
    assert normalize_order_id(raw) == expected


def test_lowercase_order_id_is_found(tools):
    assert run(tools, "get_order", order_id="lk10184", email=SARAH)["found"] is True


def test_invalid_order_id_format(tools):
    result = run(tools, "get_order", order_id="order 5", email=SARAH)
    assert result["found"] is False and "LK-10042" in result["message"]


def test_missing_arguments_return_an_error_not_an_exception(tools):
    assert "error" in run(tools, "get_order", order_id="LK-10184")
    assert "error" in run(tools, "find_customer_orders")
    assert "error" in run(tools, "get_order", order_id="LK-10184", email="   ")
    assert "error" in run(tools, "get_order", _invalid_arguments="{bad")


def test_unknown_and_terminal_tools_are_not_run(tools):
    assert run(tools, "delete_order", order_id="LK-10184")["error"].startswith("unknown tool")
    assert "error" in run(tools, "send_reply", reply="x")


def test_missing_database_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="build_db"):
        ShopToolExecutor(tmp_path / "nope.sqlite")


def test_search_knowledge_base_finds_passages(tools):
    results = run(tools, "search_knowledge_base", query="free shipping")["results"]
    assert results and any("60.00" in r["text"] for r in results)
    assert run(tools, "search_knowledge_base", query="zzzz")["results"] == []


def test_money_and_months_helpers():
    assert money(17795) == "$177.95" and money(0) == "$0.00" and money(123456) == "$1,234.56"
    assert add_months(date(2026, 2, 9), 24) == date(2028, 2, 9)
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
