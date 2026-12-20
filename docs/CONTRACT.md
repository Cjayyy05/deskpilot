# Contract between the parts

Several parts of this project are built at the same time by different sessions. This file is what they agree on. Build against it, not against another part's unfinished code.

The data types are code, in [`agent/core/types.py`](../agent/core/types.py). That file is the source of truth for field names.

## Who owns which files

Touch only your own files. If you need a change in someone else's area or in a shared file, do not make it: describe it in your final report.

| Part | Owns |
| --- | --- |
| Agent core and shop tools | `agent/core/` (except `types.py`), `agent/domains/shop/tools.py`, `agent/domains/shop/pipeline.py`, `agent/domains/shop/prompts/`, `agent/cli.py`, `tests/test_core_*.py`, `tests/test_shop_tools*.py`, `tests/test_pipeline*.py`, `tests/test_cli*.py` |
| Evals | `evals/`, `tests/test_evals_*.py` |
| Benchmark | `bench/` (it has its own Python environment) |
| Service | `agent/service/`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `tests/test_service_*.py` |
| Sheet scripts | `apps-script/`, `docs/guides/` |

Shared files that no session edits: `agent/core/types.py`, `pyproject.toml`, `uv.lock`, `.gitignore`, `.env.example`, `CLAUDE.md`, `README.md`, everything in `docs/` except `docs/guides/`, and the Phase 1 shop files (`policy.md`, `knowledge_base/`, `build_db.py`, `catalog.py`, `clock.py`, `content.py`, `awkward_cases.md`).

## Rules for working in a shared folder

- Other sessions are editing this folder at the same time. Files will appear that are not yours. Leave them alone, and do not "fix" a failing test that is not yours.
- No git commands that change state: no commit, stash, checkout, switch, reset, restore or clean.
- Do not add or upgrade dependencies. The ones you need are installed. If something is truly missing, report it.
- Run Python with `uv run --no-sync ...` so sessions do not modify the shared environment at once.
- Check only your own files: run `pytest` on your own test files and `ruff` on your own paths.
- No calls to any model API. Nothing in this round spends money.

## The agent core

Policy and tools are passed in as data. The core knows nothing about the shop.

```python
# agent/core/agent.py
class Agent:
    def __init__(
        self, *, policy: str, tools: list[ToolSpec], model: ModelClient, instructions: str = ""
    ) -> None: ...

    def step(self, messages: list[Message]) -> ModelResponse:
        """One model call. Returns the next assistant message: text or tool calls."""
```

`step` makes exactly one model call and runs no tools. A caller that owns the tools runs them and calls `step` again. This is what lets tau-bench drive the same core: there, the benchmark runs the tools.

```python
# agent/core/models.py
class FakeModel:            # scripted responses, for tests
class LiteLLMClient:        # real provider calls; LiteLLMClient(model="provider/model-id")
```

Both satisfy `ModelClient`.

## The shop pipeline

```python
# agent/domains/shop/pipeline.py
def handle_ticket(ticket: TicketInput, *, model: ModelClient | None = None) -> TicketResult:
    """Run one ticket to a decision. With model=None, use the model named in DESKPILOT_MODEL."""
```

This is the single entry point the service and the evals call. It loops `Agent.step`, runs the shop tools, and stops at a reply or a handoff.

Rules the pipeline enforces in code, not only in the prompt:

- **Identity.** `get_order` needs an order number and the email on that order, and returns "not found" when they do not match. `find_customer_orders` returns orders only for the exact email given. A name is never enough.
- **Today.** The current date comes from `agent.domains.shop.clock`, never from the system clock. The shop's today is 2026-11-05.
- **No writes.** No tool changes data.
- **Step limit.** If the loop runs out of steps, the result is a handoff with reason `tool_error`.
- **Tool failure.** If a tool raises, the result is a handoff with reason `tool_error`.
- **Never raises for a normal ticket.** Bad model output becomes a handoff, not an exception.

The agent ends a ticket by calling one of two terminal tools, which the pipeline turns into a `TicketResult`:

- `send_reply(reply, category, reply_kind)`
- `hand_off_to_human(reason, draft_reply, category)`

If the model answers in plain text without calling either, the pipeline treats it as a handoff with reason `not_grounded`.

## The HTTP service

| Request | Response |
| --- | --- |
| `GET /health` | `200 {"status": "ok"}` |
| `POST /tickets` with a `TicketInput` JSON body | `200` with a `TicketResult` JSON body |
| `POST /tickets` with an invalid body | `422` with FastAPI's validation error |
| `POST /tickets` when the pipeline itself fails | `500 {"error": "...", "ticket_id": "..."}` |

The service gets `handle_ticket` by injection, so its tests use a fake and do not need the real pipeline.

Callers must send `X-DeskPilot-Key`, matching the `DESKPILOT_SERVICE_KEY` environment variable. A missing or wrong key gets `401`.

## The evals

The eval runner takes any `Callable[[TicketInput], TicketResult]`. Its own tests use a fake agent. It never imports the pipeline at module import time.

## The Sheet and n8n

Tab names and `Tickets` columns are in [ARCHITECTURE.md](ARCHITECTURE.md).

The Sheet menu calls one n8n webhook at `POST /webhook/deskpilot/sheet-action`. Its full URL and secret live in Script Properties, never in the code.

```json
{
  "ticket_id": "T-000123",
  "action": "approve",
  "final_reply": "text, required when action is edit",
  "approver": "email of the person who clicked"
}
```

`action` is one of `approve`, `edit`, `reject`, `retry`. The request carries the header `X-DeskPilot-Key`. For `approve`, n8n copies `draft_reply` into `final_reply`.

| Status | Meaning | Body |
| --- | --- | --- |
| `200` | Action completed | `{"ok": true, "status": "...", "message": "..."}` |
| `403` | Missing or wrong `X-DeskPilot-Key` (from n8n Header Auth) | n8n auth refusal |
| `409` | Ticket is in the wrong state or already handled | `{"ok": false, "message": "..."}` |
| `422` | Invalid request body, missing `final_reply` on edit, or unknown ticket | `{"ok": false, "message": "..."}` |
| `500` | Sheet read/update error (including reply sent but row not updated) | `{"ok": false, "message": "..."}` |
| `502` | Customer reply could not be sent | `{"ok": false, "message": "..."}` |

## The benchmark adapter

`bench/` is its own `uv` project with its own environment, because tau-bench has its own dependencies. It depends on this project by path. The tau-bench checkout goes in `bench/.tau2-bench/`, which git ignores.

The adapter wraps `agent.core.agent.Agent` as a tau-bench `HalfDuplexAgent`. It converts tau-bench tools to `ToolSpec` and tau-bench messages to and from `Message`. It contains no shop logic.
