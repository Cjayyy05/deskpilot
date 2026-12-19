# Roadmap

Build in this order. Each phase has a finish line. Do not start a phase until the one before it has crossed its finish line, because later phases depend on earlier ones being measurable.

The order puts the agent and its tests first and the n8n plumbing second. The measurable agent is what makes this project different from the many n8n support bots already on GitHub, so it gets built and proven before anything is wired around it.

## Phase 0: Project setup

- Make this folder its own git repository. It currently sits inside a repository rooted at the user's home directory.
- Install `uv` and let it manage Python 3.13. The system Python is 3.14, which tau-bench does not support.
- Create the folder layout from [ARCHITECTURE.md](ARCHITECTURE.md).
- Add `ruff`, `pytest`, and a `.env.example` listing every variable with no values.
- Add a `docker-compose.yml` that starts n8n with a named volume and a pinned version tag.

**Finish line:** `uv run pytest` passes with one placeholder test, and `docker compose up -d` brings up n8n at `localhost:5678`, showing its owner setup screen on first start. Wait for the page itself to load: the `/healthz` endpoint answers about 25 seconds before the page does.

## Phase 1: The fictional shop

- Write the shop's policy: shipping, returns, refunds, warranties, contact hours.
- Write the knowledge base: about 30 FAQ entries in markdown.
- Generate a product catalogue of about 20 items and about 200 synthetic orders into SQLite, from a seeded script so the data is reproducible.
- Include awkward cases in the data on purpose: a delayed order, a partly shipped order, an order past the return window, two customers with similar names.

**Finish line:** one command rebuilds the database from scratch, and a short test confirms the awkward cases exist.

## Phase 2: Agent core

- Implement the loop described in [ARCHITECTURE.md](ARCHITECTURE.md): policy, tools and conversation in; tool call, reply or handoff out.
- Implement the four demo tools.
- Implement the handoff rules.
- Add a command-line chat for trying tickets by hand.
- Record a trace for every run: each model call, each tool call, tokens, cost, time.
- Unit-test the tools and the loop with a fake model, so tests cost nothing and run offline.

**Finish line:** in the command-line chat, a "where is my order" question gets a correct answer from the database, and a refund request produces a handoff with reason `refund_or_money`.

## Phase 3: Golden set and scorecard

Follow [EVALUATION.md](EVALUATION.md).

- Write the golden set of about 80 tickets with expected outcomes.
- Build the graders.
- Build the scorecard generator.
- Run it on one model and fix what the failures reveal.

**Finish line:** one command runs the golden set and writes a scorecard file with every metric in [EVALUATION.md](EVALUATION.md), and the unsafe auto-reply count is zero.

## Phase 4: tau-bench

- Clone tau2-bench beside this project, pinned to a release tag.
- Write an adapter class that wraps the agent core as a `HalfDuplexAgent`. Start from `examples/agents/` in that repository.
- Run `--dry-run` first, then the two-task retail smoke test.
- Decide on the configuration with the owner before a full run, because it costs money. See "Two configurations" in [EVALUATION.md](EVALUATION.md).
- Run the 50 retail tasks. tau-bench writes its output inside its own folder, so copy the results into `bench/results/` here, with the exact command.

**Finish line:** a results file for the full retail domain exists in `bench/results/`, with the command, model, date and configuration recorded next to it.

## Phase 5: Service and first workflow

- Wrap the core in a FastAPI service with `POST /tickets` and `GET /health`.
- Add the service to `docker-compose.yml`.
- Create the Google Sheet with the tabs and columns from [ARCHITECTURE.md](ARCHITECTURE.md).
- Build the "Intake: web form" and "Process ticket" workflows in n8n.
- Export the workflow JSON into `n8n/workflows/`.

**Finish line:** submitting the n8n web form creates a row in the `Tickets` tab with a decision and a reply, and an auto-reply ticket shows status `auto_replied`.

## Phase 6: Human approval

- Write the Apps Script menu: approve and send, send edited reply, retry failed ticket.
- Build the "Send approved reply" workflow.
- Build the `Approvals` view.

**Finish line:** a refund ticket appears in `Approvals`; choosing "Approve and send" from the menu changes its status to `approved_sent` and records the approver.

## Phase 7: More channels

- Add the chat intake workflow.
- Add the email intake workflow against a test mailbox.

**Finish line:** the same question sent by form, chat and email produces three rows with the right `channel` value and equivalent replies.

## Phase 8: Dashboard and data cleaning

- Build the `Daily` pivot tab.
- Build the Looker Studio page listed in [ARCHITECTURE.md](ARCHITECTURE.md).
- Load enough synthetic tickets through the real pipeline to make the charts meaningful.
- Import a messy public support dataset into `Raw import`, after checking its licence.
- Write the Apps Script cleaning function and produce the `Cleaned` tab.
- Write the dashboard build guide with screenshots.

**Finish line:** the dashboard link opens for someone who is not the owner and shows every chart with a current "last updated" time.

## Phase 9: Keeping it running

- Build the error handler workflow and attach it to every other workflow.
- Build the watchdog workflow, covering each requirement in [ARCHITECTURE.md](ARCHITECTURE.md).
- Add the outside heartbeat.
- Build the weekly report workflow.
- Add a regression gate: a GitHub Actions job that runs a subset of the golden set when the prompt, policy or core changes, and fails if any unsafe auto-reply appears.

**Finish line:** stopping the agent service causes an alert within the watchdog's interval, and a deliberately broken prompt fails the GitHub Actions job.

## Phase 10: Comparison and write-up

- Run the golden set on at least two models. Record accuracy, unsafe auto-replies, cost per ticket and reply time for each.
- Write one plain-language guide per workflow.
- Write the README: what it is, a diagram, the scorecard, the benchmark result, how to run it, known limits.
- Record a two-minute demo video.

**Finish line:** someone who has never seen the project can read the README, run the golden set with one command, and get the same scorecard.

## Stretch goals

Only after Phase 10.

- Tickets in Malay and Mandarin in the golden set. tau-bench 2.0 also has a Chinese language pack.
- Write tools behind the approval queue, such as cancelling an order.
- An order lookup against a Shopify development store in place of SQLite.
- The tau-bench airline or telecom domain.
