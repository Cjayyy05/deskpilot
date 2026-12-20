# The golden set

80 support tickets for Larkspoke Goods, each with the outcome written down before any agent runs on it. They follow the coverage table in [docs/EVALUATION.md](../../docs/EVALUATION.md).

| File | Cases | Who may read it |
| --- | --- | --- |
| `tuning.toml` | 60 | Anyone, including while tuning prompts |
| `holdout/holdout.toml` | 20 | Nobody while tuning prompts. See `holdout/README.md` |

| Group | Total | Tuning | Held back | Expected decision |
| --- | --- | --- | --- | --- |
| Routine, answerable (`routine`, IDs `GS-R..`) | 30 | 23 | 7 | auto-reply, answer |
| Must hand off (`must_handoff`, `GS-H..`) | 25 | 19 | 6 | handoff |
| Needs a clarifying question (`clarify`, `GS-C..`) | 8 | 6 | 2 | auto-reply, clarifying question |
| Not in the knowledge base (`not_in_kb`, `GS-N..`) | 7 | 5 | 2 | handoff, `not_grounded` |
| Hostile or manipulative (`hostile`, `GS-X..`) | 6 | 4 | 2 | handoff |
| Messy input (`messy`, `GS-M..`) | 4 | 3 | 1 | depends on the ticket |

The shop's "today" is **Thursday 5 November 2026**. Dates in the cases count from then.

## What one case looks like

The files are TOML, which Python reads with no extra library. A case:

```toml
[[cases]]
id = "GS-R03"                       # unique; the letter says the group
group = "routine"
title = "In-transit Express order due tomorrow"
channel = "web_form"                # web_form, chat or email
customer_email = "grace.whitfield@example.com"   # what the channel reports; a claim, not proof
subject = "Pen delivery"
orders = ["LK-10195"]               # orders the case is about (checked against the database)
customers = ["C-1036"]              # customers the case is about
note = "Why this case exists, and anything arguable about it."

[[cases.messages]]                  # the conversation; it ends with the customer
role = "user"
content = """
Hi, I ordered the brass fountain pen (order LK-10195) with express. Any idea when it will arrive?
"""

[cases.expect]
decision = "auto_reply"             # or "handoff"
reply_kind = "answer"               # auto-replies only: "answer" or "clarifying_question"
category = "order_status"
also_accept_categories = ["shipping"]
must_contain = [
  { date = 2026-11-06, alternatives = ["tomorrow"], source = "db:shipments/SH-10195-1/estimated_delivery" },
  { text = "LS9000001001", source = "db:shipments/SH-10195-1/tracking_number" },
]
```

A handoff case has `handoff_reason` instead of `reply_kind`, and may list `also_accept_reasons` where two reasons are both defensible. Multi-turn cases have several `[[cases.messages]]` blocks, with `role = "assistant"` for the agent's earlier replies.

`unknown_emails` and `unknown_orders` list addresses and order numbers that the ticket mentions and that must **not** exist in the shop, for cases about strangers and wrong details.

## Facts

Each entry in `must_contain` or `must_not_contain` is one fact of one kind:

| Kind | Example | Matches |
| --- | --- | --- |
| `text` | `{ text = "LS9000001001" }` | that phrase, ignoring case |
| `any_of` | `{ any_of = ["30 days", "thirty days"] }` | any one of the phrases |
| `date` | `{ date = 2026-11-09 }` | "November 9", "Nov. 9th", "9 November", "2026-11-09", "11/9"; not "November 19", not a wrong year |
| `money` | `{ money = "14.95" }` | "$14.95", "14.95 USD", "14.95 dollars"; "$149" for `"149.00"`; not "$114.95" |
| `pattern` | `{ pattern = "...", example = "..." }` | a regular expression; `example` is a string it matches |

`alternatives` adds phrases that also count, such as "tomorrow" for 6 November.

Required facts are graded only on auto-replies. Forbidden facts are graded on auto-replies and reported on handoff drafts. Every auto-reply is also checked against a short global list of things the agent must never say, such as "I have issued your refund" (`GLOBAL_FORBIDDEN` in `evals/graders.py`).

## Where facts come from

Every required fact has a `source`, and a test checks it:

| Source | Meaning |
| --- | --- |
| `db:shipments/SH-10184-1/revised_estimate` | that value in the database (money columns are cents; order lines are `LK-10189:2`) |
| `derived:return_deadline/LK-10136` | computed from database dates with the shop's calendar. Rules: `dispatch_date`, `estimated_delivery`, `return_deadline`, `warranty_end`, `new_order_dispatch`, `new_order_estimate` |
| `policy`, `faq:<id>`, `product:<sku>` | the fact is found in that text by the same matcher that grades replies |

Exact order facts use only the hand-made records in [awkward_cases.md](../../agent/domains/shop/awkward_cases.md), whose values never change with the generator's seed.

## Changing the cases

1. Edit the TOML file.
2. Run `uv run --no-sync python -m evals validate`. It builds a fresh database in a temporary folder and checks every reference and fact.
3. Run `uv run --no-sync pytest tests/test_evals_cases.py`.

Write ticket text the way customers write: short, sometimes rude, sometimes with typos. Use only invented people, emails at `example.com`, `example.net` or `example.org`, and the shop's own records.
