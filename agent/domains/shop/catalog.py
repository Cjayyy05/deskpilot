"""Larkspoke Goods: products and the numeric shop rules the data generator uses.

The customer-facing wording of these rules lives in ``policy.md``. The numbers here must
match that file; ``tests/test_shop_content.py`` checks that they do.
"""

from __future__ import annotations

from dataclasses import dataclass

SHOP_NAME = "Larkspoke Goods"
CURRENCY = "USD"
SHOP_TIMEZONE = "America/New_York"


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    category: str
    price_cents: int
    warranty_months: int  # 0 means no warranty beyond the return window
    final_sale: bool = False  # personalized items cannot be returned


PRODUCTS: tuple[Product, ...] = (
    Product("LS-BAG-01", "Ridgeline Daypack 22L", "Bags", 8900, 24),
    Product("LS-BAG-02", "Harbor Weekender Duffel 40L", "Bags", 12900, 24),
    Product("LS-BAG-03", "Canvas Market Tote", "Bags", 2200, 0),
    Product("LS-TRV-01", "Packing Cube Set (3 pieces)", "Travel", 3400, 0),
    Product("LS-TRV-02", "Monogrammed Leather Luggage Tag", "Travel", 1900, 0, final_sale=True),
    Product("LS-TRV-03", "Insulated Bottle 750 ml", "Travel", 3200, 24),
    Product("LS-KIT-01", "Commuter Travel Mug 350 ml", "Kitchen", 2600, 24),
    Product("LS-KIT-02", "Stoneware Mug Set (2 mugs)", "Kitchen", 2800, 0),
    Product("LS-KIT-03", "Pour-Over Coffee Kit", "Kitchen", 4500, 0),
    Product("LS-KIT-04", "Bamboo Cutting Board", "Kitchen", 3800, 0),
    Product("LS-HOM-01", "Linen Throw Blanket", "Home", 7900, 0),
    Product("LS-HOM-02", "Cedar and Fig Soy Candle", "Home", 2400, 0),
    Product("LS-HOM-03", "Ceramic Planter 15 cm", "Home", 3600, 0),
    Product("LS-DSK-01", "Wool Felt Desk Mat", "Desk", 4900, 0),
    Product("LS-DSK-02", "Dot-Grid Hardcover Notebook A5", "Desk", 1800, 0),
    Product("LS-DSK-03", "Brass Fountain Pen", "Desk", 4200, 12),
    Product("LS-ELE-01", "Arc LED Desk Lamp", "Electronics", 6900, 24),
    Product("LS-ELE-02", "Wireless Charging Pad", "Electronics", 3900, 12),
    Product("LS-ELE-03", "Low-Profile Mechanical Keyboard", "Electronics", 11900, 12),
    Product("LS-ELE-04", "Noise-Cancelling Headphones", "Electronics", 14900, 12),
)

PRODUCTS_BY_SKU: dict[str, Product] = {p.sku: p for p in PRODUCTS}


@dataclass(frozen=True)
class ShippingMethod:
    code: str
    label: str
    cost_cents: int
    min_business_days: int  # transit time after dispatch
    max_business_days: int
    carrier: str


SHIPPING_METHODS: dict[str, ShippingMethod] = {
    "standard": ShippingMethod("standard", "Standard", 595, 4, 6, "Bramblegate Post"),
    "express": ShippingMethod("express", "Express", 1495, 2, 3, "Fernhollow Express"),
    "overnight": ShippingMethod("overnight", "Overnight", 2995, 1, 1, "Fernhollow Express"),
}

# Standard shipping is free when the item subtotal is at least this much.
FREE_STANDARD_SHIPPING_THRESHOLD_CENTS = 6000
# Orders are dispatched this many business days after the order date.
DISPATCH_BUSINESS_DAYS = 1
# A return can be started up to this many calendar days after the delivery date.
RETURN_WINDOW_DAYS = 30
# Deducted from a return refund unless the item was damaged, defective or wrong.
RETURN_LABEL_FEE_CENTS = 650
# Refund for a received return is issued within this many business days.
RETURN_REFUND_BUSINESS_DAYS = 5
# Refund for a cancelled order is issued within this many business days.
CANCELLATION_REFUND_BUSINESS_DAYS = 2
# No tracking update for this many business days means the package is treated as lost.
LOST_AFTER_BUSINESS_DAYS = 7


def shipping_cost_cents(method: str, subtotal_cents: int) -> int:
    """Shipping charged for an order, following section 3 of the policy."""
    if method == "standard" and subtotal_cents >= FREE_STANDARD_SHIPPING_THRESHOLD_CENTS:
        return 0
    return SHIPPING_METHODS[method].cost_cents
