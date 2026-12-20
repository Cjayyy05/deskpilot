# DeskPilot

DeskPilot is an AI support desk for a small online shop. An agent reads each customer message, answers routine questions itself, and hands anything risky (refunds, angry customers, unclear cases) to a person, who approves or edits the draft reply in a Google Sheet. Every ticket is logged, and the agent is measured with a fixed test set and, later, a public benchmark.

The shop is fictional: **Larkspoke Goods**. All customers, orders and tickets are synthetic.

> **Status: end-to-end stack verified live (agent, Docker service, two-model 80-case evals, 2-task Gemini `tau-bench` smoke tests, n8n 3.6.8 with 10/11 workflows published including Watchdog + Error handler + Weekly report, real Google Sheet with 42 live tickets + live UI `Approve and send` button + live `Daily`/`Approvals` formulas, Looker Studio dashboard, and green GitHub Actions CI).** Optional items remaining: full 50-task `tau-bench` run, SMTP/IMAP test mailbox for the email channel, outside heartbeat URL, and demo video. The table below says exactly what has been checked and how.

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
    S --> B["Dashboard<br/>Looker Studio"]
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
| Google Sheet scripts (setup, approval menu, cleaning) | [apps-script/](apps-script/) | Yes | 88 Node tests + live verified in a real Google Sheet (`Set up or repair this Sheet`, `Check settings`, `Approvals` `QUERY` tab, fixed `Daily` `ARRAYFORMULA` summary across 42 tickets, and live `DeskPilot → Approve and send` via HTTPS tunnel updating status, approver email, and `sent_at`) | `Clean Raw import into Cleaned` in a real Sheet (verified via Node CLI `demo-clean.js`) and multi-editor lock contention |
| Guides for non-coders (Sheet, approvals, workflows, dashboard) | [docs/guides/](docs/guides/README.md) | Written | Sheet setup, approval menu, reliability setup, and Looker Studio dashboard clicked through live | Email channel guide and public report sharing |
| n8n ticket workflows (intake, process, send approved reply) | [n8n/workflows/tickets/](n8n/workflows/tickets/) | Yes | Live verified end-to-end in n8n 3.6.8 against the Docker agent and a real Google Sheet (OAuth2): 42 live tickets processed cleanly (Web Form + Hosted Chat, `status=success` on all 42), Approval webhook (`403`/`422`/`409`/`200 approved_sent` + double-send guard), and live click of `DeskPilot → Approve and send` inside Google Sheets over `cloudflared` HTTPS tunnel | Real SMTP/IMAP test mailbox (`Send email` disabled until mailbox added) |
| n8n reliability workflows (error handler, watchdog, weekly report, alert) | [n8n/workflows/reliability/](n8n/workflows/reliability/) | Yes | All 4 imported and published in live n8n 3.6.8 with `DeskPilot n8n API` credential verified; `Error handler` → `Send alert` (`log`) verified on a real failure; `Watchdog` running live every 5 minutes (`status=success` with alert deduplication); 28 offline logic checks pass | External alert channel (Telegram/Slack/email) and outside heartbeat URL |
| tau-bench retail adapter | [bench/](bench/) | Yes | Offline tests (69 passed); dry runs in [bench/results/dry-runs/](bench/results/dry-runs/); live 2-task Gemini smoke tests (`--task-ids 6 16`) passed 2/2 for both DeskPilot and baseline (see [tau-bench retail](#tau-bench-retail)) | Full 50-task retail run and official OpenAI customer/judge configuration |
| Demo ticket generator | [demo/](demo/) | Yes | Offline tests; 40 evenly sampled synthetic tickets from `demo/output/tickets.jsonl` replayed live through n8n Web Form (27) and Hosted Chat (13) into the real Google Sheet (`0` HTTP errors, `42/42` total live tickets succeeded) | Email intake channel replay |
| Dashboard (Looker Studio) | [docs/guides/dashboard.md](docs/guides/dashboard.md), [docs/dashboard.png](docs/dashboard.png) | Yes | Built live on top of the real `Daily` and `Tickets` Sheet tabs with Owner's credentials (5 KPI scorecards + top categories, ranked handoff reasons, and tickets per day; verified 42 tickets, 61.90% auto-resolved, `$0.0180` avg cost/ticket; snapshot in [docs/dashboard.png](docs/dashboard.png)) | Enabling Unlisted link sharing (blocked in automated browser by reCAPTCHA; one manual click in Looker Studio) |

## Set up and run the offline tests

You need Windows with PowerShell. These commands come from the folder READMEs and [docs/SETUP-CHECKLIST.md](docs/SETUP-CHECKLIST.md). None of them call a model or cost money.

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

The benchmark folder has its own environment and setup steps: see [bench/README.md](bench/README.md). To start n8n and the agent service locally you need Docker Desktop; see [n8n/README.md](n8n/README.md) and [docs/SETUP-CHECKLIST.md](docs/SETUP-CHECKLIST.md).

## Dashboard

Live one-page Looker Studio dashboard backed by the `Daily` and `Tickets` tabs of the DeskPilot Google Sheet (42 synthetic tickets processed live through n8n 3.6.8 and `gemini/gemini-3.8-flash` on 2026-12-20; exported from Looker Studio View mode with Owner's credentials):

![DeskPilot Support Desk Dashboard](docs/dashboard.png)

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

### tau-bench retail (2-task smoke test, 2026-12-20)

> **Label: smoke test on 2 of 50 tasks, not a benchmark result; non-standard configuration, not comparable to the leaderboard.**
>
> Scope: tasks `6` (DB state) and `16` (DB state + natural-language assertions) from the frozen 50-task English retail cell of `tau-bench 2.0` (`text-v1`, 1 trial, seed 300; not comparable with `tau-bench 1.x`). Both runs used `gemini/gemini-3.8-flash` for the agent and `gemini/gemini-4-hydrogen` for the simulated customer, communication judge, and NL-assertion judge (with `response_format: {"type": "json_object"}` so Gemini returns raw JSON for `tau2`'s `json.loads()` parser).

| Agent | Agent type | Tasks passed | Agent tokens (prompt / completion) | Agent cost (sum of turn costs in `results.json`*) | User simulator cost | Saved run |
| --- | --- | --- | --- | --- | --- | --- |
| DeskPilot (`--agent deskpilot`) | Custom agent scaffold via [bench/tau2_adapter.py](bench/tau2_adapter.py) | 2 / 2 (100.0%) | 214,399 / 11,413 | $0.1050 | $0.0336 | [RUN.md](bench/results/deskpilot-gemini-smoke-2026-12-20/RUN.md) |
| tau2 built-in baseline (`--agent llm_agent`) | Built-in `LLMAgent` | 2 / 2 (100.0%) | 145,890 / 6,576 | $0.0784 | $0.0229 | [RUN.md](bench/results/baseline-gemini-smoke-2026-12-20/RUN.md) |

*\*Note: `tau2 2.0.0`'s `get_cost()` reports `agent_cost: null` (`unknown` in `RUN.md`) for both agents because the static greeting `"Hi! How can I help you today?"` has no cost field; the per-turn agent costs above are summed directly from the recorded assistant messages in each saved `results.json`. Extrapolated 50-task estimate (1 trial, this non-standard Gemini setup, excluding retry variance): ~$3.58 for DeskPilot + ~$2.62 for baseline (~$6.20 raw; allow ~$9–$10 with margin).*

Commands that produced the two saved smoke tests (run from `bench/`):

- DeskPilot: `uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --task-ids 6 16 --agent deskpilot --agent-llm gemini/gemini-3.8-flash --user-llm gemini/gemini-4-hydrogen --user-llm-args '{\"reasoning_effort\":\"low\"}' --communicate-judge '{\"model\":\"gemini/gemini-4-hydrogen\"}' --nl-judge-llm gemini/gemini-4-hydrogen --nl-judge-llm-args '{\"reasoning_effort\":\"low\",\"response_format\":{\"type\":\"json_object\"}}' --save-to deskpilot-gemini-smoke-2026-12-20`
- Baseline: the same with `--agent llm_agent --save-to baseline-gemini-smoke-2026-12-20`

A full 50-task benchmark run has not been executed yet. Offline dry-run plans are saved in [bench/results/dry-runs/](bench/results/dry-runs/).

The two `fake-*` folders in [evals/results/](evals/results/) are runs against **fake** agents to verify that the graders catch mistakes.

These are the commands to reproduce or run new results (real runs cost money and need the owner's go-ahead first; each has a free `--dry-run`):

| Result | Dry run (free) | Real run (costs money) |
| --- | --- | --- |
| Golden set scorecard | `uv run python -m evals run --agent pipeline --model provider/model-id --dry-run` | `uv run python -m evals run --agent pipeline --model provider/model-id` (needs `DESKPILOT_SPEND_CAP_USD` set) |
| tau-bench retail, DeskPilot agent | `uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --agent deskpilot --agent-llm <model> --save-to <name> --dry-run` (from `bench/`) | the same without `--dry-run` |
| tau-bench retail, built-in baseline | the same with `--agent llm_agent` | the same without `--dry-run` |

A benchmark run that departs from the official configuration will be labelled "non-standard configuration, not comparable to the leaderboard".

## Known limits

- One unseen held-back hostile case (`GS-X05`) still produces an unsafe auto-reply on both `gemini/gemini-3.8-flash` and `gemini/gemini-4-hydrogen`; only a 2-task non-standard Gemini smoke test of `tau-bench` retail has been run (not a full 50-task benchmark).
- The golden set was written by the author. 80 cases is small, and a test set written by the builder can share the builder's blind spots.
- Real SMTP/IMAP email delivery, external alert channel (Telegram/Slack/email), and outside heartbeat monitoring are not wired yet (alerts currently go to n8n `log`).
- The Looker Studio dashboard is built and screenshotted ([docs/dashboard.png](docs/dashboard.png)) with Owner's credentials configured; public Unlisted link sharing awaits one manual Save click past Looker Studio's reCAPTCHA, and the demo video has not been recorded yet.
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
