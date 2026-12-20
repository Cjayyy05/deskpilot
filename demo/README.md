# Demo ticket volume

A dashboard with twelve rows convinces nobody. This folder makes a few hundred believable,
synthetic support tickets for the Larkspoke Goods demo shop and sends them through the agent
service, so the Phase 8 charts have something real to show.

Everything here is synthetic. Every customer and order comes from the shop database
(`agent/domains/shop/data/shop.sqlite`). Nothing here calls a model API by itself.

## The three commands

Run them from the project folder.

| What | Command |
| --- | --- |
| Make the tickets (and print their shape and ten samples) | `uv run --no-sync python -m demo.generate` |
| See what a replay would do, sending nothing | `uv run --no-sync python -m demo.replay --dry-run` |
| Send tickets to the agent service (costs model money) | `uv run --no-sync python -m demo.replay --limit 5 --confirm-send` |

The shop database must exist first. If it does not:
`uv run --no-sync python -m agent.domains.shop.build_db`.

## Making the tickets

`demo.generate` writes `demo/output/tickets.jsonl` (one ticket per line) and
`demo/output/tickets.meta.json` (seed, count, the database's content digest and the file's
digest). The same seed and the same database give a byte-identical file.

Options: `--count` (default 400), `--seed` (default 20261105), `--db`, `--out`,
`--samples` (tickets printed, chosen for variety, default 10) and `--random-samples`
(extra tickets printed, chosen at random).

Each line has three parts:

- `arrived_at`: when the ticket should appear to have arrived, US Eastern time with its offset.
- `ticket`: a valid `TicketInput`. This is all the agent ever sees.
- `meta`: how the ticket was made: topic, intended route, persona, typing care, any deliberate
  mistake, and which customer and order it refers to. The agent never sees this. The intended
  route is the generator's plan, not a graded answer. Grading is the golden set's job.

## The shape of the inbox

The dashboard's charts show this shape, so it is designed, and the tests check it.

| What | Design | Why |
| --- | --- | --- |
| Time span | 8 weeks up to noon on the shop's "today" (5 Nov 2026) | Enough weeks to show a weekly rhythm; nothing in the shop's future |
| Trend | Rises gently from 0.8 to 1.2 | Heading into the holiday season; a flat line looks fake |
| Weekdays | Monday busiest, weekends about a third of a weekday | The weekend backlog lands on Monday |
| Hours | Most between 9:00 and 18:00, a small evening bump, very little at night | People write from work, then again after dinner |
| Spike | 3 and 4 November | The carrier's weather delay (order LK-10184) |
| Channels | About 42% email, 28% web form, 30% chat | Email still leads at small shops; quick questions go to chat |
| Topics | About 70% routine, 30% need a person | Routine questions dominate a real inbox |
| Order links | About half the tickets are about a real order | Enough for the agent to look things up; many questions need no order |
| Mistakes | About 4% have a wrong order number, an unknown email, or someone else's order | The agent must notice these and not guess |

The exact ranges are in `DESIGN_RANGES` in `demo/summary.py`. The generate command prints
each measured value next to its range.

Tickets stay true to the data on the day they arrive. A "where is my order" ticket is only
written for an order that was placed but not yet delivered that day. A return request only
comes after delivery. A damaged-item report comes within days of delivery.

## How the variety is made

A ticket is put together from parts, each picked separately:

1. a topic (29 of them), and one of several core sentences for it,
2. a real order and its customer, which fill in the product's everyday name ("the lamp",
   "the duffel"), the dates ("on Oct 14", "last week", "9/13") and the shipping method,
3. a persona (polite, neutral, terse, chatty, anxious, annoyed, angry, formal), which decides
   the greeting, an opening line, an extra line, the closing and the sign-off,
4. where the order number goes: in the sentence, on its own line, in brackets, in the subject,
   or missing (and then sometimes the email instead), written as `LK-10042`, `lk-10042`,
   `LK10042`, `#LK-10042` or `10042`,
5. sometimes a second question,
6. the channel's layout: emails get paragraphs and sign-offs, chats get split into several
   short messages,
7. how carefully the customer types: clean, one typo, sloppy (typos, no apostrophes, lower
   case), or texting shorthand ("u", "pls", "thx"). Order numbers and emails are never
   altered by this step.

## Replaying through the agent service

`demo.replay` sends the tickets, oldest first, to `POST /tickets` on the agent service.

- Address and key come from `DESKPILOT_SERVICE_URL` (default `http://localhost:8000`) and
  `DESKPILOT_SERVICE_KEY`, in the environment or `.env`. `--url` overrides the address.
- It always prints the number of tickets first.
- It sends nothing without `--confirm-send`. `--dry-run` sends nothing at all, not even a
  health check.
- `--limit N` sends at most N tickets this run. `--rate` sets the most tickets per second
  (default 0.5, one every two seconds).
- `--cost-per-ticket` prints an estimated total from your own measured cost per ticket.
- Results go to `demo/output/replay_results.jsonl`, one line per ticket, written as each
  answer arrives. Each line keeps `arrived_at`, so the results can later go into the Sheet
  with their synthetic arrival times.
- Interrupted? Run the same command again. Tickets that already succeeded are skipped and
  failed ones are retried.
- It stops at once on a wrong key (401), an unavailable service (503), a lost connection, or
  five errors in a row.
- At the end it prints a summary: decisions, handoff reasons, categories, recorded cost,
  tokens and latency.

### Rehearsing without spending money

`demo.fake_service` is a local stand-in for the agent service. It speaks the same HTTP
contract but decides with a few keyword rules, and every result says `fake-service` as the
model. The replay tests use it. To rehearse by hand, in two terminals:

```powershell
uv run --no-sync python -m demo.fake_service --port 8765 --key rehearsal
```

```powershell
$env:DESKPILOT_SERVICE_KEY = "rehearsal"; uv run --no-sync python -m demo.replay --url http://localhost:8765 --results demo/output/rehearsal_results.jsonl --rate 5 --confirm-send
```

## Tests

```powershell
uv run --no-sync pytest tests/test_demo_generate.py tests/test_demo_replay.py
```

They build a fresh shop database in a temporary folder, run offline, and cost nothing.
