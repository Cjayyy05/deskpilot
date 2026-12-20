# DeskPilot

DeskPilot is an AI support desk for a small online shop. An agent reads each customer message, answers routine questions itself, and hands anything risky (refunds, angry customers, unclear cases) to a person, who approves or edits the draft reply in a Google Sheet. Every ticket is logged, and the agent is measured with a fixed test set and, later, a public benchmark.

The shop is fictional: **Larkspoke Goods**. All customers, orders and tickets are synthetic.

> **Status: built and tested offline, not yet run for real.** No real AI model has been called yet. There are no accuracy numbers, no benchmark score and no cost figures. Nothing has run in a real Google Sheet or a logged-in n8n. The table below says exactly what has been checked and how.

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
| Agent core, tools, prompt, pipeline | [agent/](agent/) | Yes | Offline unit tests with a fake model | Behaviour with any real model |
| Agent HTTP service and Docker image | [agent/service/](agent/service/), [Dockerfile](Dockerfile) | Yes | Offline tests; n8n's tests called the image with no model reachable (error paths only) | A successful answer from a real model through the service |
| Golden set, graders, scorecard | [evals/](evals/) | Yes | Offline tests; run against fake agents (a perfect one and an unsafe one) to check the graders catch mistakes | A run against the real agent; the model-as-judge has never been run |
| Google Sheet scripts (setup, approval menu, cleaning) | [apps-script/](apps-script/) | Yes | Node tests with fakes of the Google services | Never run in a real Google Sheet |
| Guides for non-coders (Sheet, approvals, workflows, dashboard) | [docs/guides/](docs/guides/README.md) | Written | Not clicked through | Every step in a real Google account |
| n8n ticket workflows (intake, process, send approved reply) | [n8n/workflows/tickets/](n8n/workflows/tickets/) | Written, never run for real | Imported into a scratch n8n 3.6.8 and run with the Sheet, email and some agent answers replaced by stubs. Details in [n8n/README.md](n8n/README.md) | Real Google Sheets, real mailbox, published form and chat pages, credentials |
| n8n reliability workflows (error handler, watchdog, weekly report, alert) | [n8n/workflows/reliability/](n8n/workflows/reliability/) | Written, never run for real | Imported into a scratch n8n 3.6.8; the error handler fired on a simulated failure; 28 offline checks of the watchdog and report logic. Details in [n8n/RELIABILITY.md](n8n/RELIABILITY.md) | Reading n8n's run history and the Sheet, any alert channel, the outside heartbeat |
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

**There are no results yet.** No real model has been run against the golden set or the benchmark, so there is no accuracy, no handoff rate, no benchmark score and no cost per ticket. Any number added here later will name the command, the model and version, the date and the configuration behind it, and will link to the generated file.

The two folders in [evals/results/](evals/results/) are runs against **fake** agents. They check that the scorecard works. They say nothing about the real agent.

These are the commands that will produce results. The real runs cost money and need the owner's go-ahead first; each has a dry run that calls nothing.

| Result | Dry run (free) | Real run (costs money) |
| --- | --- | --- |
| Golden set scorecard | `uv run python -m evals run --agent pipeline --model provider/model-id --dry-run` | `uv run python -m evals run --agent pipeline --model provider/model-id` (needs `DESKPILOT_SPEND_CAP_USD` set) |
| tau-bench retail, DeskPilot agent | `uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --agent deskpilot --agent-llm <model> --save-to <name> --dry-run` (from `bench/`) | the same without `--dry-run` |
| tau-bench retail, built-in baseline | the same with `--agent llm_agent` | the same without `--dry-run` |

A benchmark run that departs from the official configuration will be labelled "non-standard configuration, not comparable to the leaderboard".

## Known limits

- No real model has been called. How well the agent answers, how often it hands off, and what it costs are all unknown.
- The golden set was written by the author. 80 cases is small, and a test set written by the builder can share the builder's blind spots.
- Nothing has run in a real Google Sheet, a real mailbox, or a logged-in n8n with credentials.
- The n8n workflows and the benchmark adapter are still being written.
- The dashboard does not exist yet.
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
