# Handoff notes for AI coding tools

Written on 2026-12-20. Read this before changing anything.

## The rules

The project rules are in [CLAUDE.md](CLAUDE.md). They apply to every AI tool, not only Claude. Read that file in full. The ones that matter most:

- Ask the owner before any run that costs money. Use `--dry-run` first and state the estimated cost.
- No secrets in the repository. Keys live in `.env`, which git ignores.
- No real customer data and no real company names. The shop, Larkspoke Goods, is fictional.
- Do not create accounts or accept terms for the owner.
- Never run `docker compose down -v`. It deletes the owner's n8n data.
- Every number in the README must come from a generated file.
- The folder sits inside a larger git repository in the owner's home folder. Only ever work in this folder's own repository.

## Where things stand

All the code is written and passes its offline tests. **Nothing has run for real.** No model has been called, so there is no accuracy number, no benchmark score and no cost figure. Nothing has run in a real Google Sheet or a logged-in n8n.

[README.md](README.md) has the status of each part. [docs/ROADMAP.md](docs/ROADMAP.md) has the plan. [docs/CONTRACT.md](docs/CONTRACT.md) says how the parts fit together and which files belong to which part.

Checks that passed on 2026-12-20:

| Check | Command | Result |
| --- | --- | --- |
| Python tests | `uv run pytest` | 463 passed |
| Lint and formatting | `uv run ruff check .` and `uv run ruff format --check .` | Clean |
| Sheet script tests | `node --test "apps-script/test/*.test.js"` | 88 passed |
| Reliability workflow logic | `node n8n/workflows/reliability/tests/check-code-nodes.js` | 28 passed |
| Benchmark adapter tests | from `bench/`: `uv run --no-sync pytest` | 69 passed (takes about 4 minutes) |
| Agent Docker image | `docker compose up -d --build agent` | Healthy; holds the real pipeline and shop database |

## Git state

Only Phases 0 and 1, the shared contract and the dependencies are committed (last commit `d3d56c0`). **Everything else is uncommitted.** Commit before making large changes, and only when the owner asks.

## Waiting on the owner

Nothing below can be done by an AI tool.

1. Copy `.env.example` to `.env` and add a DeepSeek or Gemini API key.
2. Run `docker compose up -d`, open http://localhost:5678 after about a minute, and create the n8n owner account.
3. Create a Google account for the project with an empty Google Sheet.

See [docs/SETUP-CHECKLIST.md](docs/SETUP-CHECKLIST.md) for the rest.

## Known gaps and things not verified

- **n8n ticket workflows are only partly tested.** They import into n8n 3.6.8. The last run of their 40 scenario tests on the final files stopped at 23, and those were not checked. The test scripts were throwaway and are not in the repository. See "What was verified" in [n8n/README.md](n8n/README.md).
- **n8n reliability workflows** were stopped during their wrap-up. Their own table of what was verified is in [n8n/RELIABILITY.md](n8n/RELIABILITY.md). No reviewer has read the workflow files node by node.
- **`LiteLLMClient` has never called a real model.** LiteLLM 1.114.2 model strings and pricing are verified in the bundled price table (`deepseek/deepseek-flash`, `deepseek/deepseek-v4-pro`, `gemini/gemini-3.8-flash`, `gemini/gemini-4-hydrogen`), but live calls are not yet verified.
- **The eval runner stops after one ticket if the model has no known price**, because it can no longer enforce the spending cap (`evals/runner.py`). The candidate DeepSeek and Gemini models above are all priced in LiteLLM 1.114.2.
- **A failed model call is a server error, not a handoff** (`agent/domains/shop/pipeline.py`). The contract does not say which is intended.
- **The GitHub Actions files have never run on GitHub.** The pinned action versions in `.github/workflows/` were not confirmed against the tags.
- **The Sheet scripts have never run in a real Google Sheet.**
- **Three agent files changed on disk without a known author** on 2026-12-20: `agent/core/models.py`, `agent/cli.py`, `agent/domains/shop/tools.py`. Tests pass. They were never committed, so git cannot show what changed.
- **The eval gate has no failing exit code of its own.** The workflow reads `scorecard.json` instead. It also does not compare with an earlier run, which [docs/EVALUATION.md](docs/EVALUATION.md) asks for.
- More detail on how the parts fit is in [tests/INTEGRATION-NOTES.md](tests/INTEGRATION-NOTES.md).

## Requested changes not yet made

All five items originally listed here (`N8N_WEBHOOK_URL` in `docker-compose.yml`/`.env.example`, webhook contract in `docs/CONTRACT.md`, workflow table and n8n 3.x facts in `docs/ARCHITECTURE.md`, SMTP+IMAP note in `docs/SETUP-CHECKLIST.md`, and `estimated_delivery` for `processing` orders in `get_order`) were completed on 2026-12-20. Remaining optional items from `n8n/README.md` depend on owner decisions (such as adding a `last_error` column or pointing the reliability workflows at `DeskPilot - Settings`).

## Decisions only the owner can make

1. Can the agent confirm a refund the database shows as already issued, or does every refund topic go to a person? (GS-R04)
2. Is "what's your phone number?" a request for a person, or a question to answer with "no phone support"? (GS-R19)
3. When a customer cannot be identified and wants something only a person can do, which handoff reason wins: `cannot_identify` or `needs_write_action`? (GS-H19)
4. For an eligible "can I return this?", should the agent answer with the steps or hand off?
5. Should a person consider exceptions for returns past the 30-day window? (GS-R11)
6. Should the `Tickets` sheet get a `last_error` column, so failure reasons stop borrowing `draft_reply`?
7. Keep the shop American with US dollars, or change it?
8. Which two models to compare, and whether to pay for the official tau-bench configuration.

Do not open `evals/golden/holdout/` while changing the agent or its prompt. Those cases are held back so the final score is honest.

## What to do next, in order

1. Once the owner adds an API key: run the smallest real test first, such as one ticket through `uv run python -m agent.cli`, and state the cost.
2. Run the golden set on the tuning cases with a spending cap, and read every failure.
3. Import the n8n workflows into the owner's n8n, repeat the scenario tests, and run one ticket end to end into the Sheet.
4. Then follow [docs/ROADMAP.md](docs/ROADMAP.md): benchmark, dashboard, reliability tests, model comparison, video.
