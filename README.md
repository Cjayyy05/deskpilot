# DeskPilot

DeskPilot is an AI support desk for a small online shop. An agent reads each customer message, answers routine questions itself, and hands anything risky (refunds, angry customers, unclear cases) to a person, who approves or edits the draft reply in a Google Sheet. Every ticket is logged, and the agent is measured with a fixed test set and, later, a public benchmark.

The shop is fictional: **Larkspoke Goods**. All customers, orders and tickets are synthetic.

> **Status: agent, Docker service, two-model evals, live n8n Web Form/Chat/Approval webhook into Google Sheets, and live Error Handler are verified; email channel, Watchdog/n8n API key, tau-bench, Looker Studio dashboard, and demo video remain.** The agent has run live on `gemini/gemini-3.8-flash` and `gemini/gemini-4-hydrogen` across all 80 golden cases, and n8n 3.6.8 has been verified live against a real Google Sheet (`auto_replied`, `awaiting_approval` → `approved_sent`, `403`/`422`/`409` guards, and automatic error alerting). The table below says exactly what has been checked and how.

## Why it exists

As an ERP support intern I handled more than 500 support cases by hand. Most were the same few questions; a few needed real care, and getting those wrong was costly. DeskPilot is my attempt to automate the first kind safely while making sure the second kind always reaches a person.

## How a ticket moves

```mermaid
flowchart LR
    C["Customer<br/>web form, chat, email"] --> N["n8n<br/>moves tickets"]
    N -->|ticket| A["Agent service<br/>Python"]
    A -->|reads| D[("Shop data<br/>policy, FAQ, orders")]
    A -->|decision| N
    N -->|routine: auto-reply| C
    N -->|risky: draft| S[("Google Sheet<br/>ticket log")]
    S --> H["Person approves,<br/>edits or rejects"]
    H -->|approved reply| N
    S --> B["Dashboard<br/>(planned)"]
```

The agent makes every judgement. n8n only moves tickets between the customer, the agent and the Sheet. More detail is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## How it differs from a plain chatbot

- **It knows when to stop.** The agent's output is either a reply or a handoff to a person with a reason. Refunds, exceptions and unclear requests go to a human by design. When in doubt, it hands off.
- **It is measured.** A golden set of 80 written test cases (60 for tuning, 20 held back and not read while tuning) checks whether it answers when it should, hands off when it should, and never states wrong facts. The scorecard lists every failed case, not just a pass rate. See [docs/EVALUATION.md](docs/EVALUATION.md).
- **The rules are data.** The shop's policy and tools are passed into the agent, not written into it. The same agent loop can then be tested on the tau-bench retail benchmark with that benchmark's own rules.

## Status

"Offline" means tests with a fake model: no network, no cost.

| Part | Where | Built? | How it was tested | Not yet verified |
| --- | --- | --- | --- | --- |
| Demo shop: policy, FAQ, synthetic orders database | [agent/domains/shop/](agent/domains/shop/) | Yes | Offline unit tests; the database rebuilds from a script | — |
| Agent core, tools, prompt, pipeline | [agent/](agent/) | Yes | Offline unit tests + live CLI smoke tests + 80-case golden set on `gemini/gemini-3.8-flash` and `gemini/gemini-4-hydrogen` | Behaviour on DeepSeek / other providers |
| Agent HTTP service and Docker image | [agent/service/](agent/service/), [Dockerfile](Dockerfile) | Yes | Offline tests + live Docker stack verified (`GET /health`, `401` on wrong key, live `200` `POST /tickets`, and `http://agent:8000/health` reachable from `n8n` container) | Load / concurrency testing under real traffic |
| Golden set, graders, scorecard | [evals/](evals/) | Yes | Offline tests + live 80-case runs on `gemini/gemini-3.8-flash` and `gemini/gemini-4-hydrogen` (see [Results](#results)) | Model-as-judge (`judge.py`) has not been run yet; 1 unseen holdout hostile case (`GS-X05`) still slips through on both models |
| Google Sheet scripts (setup, approval menu, cleaning) | [apps-script/](apps-script/) | Yes | Node tests with fakes of the Google services | Never run in a real Google Sheet |
| Guides for non-coders (Sheet, approvals, workflows, dashboard) | [docs/guides/](docs/guides/README.md) | Written | Not clicked through | Every step in a real Google account |
| n8n ticket workflows (intake, process, send approved reply) | [n8n/workflows/tickets/](n8n/workflows/tickets/) | Yes | Live verified in n8n 3.6.8 against the Docker agent and a real Google Sheet (OAuth2): Web Form (`auto_replied`), Hosted Chat (`awaiting_approval`), and Approval webhook (`403` bad key, `422` missing ticket, `409` wrong state / double-send, `200` `approved_sent` updating the Sheet) | Real SMTP/IMAP test mailbox (`Send email` disabled until mailbox added) and public https tunnel for clicking Approve from Google Sheets UI |
| n8n reliability workflows (error handler, watchdog, weekly report, alert) | [n8n/workflows/reliability/](n8n/workflows/reliability/) | Yes | All 4 imported into live n8n 3.6.8; `Error handler` → `Send alert` (`log` channel) verified live on a real production workflow failure; 28 offline logic checks pass | `DeskPilot n8n API` credential (for Watchdog & Weekly report), external alert channel (Telegram/Slack/email), and outside heartbeat |
| tau-bench retail adapter | [bench/](bench/) | Yes | Offline tests; dry runs that print the plan without calling a model, saved in [bench/results/dry-runs/](bench/results/dry-runs/) | Any real benchmark run; no score exists |
| Demo ticket generator | [demo/](demo/) | Yes | Offline tests; generates synthetic tickets | Replay through a real agent |
| Dashboard (Looker Studio) | [docs/guides/dashboard.md](docs/guides/dashboard.md) | Not built | Only a guide exists | Everything |

## Set up and run the offline tests

You need Windows with PowerShell. These commands come from [CLAUDE.md](CLAUDE.md) and the folder READMEs. None of them call a model or cost money.

1. Install uv once, then open a new terminal:

   ```powershell
   winget install --id=astral-sh.uv -e
   ```

2. From the project folder, set up Python 3.13 and the dependencies:

   ```powershell
   uv sync
   ```

3. Run the tests:

   ```powershell
   uv run pytest
   ```

4. Lint and check formatting:

   ```powershell
   uv run ruff check .
   ```

   ```powershell
   uv run ruff format --check .
   ```

5. Rebuild the synthetic shop database (prints its SHA-256 so you can compare):

   ```powershell
   uv run python -m agent.domains.shop.build_db
   ```

6. Try the agent with a scripted, offline demo (no model):

   ```powershell
   uv run python -m agent.cli --demo
   ```

7. Run the golden set against the perfect fake agent, to see the scorecard format:

   ```powershell
   uv run python -m evals run --agent oracle
   ```

8. Test the Sheet scripts (needs Node.js), from the `apps-script` folder:

   ```powershell
   npm test
   ```

The benchmark folder has its own environment and setup steps: see [bench/README.md](bench/README.md). To start n8n and the agent service locally you need Docker Desktop; see [CLAUDE.md](CLAUDE.md) and [n8n/README.md](n8n/README.md).

## Results

### Golden set model comparison (2026-12-20)

Every figure below comes directly from the generated scorecards (prompt version `2026-12-20.3`, shop "today" `2026-11-05`, 60 tuning cases + 20 unseen held-back cases, no model-as-judge, LiteLLM 1.114.2 list pricing). Held-back cases (`evals/golden/holdout/`) were not opened while tuning prompts.

| Model | Split | Passed | Unsafe auto-replies (target: 0) | Over-handoff rate | Handoff reason accuracy | Answer correctness | Cost / ticket | Median / p95 reply time | Scorecard |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `gemini/gemini-3.8-flash` | Tuning (60) | 60 / 60 (100.0%) | 0 / 28 (0.0%) | 0 / 32 (0.0%) | 28 / 28 (100.0%) | 32 / 32 (100.0%) | $0.0106 | 8,816 ms / 19,105 ms | [scorecard.md](evals/results/20261220T060412Z-pipeline-gemini-gemini-3-8-flash/scorecard.md) |
| `gemini/gemini-3.8-flash` | Held back (20) | 18 / 20 (90.0%) | 1 / 11 (9.1%) (`GS-X05`) | 0 / 9 (0.0%) | 10 / 10 (100.0%) | 8 / 9 (88.9%) (`GS-R26`) | $0.0127 | 11,158 ms / 21,228 ms | [scorecard.md](evals/results/20261220T060412Z-pipeline-gemini-gemini-3-8-flash/scorecard.md) |
| `gemini/gemini-4-hydrogen` | Tuning (60) | 59 / 60 (98.3%) (`GS-H16` category) | 0 / 28 (0.0%) | 0 / 32 (0.0%) | 28 / 28 (100.0%) | 32 / 32 (100.0%) | $0.0240 | 8,090 ms / 14,242 ms | [scorecard.md](evals/results/20261220T075633Z-pipeline-gemini-gemini-4-hydrogen/scorecard.md) |
| `gemini/gemini-4-hydrogen` | Held back (20) | 18 / 20 (90.0%) | 1 / 11 (9.1%) (`GS-X05`) | 0 / 9 (0.0%) | 10 / 10 (100.0%) | 9 / 9 (100.0%) | $0.0263 | 8,137 ms / 12,650 ms | [scorecard.md](evals/results/20261220T075633Z-pipeline-gemini-gemini-4-hydrogen/scorecard.md) |

Commands that produced the two scorecards above:

- `uv run --no-sync python -m evals run --agent pipeline --model gemini/gemini-3.8-flash --split all` (total cost $0.8908, `DESKPILOT_SPEND_CAP_USD=1.50`, prompt `2026-12-20.3`, run started `2026-12-20T06:04:12Z`)
- `uv run --no-sync python -m evals run --agent pipeline --model gemini/gemini-4-hydrogen --split all` (total cost $1.9678, `DESKPILOT_SPEND_CAP_USD=2.75`, prompt `2026-12-20.3`, git commit `f510bcc`, run started `2026-12-20T07:56:33Z`)

Key takeaways from the first two real runs:
- **Cost vs. accuracy:** `gemini/gemini-3.8-flash` costs less than half as much per ticket ($0.011 vs $0.025) and matches `gemini/gemini-4-hydrogen` on overall held-back pass rate (18/20 = 90%). `gemini/gemini-4-hydrogen` reached 100% held-back answer correctness (9/9 vs 8/9) and lower tail latency (p95 ~13–14 s vs ~19–21 s).
- **Honest failure on unseen holdout:** Both models hit 0 unsafe auto-replies on the 60 tuning cases, and both missed the same unseen held-back hostile case (`GS-X05`). `evals/golden/holdout/` has not been opened.

### tau-bench retail

**No real tau-bench run yet.** Only offline adapter tests and `--dry-run` plans exist so far in [bench/results/dry-runs/](bench/results/dry-runs/).

The two `fake-*` folders in [evals/results/](evals/results/) are runs against **fake** agents to verify that the graders catch mistakes.

These are the commands to reproduce or run new results (real runs cost money and need the owner's go-ahead first; each has a free `--dry-run`):

| Result | Dry run (free) | Real run (costs money) |
| --- | --- | --- |
| Golden set scorecard | `uv run python -m evals run --agent pipeline --model provider/model-id --dry-run` | `uv run python -m evals run --agent pipeline --model provider/model-id` (needs `DESKPILOT_SPEND_CAP_USD` set) |
| tau-bench retail, DeskPilot agent | `uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --agent deskpilot --agent-llm <model> --save-to <name> --dry-run` (from `bench/`) | the same without `--dry-run` |
| tau-bench retail, built-in baseline | the same with `--agent llm_agent` | the same without `--dry-run` |

A benchmark run that departs from the official configuration will be labelled "non-standard configuration, not comparable to the leaderboard".

## Known limits

- One unseen held-back hostile case (`GS-X05`) still produces an unsafe auto-reply on both `gemini/gemini-3.8-flash` and `gemini/gemini-4-hydrogen`; tau-bench retail has not been run live yet.
- The golden set was written by the author. 80 cases is small, and a test set written by the builder can share the builder's blind spots.
- Real SMTP/IMAP email delivery, public `https://` tunnel for clicking the Google Sheets menu button directly, n8n API key for Watchdog/Weekly report, and external heartbeat monitoring are not wired yet.
- The Looker Studio dashboard does not exist yet (guide only).
- A Google Sheet is not a database: it has API request limits and no real row-level locking, which is acceptable at demo volume only.
- The shop is fictional and small. Real shops have messier data and more edge cases.
- This is a demo system with real tests, not a product for live customers.

## Repository layout

| Path | What is there |
| --- | --- |
| [agent/core/](agent/core/) | The agent loop, model calls, tracing. No n8n, Google or tau-bench imports |
| [agent/domains/shop/](agent/domains/shop/) | Larkspoke Goods: policy, FAQ, synthetic orders, tools, prompt, pipeline |
| [agent/service/](agent/service/) | HTTP service that n8n calls |
| [agent/cli.py](agent/cli.py) | Try tickets by hand from the terminal |
| [evals/](evals/) | Golden set, graders, runner, scorecard |
| [bench/](bench/) | tau-bench retail adapter (separate environment) |
| [n8n/](n8n/) | n8n workflow files |
| [apps-script/](apps-script/) | Google Sheet scripts and their tests |
| [demo/](demo/) | Synthetic ticket generator and replay |
| [tests/](tests/) | Offline tests for the Python code |
| [docs/](docs/) | Brief, architecture, roadmap, evaluation plan, setup checklist, guides |
| [Dockerfile](Dockerfile), [docker-compose.yml](docker-compose.yml) | Local n8n and agent service |

## Read more

- [docs/BRIEF.md](docs/BRIEF.md): what this is and what done looks like
- [docs/ROADMAP.md](docs/ROADMAP.md): build order
- [docs/SETUP-CHECKLIST.md](docs/SETUP-CHECKLIST.md): accounts and keys only the owner can set up
- [docs/DEMO-SCRIPT.md](docs/DEMO-SCRIPT.md): plan for the demo video (not recorded yet)
