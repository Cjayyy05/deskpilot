# DeskPilot

An AI support desk for a small business: an agent answers routine customer questions, hands risky ones to a human, logs everything to Google Sheets, and is measured with a test set and the tau-bench benchmark. It is a portfolio project, so evidence that it works matters as much as the code.

## Read first

- [docs/BRIEF.md](docs/BRIEF.md): what this is, who it is for, what done looks like
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the parts, the data, and a dated list of verified facts
- [docs/ROADMAP.md](docs/ROADMAP.md): build order with a finish line per phase
- [docs/EVALUATION.md](docs/EVALUATION.md): how results are measured and reported
- [docs/SETUP-CHECKLIST.md](docs/SETUP-CHECKLIST.md): what only the owner can set up

## How to work here

- Follow the roadmap one phase at a time. Show that a phase's finish line is met before starting the next.
- Keep the agent core free of imports from n8n, Google and tau-bench. Adapters wrap it.
- The policy and tools are data passed to the core. Do not hard-code shop rules in the loop.
- When unsure whether the agent should answer or hand off, hand off.
- Unit tests use a fake model. They must run offline and cost nothing.

## Check before you build

n8n is at version 3.x, tau-bench is at 2.0, and model names change often. Your knowledge of all three is likely out of date. Before writing code against any of them, read the current documentation or source. The n8n docs offer an MCP server for this. Update the "Facts checked" table in the architecture document when you confirm or correct something.

## Rules that do not bend

- No real customer data, ever. Only synthetic data and public datasets whose licence allows it.
- No secrets in the repository. Keys live in `.env`, which is ignored by git. Keep `.env.example` current with names only.
- Ask the owner before any run that costs real money. Use `--dry-run` and the smallest test first, and state the estimated cost.
- Every number in the README comes from a generated file and names the command, model, date and configuration behind it.
- A benchmark run that departs from the official configuration is labelled as not comparable to the leaderboard.
- Do not use the name, branding or products of a real company for the demo shop.
- Do not create accounts or accept terms on the owner's behalf. List what is needed and let them do it.

## Commands

Run these from the project folder. Add each new one here when it is created: the chat CLI, the golden set run, the scorecard.

| What | Command |
| --- | --- |
| Install uv (once per computer) | `winget install --id=astral-sh.uv -e`, then open a new terminal |
| Set up Python 3.13 and all dependencies | `uv sync` |
| Run the tests | `uv run pytest` |
| Lint | `uv run ruff check .` |
| Check formatting | `uv run ruff format --check .` (drop `--check` to fix) |
| Rebuild the shop database from scratch | `uv run python -m agent.domains.shop.build_db` (writes `agent/domains/shop/data/shop.sqlite`, prints content and file SHA-256) |
| Try the agent offline with a scripted fake model | `uv run python -m agent.cli --demo` |
| Check every golden case against a fresh shop database | `uv run python -m evals validate` |
| Run the golden set against the perfect fake agent (free) | `uv run python -m evals run --agent oracle` |
| Run the golden set against the real agent (costs money: ask the owner first) | `uv run python -m evals run --agent pipeline --model provider/model-id` (needs `DESKPILOT_SPEND_CAP_USD`; add `--dry-run` to call nothing) |
| Make the 400 demo tickets | `uv run python -m demo.generate` |
| See what a demo replay would send, sending nothing | `uv run python -m demo.replay --dry-run` |
| Test the Sheet scripts | `node --test "apps-script/test/*.test.js"` |
| Test the reliability workflows' logic | `node n8n/workflows/reliability/tests/check-code-nodes.js` |
| Test the benchmark adapter (slow, about 4 minutes) | from `bench/`: `uv run --no-sync pytest` |
| Start n8n and the agent service | `docker compose up -d --build`, then open http://localhost:5678 |
| Stop n8n, keep its data | `docker compose down` |
| n8n logs | `docker compose logs -f n8n` |
| Import the ticket workflows into n8n | `docker compose cp n8n/workflows/tickets n8n:/tmp/tickets`, then `docker compose exec -u node n8n n8n import:workflow --separate --input=/tmp/tickets` |
| Import the reliability workflows into n8n | `docker compose cp n8n/workflows/reliability n8n:/tmp/reliability`, then `docker compose exec -u node n8n n8n import:workflow --separate --input=/tmp/reliability` |
| Export all workflows from n8n | `docker compose exec -u node n8n n8n export:workflow --all --separate --pretty --output=/tmp/export`, then `docker compose cp n8n:/tmp/export ./n8n-export` |

Docker Desktop must be running before `docker compose`. n8n keeps its data in the Docker volume `deskpilot_n8n_data`. `docker compose down -v` deletes that volume and every workflow and credential in it, so do not use `-v` unless you mean it.

## Writing style for docs and guides

Plain words, short sentences. The workflow guides are for people who do not write code.
