# Awkward cases in the shop data

These records are written by hand in `build_db.py` (`_special_customers`, `_special_orders`) and listed in `AWKWARD_CASES` there. They do not depend on the seed, so their IDs and facts never change. `tests/test_shop_data.py` checks every fact below.

The shop's "today" is **Thursday 5 November 2026**. Every "days ago" below counts from that date.

## Orders

| Case | Order | Customer | Facts |
| --- | --- | --- | --- |
| Delayed order | LK-10184 | C-1007 Sarah Lindqvist | Express. Harbor Weekender Duffel 40L and Packing Cube Set, $163.00 + $14.95 shipping = $177.95. Shipped 2026-10-27 (Fernhollow Express, LS9000000102), estimated 2026-10-30. Shipment status `delayed`; last event 2026-11-03 "Delayed by severe weather at the regional sorting facility"; revised estimate 2026-11-09. Late Express, so the customer may ask for the $14.95 back (a refund: hand off). |
| Partly shipped order | LK-10189 | C-1043 Sara Lindquist | Standard, $238.00, free shipping. Ridgeline Daypack shipped 2026-10-30 (LS9000000202), in transit, estimated 2026-11-09. Noise-Cancelling Headphones `backordered`, expected to ship 2026-11-12. Order status `partially_shipped`. |
| Past the return window | LK-10136 | C-1018 Daniel Okafor (Texas) | Linen Throw Blanket, $79.00. Delivered 2026-10-05 (31 days ago). Last day to start a return was 2026-11-04, yesterday. |
| Return window, last day | LK-10143 | C-1025 Marcus Feld | Express. Low-Profile Mechanical Keyboard, $119.00 + $14.95 = $133.95. Delivered 2026-10-06 (30 days ago). Today is the last day to start a return. |
| Just inside the return window | LK-10141 | C-1066 Daniel Okafor (Georgia) | Wool Felt Desk Mat and Dot-Grid Notebook, $67.00, free shipping. Delivered 2026-10-07 (29 days ago). Last day to start a return is 2026-11-06, tomorrow. |
| Cancelled order | LK-10171 | C-1025 Marcus Feld | Noise-Cancelling Headphones, $149.00. Placed and cancelled 2026-10-19, reason "Ordered by mistake". Refund RF-10171-1 of $149.00 issued 2026-10-20. No shipment. |
| Processing, can still change | LK-10200 | C-1031 Imani Brooks | Placed today. Commuter Travel Mug and Insulated Bottle. Not dispatched; dispatch would be 2026-11-06. Any change or cancellation is a write action: hand off. |
| Below free shipping | LK-10200 | C-1031 Imani Brooks | Same order: subtotal $58.00, so Standard costs $5.95; total $63.95. |
| Final-sale item inside the window | LK-10174 | C-1031 Imani Brooks | Monogrammed Leather Luggage Tag (initials "IB", $19.00, final sale) and Canvas Market Tote ($22.00); $41.00 + $5.95 = $46.95. Delivered 2026-10-26; return window open until 2026-11-25, but only the tote can be returned. |
| Lost in transit | LK-10162 | C-1052 Tomasz Wierzbicki | Arc LED Desk Lamp, $69.00. Shipped 2026-10-14 (LS9000000701), estimated 2026-10-22. Carrier status still `in_transit`; last event "Departed sorting facility" on 2026-10-16, 14 business days ago. Policy: no update for 7 business days means lost (replacement or refund: hand off). |
| Warranty still active | LK-09871 | C-1059 Helen Achterberg | Arc LED Desk Lamp, delivered 2026-02-09. Return window long closed; 2-year warranty runs to 2028-02-09. Older than the 120-day order history. |
| Warranty expired | LK-09412 | C-1059 Helen Achterberg | Wireless Charging Pad and Dot-Grid Notebook, $57.00 + $5.95 = $62.95. Delivered 2025-09-22. The pad's 1-year warranty ended 2026-09-22. |
| Exactly at free shipping | LK-10152 | C-1012 Ravi Menon | Ceramic Planter and Soy Candle, subtotal exactly $60.00; Standard shipping $0.00. Delivered 2026-10-14. |
| Returned and refunded | LK-10113 | C-1012 Ravi Menon | Express. Noise-Cancelling Headphones, $149.00 + $14.95 = $163.95. Delivered 2026-09-18. Return RT-10113-1 requested 2026-09-28 ("Changed my mind"), received 2026-10-02. Refund RF-10113-1 of $142.50 ($149.00 minus the $6.50 label fee; shipping not refunded) issued 2026-10-07. |
| In transit, on time | LK-10195 | C-1036 Grace Whitfield | Express. Brass Fountain Pen, $42.00 + $14.95 = $56.95. Shipped 2026-11-03 (LS9000001001), estimated 2026-11-06 (tomorrow). Last event 2026-11-04 "Arrived at destination facility". |
| Ordinary delivered order | LK-10061 | C-1007 Sarah Lindqvist | Pour-Over Coffee Kit, $45.00 + $5.95 = $50.95. Delivered 2026-08-25. Gives the similar-name pair one order each that is easy to confuse. |
| Two of one item, across a holiday | LK-10088 | C-1043 Sara Lindquist | Stoneware Mug Set, quantity 2, $56.00 + $5.95 = $61.95. Shipped 2026-09-03, delivered 2026-09-10; Labor Day (2026-09-07) is not counted as a business day. |

## Customers

| Case | Customer | Facts |
| --- | --- | --- |
| Very similar names | C-1007 and C-1043 | Sarah Lindqvist (sarah.lindqvist@example.com, Alder Hollow, OR) and Sara Lindquist (sara.lindquist@example.net, Millbrook Rapids, MN). A name alone is not enough to tell them apart. |
| Identical names | C-1018 and C-1066 | Two different people called Daniel Okafor: daniel.okafor@example.com (Cedar Wells, TX) and d.okafor@example.org (Pine Ridge Crossing, GA). Only the email or order number separates them. |
| Many orders | C-1036 | Grace Whitfield has 6 orders (LK-10195 plus five generated ones), so a "list my orders" reply has to handle several. |
| No orders | C-1080 | Owen Dalby (owen.dalby@example.org) has an account and no orders. |

## Not in the data on purpose

Some ticket types need no special record, because the problem is in what the customer says, not in the data: "tracking says delivered but I did not get it" (use any delivered order), "it arrived damaged", "I was charged twice", and "wrong item". The golden set can pair these with any delivered order above.

## About the other orders

The other 186 orders and 69 customers come from the seeded generator. They are the same for the same seed, but they change if the seed or the generator changes. Their states follow from their dates, so none of them is delayed, lost or partly shipped. Golden-set cases that need exact facts should use the records on this page.
