# Architecture

## Overview

```mermaid
flowchart LR
    Customer["Customer<br/>web form, chat, email"]
    N8N["n8n workflows<br/>intake, routing, sending, alerts"]
    Agent["Agent service<br/>Python, FastAPI"]
    LLM["Model provider<br/>via LiteLLM"]
    KB[("Knowledge base<br/>markdown files")]
    Orders[("Orders<br/>SQLite, synthetic")]
    Sheet[("Google Sheet<br/>ticket log, approvals")]
    Human["Human approver<br/>Apps Script menu"]
    Dash["Looker Studio<br/>dashboard"]
    Eval["Eval harness<br/>golden set, tau-bench"]

    Customer --> N8N
    N8N -->|POST ticket| Agent
    Agent --> LLM
    Agent --> KB
    Agent --> Orders
    Agent -->|decision, reply, trace| N8N
    N8N --> Sheet
    N8N -->|auto-reply| Customer
    Sheet --> Human
    Human -->|approve, edit, reject| N8N
    Sheet --> Dash
    Eval --> Agent
```

Three parts, each with one job:

| Part | Job | Does not do |
| --- | --- | --- |
| Agent service (Python) | Decide what to do with one ticket and write the reply | Talk to email, Sheets or customers directly |
| n8n | Move tickets between channels, the agent, the Sheet and people | Make judgement calls about a ticket |
| Google Sheet + Apps Script | Show tickets to humans and collect approvals | Store anything the agent needs to function |

This split is deliberate. The agent's logic lives in code so it can be tested and benchmarked. n8n holds only the plumbing, which is what it is good at.

## The agent core

The core is a loop that takes three inputs and produces one output.

- **Inputs:** a policy (plain text), a list of tools (name, description, parameters), and the conversation so far.
- **Output:** either a tool call, a reply to the customer, or a handoff to a human with a reason.

The policy and the tools are data passed in, not code baked into the core. This matters for two reasons:

1. In the demo, the core gets the fictional shop's policy and the shop's tools.
2. In tau-bench, the core gets the benchmark's own policy and tools. The benchmark is then testing the same loop that runs the demo.

The core must not import anything from n8n, Google or tau-bench. Adapters wrap it.

### Tools in the demo domain

| Tool | Reads or writes | Notes |
| --- | --- | --- |
| `search_knowledge_base` | Reads | Returns matching FAQ and policy passages |
| `get_order` | Reads | Looks up one order by ID, after the customer is identified |
| `find_customer_orders` | Reads | Lists orders for an identified customer |
| `hand_off_to_human` | Ends the turn | Takes a reason code and a draft reply |

Version 1 has no tools that change data. Cancelling an order or changing an address is drafted by the agent and done by a human. Write tools can be added later behind the approval queue.

### Knowledge base

Markdown files in the repo. Start by putting the whole knowledge base in the prompt, because a 20-product shop's policies fit easily. Add search (keyword first, embeddings only if keyword search measurably fails) when the content no longer fits or accuracy drops.

### Handoff rules

The agent hands off, and never replies on its own, when any of these is true:

| Reason code | Trigger |
| --- | --- |
| `refund_or_money` | Refund, chargeback, compensation, or any payment dispute |
| `legal_or_safety` | Legal threat, injury, health or safety issue |
| `privacy_request` | Request to delete, export or change personal data |
| `angry_or_abusive` | Strong complaint, repeated contact, abusive language |
| `asks_for_human` | The customer asks for a person |
| `not_grounded` | The answer is not supported by the knowledge base or a tool result |
| `needs_write_action` | Resolving it requires changing an order or account |
| `tool_error` | A tool failed or returned something unexpected |
| `cannot_identify` | The customer could not be matched to an order after asking once |
| `injection_suspected` | The ticket tries to give the agent instructions |

The rule when unsure is to hand off. A wrong handoff costs a human one minute. A wrong auto-reply costs trust.

In tau-bench the benchmark's policy replaces these rules, since that policy expects the agent to make changes itself after the customer confirms.

### What the service returns for each ticket

```json
{
  "ticket_id": "T-000123",
  "decision": "auto_reply",
  "handoff_reason": null,
  "category": "shipping_status",
  "reply": "text of the reply or draft",
  "tools_used": ["get_order"],
  "model": "provider/model-id",
  "prompt_version": "2026-12-20.1",
  "input_tokens": 1840,
  "output_tokens": 210,
  "cost_usd": 0.0019,
  "latency_ms": 2300,
  "trace_id": "..."
}
```

`decision` is `auto_reply` or `handoff`. The service also writes a full trace (every model call and tool call) to a local log, keyed by `trace_id`, for debugging and evaluation.

## n8n workflows

| Workflow | Trigger | What it does |
| --- | --- | --- |
| Settings | Called by the others | Holds non-secret settings (agent URL, Sheet ID, reply-from address) in one place |
| Send customer reply | Called by Process ticket and Send approved reply | Sends one reply by SMTP email |
| Intake: web form | n8n form | Normalises the submission into a ticket and calls the agent |
| Intake: chat | n8n chat trigger | Same, for a chat conversation |
| Intake: email | Mailbox trigger | Same, for a test mailbox |
| Process ticket | Called by the intake workflows | Calls the agent, writes the Sheet row, sends the auto-reply or queues for approval |
| Send approved reply | Webhook from Apps Script | Sends the approved or edited reply and updates the row |
| Watchdog | Schedule | Checks for failures and silence, sends alerts |
| Weekly report | Schedule | Summarises volume, incidents, and estimated hours saved |
| Error handler | n8n error trigger | Alerts on any failed execution |

Workflow JSON is exported into `n8n/workflows/` and committed, so changes are reviewable.

### Watchdog requirements

These come from failure patterns n8n users report, and each one must be covered:

- A run can finish "successful" after processing zero items. Check outputs, not only status.
- The error handler only fires if it is active, and each workflow must have it set. Check both on a schedule.
- A workflow whose trigger has died produces no executions at all. Alert when an expected run is missing.
- A ticket stuck in `processing` for more than a few minutes is a failure.
- If n8n itself is down, nothing inside it can alert. Send a heartbeat to an outside service that alerts when the heartbeat stops.

## Google Sheet

One spreadsheet with these tabs:

| Tab | Purpose |
| --- | --- |
| `Tickets` | One row per ticket, the operational log |
| `Approvals` | A filtered view of tickets awaiting a human |
| `Daily` | Pivot of tickets per day, category and decision, the dashboard's source |
| `Raw import` | A messy public dataset, as imported |
| `Cleaned` | The same data after the Apps Script cleaning function |

`Tickets` columns: `ticket_id`, `received_at`, `channel`, `customer_ref`, `subject`, `message`, `category`, `decision`, `handoff_reason`, `draft_reply`, `final_reply`, `status`, `approver`, `model`, `prompt_version`, `input_tokens`, `output_tokens`, `cost_usd`, `latency_ms`, `tools_used`, `trace_id`, `sent_at`.

Ticket status moves like this:

```mermaid
stateDiagram-v2
    [*] --> processing
    processing --> auto_replied
    processing --> awaiting_approval
    processing --> failed
    awaiting_approval --> approved_sent
    awaiting_approval --> edited_sent
    awaiting_approval --> rejected
    failed --> processing: retry
```

### Apps Script

A custom menu in the Sheet with three actions:

- **Approve and send:** sends the draft for the selected row as written.
- **Send edited reply:** sends the text the approver typed into `final_reply`.
- **Retry failed ticket:** resubmits the selected row.

Plus one cleaning function for the `Raw import` tab: trims whitespace, fixes dates, removes duplicates, standardises category labels, and writes the result to `Cleaned`.

### Known trade-off

A Google Sheet is not a database. It has request limits and no locking. That is acceptable at demo volume, and it is what the people this project is aimed at actually use. State the limit in the README instead of hiding it.

## Dashboard

Looker Studio, reading the `Daily` and `Tickets` tabs. One page:

- tickets per day
- share resolved automatically
- handoff reasons, ranked
- top ticket categories
- median reply time
- cost per ticket
- a "last updated" timestamp

Looker Studio reports are built by hand in its web editor, so the repo holds a build guide and screenshots, not code.

## Repository layout

```text
agent/            Agent core, tools, policy loader, FastAPI service
  core/           The loop. No imports from n8n, Google or tau-bench
  domains/shop/   Demo policy, knowledge base, synthetic orders
  service/        HTTP API
bench/            tau-bench adapter and run configs
evals/            Golden set, graders, scorecard generator
tests/            Unit tests, run offline with a fake model
n8n/workflows/    Exported workflow JSON
apps-script/      Sheet menu and cleaning function
docs/             These documents, guides, screenshots
docker-compose.yml
```

## Technology choices

| Choice | Reason |
| --- | --- |
| Python 3.13 for the agent | tau-bench requires Python 3.12 or 3.13, and its agent interface is a Python class |
| uv for packaging | tau-bench uses it, and it installs the right Python version |
| LiteLLM for model calls | tau-bench already uses it, so one library covers every provider |
| FastAPI | Small, typed, easy for n8n to call |
| n8n self-hosted in Docker | Free, has an API, and the author already knows Docker |
| SQLite for synthetic orders | No server to run |

## Facts checked on 2026-12-20

These were read from the source on that date. Check them again before relying on them, because all of these tools change quickly.

| Fact | Source |
| --- | --- |
| tau-bench is at version 2.0, MIT licensed, and needs Python `>=3.12, <3.14` | tau2-bench README |
| A text agent subclasses `HalfDuplexAgent` and implements `get_init_state` and `generate_next_message`; its constructor takes `tools` and `domain_policy` | `src/tau2/agent/README.md` |
| Runnable agent examples are in `examples/agents/` | Same |
| Domains include `retail`; the English text benchmark has 50 retail tasks | tau2-bench README |
| A two-task smoke test is `tau2 run --domain retail --num-tasks 2 ...`, and `--dry-run` prints the plan without spending anything | Same |
| The official configuration uses OpenAI models for the simulated customer and the judges, so it needs an `OPENAI_API_KEY` | `docs/running-the-benchmark.md` |
| tau-bench 2.0 scores are not comparable with the 1.x leaderboard | tau2-bench README |
| The latest stable n8n release is 3.6.8 (published 2026-12-18); 3.7.4 is a beta. Rechecked 2026-12-20 in Phase 0, and `docker-compose.yml` pins `n8nio/n8n:3.6.8` | n8n GitHub releases API; Docker Hub tag `n8nio/n8n:3.6.8`; `n8n --version` in the running container printed 3.6.8 |
| n8n's Docker image is `docker.io/n8nio/n8n`, it serves on port 5678, and it keeps its data in `/home/node/.n8n`. Checked 2026-12-20 | n8n docs "Install with Docker" and "Install using Docker Compose"; `docker/get-n8n-compose.yml` in the n8n repo |
| `N8N_RUNNERS_ENABLED` is deprecated from n8n 2.0 and no longer needs setting. n8n's own "Install with Docker" page is marked outdated and points to a Compose setup that also runs the n8n Assistant sandbox, which this project leaves out. Checked 2026-12-20 | Same n8n docs pages |
| On first start, n8n 3.6.8 opens a "Set up owner account" screen at `/setup`, not a login screen. Checked 2026-12-20 | Phase 0 run: `/rest/settings` returned `showSetupOnFirstLoad: true` |
| uv 0.14.0 installs with `winget install --id=astral-sh.uv -e` and downloads CPython 3.13.18 for this project. Checked 2026-12-20 | Phase 0 install |
| The n8n API is available on all self-hosted editions and uses an `X-N8N-API-KEY` header | n8n docs |
| In n8n 3.6.8, `$vars` is Business/Enterprise only and `$env` is blocked in workflows by default (`N8N_BLOCK_ENV_ACCESS_IN_NODE=true`), so non-secret settings live in Settings nodes and secrets live in credentials | n8n docs; [n8n/README.md](../n8n/README.md) |
| Publish/unpublish replaces active/inactive (`n8n publish:workflow`), sub-workflows must be published before callers, CLI import binds `id: null` credentials by name, and Google Sheets 4.7 "Get Row(s)" returns all matches unless `returnFirstMatch` is enabled | n8n 3.6.8 image source and scratch tests; [n8n/README.md](../n8n/README.md), [n8n/RELIABILITY.md](../n8n/RELIABILITY.md) |
| `N8N_WEBHOOK_URL` is the current environment variable for a public n8n base URL (`WEBHOOK_URL` was deprecated in n8n 2.35.0) | n8n docs |
| DeepSeek model names are `deepseek-flash` and `deepseek-v4-pro`, base URL `https://api.deepseek.com`, both support tool calls | DeepSeek pricing page |
| Google's official model list includes `gemini-3.8-flash` (thinking: `low`/`medium`/`high`) and `gemini-4-hydrogen` (thinking: `low`/`medium`/`high`/`xhigh`), both with function calling | Gemini API docs (`models/gemini-3.8-flash.md`, `models/gemini-4-hydrogen.md`) |
| LiteLLM 1.114.2's bundled price table includes `deepseek/deepseek-flash`, `deepseek/deepseek-v4-pro`, `gemini/gemini-3.8-flash`, `gemini/gemini-4-hydrogen`, `openai/gpt-5.5`, and `gpt-5.4-mini-2026-03-17`, all with function calling enabled | Installed `litellm/model_prices_and_context_window_backup.json` |
| Live `LiteLLMClient` calls verified on `gemini/gemini-3.8-flash` and `gemini/gemini-4-hydrogen` (tool calling, Gemini thought-signature preservation, cost tracking, and `tenacity==9.2.1` retries) | Live CLI, Docker `POST /tickets`, and 80-case eval runs (`evals/results/`) |
| Live n8n 3.6.8 verification: Form Trigger 2.8 (`ignoreBots: true` answers 200 to browser UAs and 401 to bot UAs), Chat Trigger 1.5 (`responseMode: lastNode` works without an AI Agent node), Google Sheets 4.7 OAuth2 append/read/update, Webhook 2.3 Header Auth (`403` on wrong key), and Error Trigger → `DeskPilot - Send alert` firing on production workflow failure | Live local n8n 3.6.8 + Google Sheet E2E runs on 2026-12-20 |
| Public support dataset licences checked: `bitext/Bitext-customer-support-llm-chatbot-training-dataset` (`CDLA-Sharing-1.0`) and `Tobi-Bueck/customer-support-tickets` (`CC BY-NC 4.0`) | [docs/guides/cleaning-raw-import.md](guides/cleaning-raw-import.md) |

## Not yet verified

- Live provider calls through `LiteLLMClient` for DeepSeek and OpenAI models (pricing and strings are verified in LiteLLM 1.114.2, and Gemini models are verified live).
- What a full 50-task retail run costs. tau-bench's own docs list this as unknown.
