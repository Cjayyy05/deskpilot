# Larkspoke Goods: the demo shop

Larkspoke Goods is a made-up online shop selling everyday home, kitchen, desk and travel goods in the United States. Everything here is synthetic. The agent gets this folder's policy and knowledge base as data, and reads orders from the SQLite database through read-only tools.

## Files

| File | What it is |
| --- | --- |
| `policy.md` | The customer policy: shipping, returns, refunds, warranty, order changes, hours. The authority for every answer. |
| `knowledge_base/faq.md` | 32 frequently asked questions, each with a stable ID |
| `knowledge_base/products.md` | The 20 products, with price and warranty |
| `catalog.py` | Products and the numeric rules (prices, shipping costs, return window). Must match `policy.md`; a test checks this |
| `clock.py` | The shop's fixed "today" and business-day counting |
| `content.py` | Loads the policy and knowledge base |
| `build_db.py` | Builds the SQLite database from scratch |
| `awkward_cases.md` | The hand-made tricky records and their IDs |
| `data/shop.sqlite` | The built database. Not in git; rebuild it with the command below |

## Build the database

```powershell
uv run python -m agent.domains.shop.build_db
```

This deletes `data/shop.sqlite` if it exists and writes a new one. It prints the row counts and two SHA-256 digests: one of the content (schema and rows) and one of the file. The same seed gives the same digests every time.

Options: `--seed N` (default 20261105), `--out PATH`, `--today YYYY-MM-DD`, `--no-awkward-cases`.

## What "today" means

The shop's "today" is a fixed date, **Thursday 5 November 2026** (`SHOP_TODAY` in `clock.py`), not the computer's date. All order dates are placed relative to it, and the database stores it in `meta` under the key `today`.

Anything that needs today's date for the shop must read `meta.today`, never the system clock. This keeps cases such as "this order is past the return window" true whenever the tests run.

`--today` builds random data for another date. The hand-made cases are written for 5 November 2026 only, so `--today` needs `--no-awkward-cases`.

Business days are Monday to Friday, except the shop holidays in `clock.py` (policy section 9). An order is dispatched 1 business day after it is placed. The estimated delivery date is the dispatch date plus 6 business days for Standard, 3 for Express and 1 for Overnight.

## Schema

Money is stored in cents (integers). Dates are ISO `YYYY-MM-DD` text.

| Table | Key | Columns |
| --- | --- | --- |
| `meta` | `key` | `value`. Keys: `shop_name`, `today`, `seed`, `generator_version`, `currency`, `timezone`, `return_window_days` |
| `products` | `sku` | `name`, `category`, `price_cents`, `warranty_months` (0 = none), `final_sale` (0/1) |
| `customers` | `customer_id` (`C-1001`) | `first_name`, `last_name`, `email` (unique), `phone` (may be empty), `address_line1`, `city`, `state`, `postal_code`, `created_on` |
| `orders` | `order_id` (`LK-10001`) | `customer_id`, `placed_on`, `status`, `shipping_method`, `subtotal_cents`, `shipping_cents`, `total_cents`, `payment_method` (`card`, `store_credit`), `ship_to_name`, `ship_to_line1`, `ship_to_city`, `ship_to_state`, `ship_to_postal_code`, `cancelled_on`, `cancel_reason` |
| `order_items` | (`order_id`, `line_no`) | `sku`, `quantity`, `unit_price_cents`, `personalization`, `status`, `shipment_id` (empty until dispatched), `expected_ship_on` (backordered items) |
| `shipments` | `shipment_id` (`SH-10042-1`) | `order_id`, `carrier`, `tracking_number`, `tracking_url`, `shipped_on`, `estimated_delivery`, `revised_estimate`, `delivered_on`, `status`, `last_event`, `last_event_on` |
| `refunds` | `refund_id` (`RF-10042-1`) | `order_id`, `amount_cents`, `reason` (`cancellation`, `return`), `issued_on` |
| `returns` | `return_id` (`RT-10042-1`) | `order_id`, `line_no`, `reason`, `requested_on`, `received_on`, `label_fee_cents`, `refund_id` |

Status values:

- `orders.status`: `processing`, `partially_shipped`, `shipped`, `delivered`, `cancelled`, `returned`
- `order_items.status`: `awaiting_dispatch`, `backordered`, `shipped`, `delivered`, `cancelled`, `returned`
- `shipments.status`: `in_transit`, `delayed`, `delivered`. The carrier's status: a parcel the policy treats as lost (no update for 7 business days) still shows `in_transit`, so the rule has to be applied by whoever reads `last_event_on`.

The planned read-only tools map onto this directly: `get_order(order_id)` reads one `orders` row with its `order_items`, `shipments`, `refunds` and `returns`; `find_customer_orders` finds the customer by email in `customers` and lists their `orders` (index on `orders.customer_id`).

## Synthetic data rules

- Names are invented combinations. Emails use only `example.com`, `example.net` and `example.org`.
- Phone numbers use 555-0100 to 555-0199, the range reserved for fiction in North America.
- Street names and towns are invented. The carriers (Bramblegate Post, Fernhollow Express) are invented. Tracking links point to `track.example.com`.
