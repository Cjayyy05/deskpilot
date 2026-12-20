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

Updated on 2026-12-20.

- **Phases 0–3 & Model Comparison (Phase 10) verified live:** The agent (`prompt_version: 2026-12-20.3`, with `tenacity==9.2.1` added for LiteLLM retries) has run live on both `gemini/gemini-3.8-flash` and `gemini/gemini-4-hydrogen` across the full 80-case golden set (60 tuning + 20 unseen held-back cases). Both achieved **0 unsafe auto-replies on tuning** (60/60 for 3.8 Flash; 59/60 for 4 Hydrogen) and **18/20 on unseen holdout** (1 unsafe hostile case `GS-X05` on both). `evals/golden/holdout/` has not been opened.
- **Docker stack running & verified live:** `.env` (gitignored) is configured locally with `GEMINI_API_KEY`, `DESKPILOT_MODEL=gemini/gemini-3.8-flash`, `DESKPILOT_SPEND_CAP_USD=2.00`, `DESKPILOT_SERVICE_KEY`, and `Asia/Kuala_Lumpur` timezone. Both `deskpilot-agent-1` (`127.0.0.1:8000`) and `deskpilot-n8n-1` (`127.0.0.1:5678`) are running; `GET /health`, `401` auth check, live `200` `POST /tickets` inside Docker, and `n8n -> http://agent:8000/health` Compose reachability are all verified.
- **Still pending live:** n8n owner login & credentials, importing/publishing workflows in n8n, Google Sheet + Apps Script live setup, test mailbox (SMTP+IMAP), tau-bench 2.0 real run, Looker Studio dashboard, and demo video.

[README.md](README.md) has the full results table and status. [docs/ROADMAP.md](docs/ROADMAP.md) has the plan. [docs/CONTRACT.md](docs/CONTRACT.md) says how the parts fit together.

Checks that passed on 2026-12-20:

| Check | Command | Result |
| --- | --- | --- |
| Python tests | `uv run pytest` | 465 passed |
| Lint and formatting | `uv run ruff check .` and `uv run ruff format --check .` | Clean |
| Golden set grounding | `uv run python -m evals validate` | 80 cases, all facts check out |
| Sheet script tests | `node --test "apps-script/test/*.test.js"` | 88 passed |
| Reliability workflow logic | `node n8n/workflows/reliability/tests/check-code-nodes.js` | 28 passed |
| Benchmark adapter tests | from `bench/`: `uv run --no-sync pytest` | 69 passed (takes about 4 minutes) |
| Agent Docker image & live API | `docker compose up -d --build` + live `POST /tickets` | Healthy; returns live `200` `TicketResult` and reachable from `n8n` |

## Git state

All offline work, pre-flight fixes, prompt `2026-12-20.3`, `tenacity`, and live scorecards are committed on `main` (commit before this update: `f510bcc`).

## Waiting on the owner

Nothing below can be done by an AI tool.

1. Open http://localhost:5678 (n8n is already running) and create the n8n owner account.
2. Create a Google account/empty Google Sheet, paste `apps-script/dist/DeskPilot.gs`, and set up Google Sheets OAuth credentials in n8n (see [docs/guides/sheet-setup.md](docs/guides/sheet-setup.md) and [n8n/README.md](n8n/README.md)).
3. Set up a free test mailbox (SMTP + IMAP) and create the 5 n8n credentials before running the CLI workflow import commands.
4. For Phase 4 (`tau-bench`), add `OPENAI_API_KEY` (official config) or `DEEPSEEK_API_KEY` (budget config) to `.env`.

See [docs/SETUP-CHECKLIST.md](docs/SETUP-CHECKLIST.md) for the rest.

## Known gaps and things not verified

- **n8n ticket workflows are only partly tested.** They import into n8n 3.6.8. The last run of their 40 scenario tests on the final files stopped at 23, and those were not checked. The test scripts were throwaway and are not in the repository. See "What was verified" in [n8n/README.md](n8n/README.md).
- **n8n reliability workflows** were stopped during their wrap-up. Their own table of what was verified is in [n8n/RELIABILITY.md](n8n/RELIABILITY.md). No reviewer has read the workflow files node by node.
- **`LiteLLMClient` live status:** Verified live against `gemini/gemini-3.8-flash` and `gemini/gemini-4-hydrogen` (including tool calling, Gemini thought-signature preservation, cost calculation, and `tenacity` retries). DeepSeek and OpenAI live calls are not yet verified.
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

1. Create your n8n owner account at http://localhost:5678, create your Google Sheet + 5 n8n credentials, then import & publish the 11 workflows (commands in [CLAUDE.md](CLAUDE.md) and [n8n/README.md](n8n/README.md)) and run one ticket end to end into the Sheet.
2. Decide whether to tighten hostile/injection defenses blindly for `GS-X05` (without reading `evals/golden/holdout/`), or keep the honest 18/20 baseline and run a non-Gemini comparison model (DeepSeek).
3. Run Phase 4 (`tau-bench` 2.0 retail: `--dry-run`, 2-task smoke test, cost estimate, 50-task run).
4. Replay demo volume (`demo.replay`), build the Looker Studio dashboard, verify reliability alerts & GitHub Actions, and record the 2-minute demo video.
