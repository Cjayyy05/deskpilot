# Integration notes

Offline tests of the parts against each other. No model API was called. Held-back cases were not opened (the eval test loads `TUNING_PATH` only).

| Step | Status | Test file |
| --- | --- | --- |
| 1. Service + real pipeline | done, 4 tests pass | `tests/test_integration_service_pipeline.py` |
| 2. Evals + real pipeline | done, 2 tests pass | `tests/test_integration_evals_pipeline.py` |
| 3. Demo replay + real service | done, 2 tests pass | `tests/test_integration_replay_service.py` |
| 4. Settings names | done (by reading code) | below |
| 5. Full suites | done | |

## Step 1: service + real pipeline

`create_app(partial(handle_ticket, model=FakeModel(...)), service_key=...)` works. Auto-reply (LK-10061, Sarah Lindqvist), handoff (LK-10184 late Express refund) and wrong-email lookup all return valid `TicketResult` JSON; the real tools read the real `shop.sqlite`. Missing key gives 401 before the pipeline runs. **No mismatch.**

Observations (not contract breaks):
- `hand_off_to_human` with an empty `draft_reply` is not accepted as terminal: the pipeline asks the model again (a FakeModel with 2 items ran out on call 3). If an empty draft is meant to be allowed for handoffs, `agent/domains/shop/pipeline.py` and the tool schema disagree with that; the contract does not say.
- A model-call exception (for example `ScriptExhausted`, or a real provider error) is not turned into a handoff by `pipeline.py:252` (`self.agent.step(...)` is not wrapped); it propagates. The service turns it into a 500, the eval runner into an `ERROR` case. CONTRACT says "bad model output becomes a handoff"; a failed model *call* is not covered either way. Worth deciding.

## Step 2: evals + real pipeline

`run_golden_set(agent, cases, spend_cap_usd=1.0)` with the real pipeline + FakeModel: 4 tuning cases run, all graded, `write_scorecard` writes `scorecard.md` and `scorecard.json`. **No type mismatch.**

What `--agent pipeline` needs (`evals/cli.py:54-125`, `evals/runner.py:169`):
- `DESKPILOT_SPEND_CAP_USD` (refuses without it, `cli.py:91`). Name agrees with `.env.example` and `runner.py:30`.
- A model: `--model` or `DESKPILOT_MODEL`. Name agrees with `.env.example`, `pipeline.py:69`, `service/main.py:39`.

Mismatches / gaps:
1. **No early check for the model.** `cli.py` checks the spend cap but not that `--model` or `DESKPILOT_MODEL` is set. Without either, every case fails with `ConfigurationError` from `pipeline.py:127-132` and a scorecard full of `ERROR` rows is still written (test `test_pipeline_without_model_setting_errors_per_case` shows it). The service, by contrast, checks `DESKPILOT_MODEL` up front (`service/main.py:39`).
2. **Cost unknown stops the run after one ticket.** `runner.py:153` stops once any result has `cost_usd=None` while a cap is set. `LiteLLMClient` returns `cost=None` when LiteLLM has no price for the model (`models.py:265 _response_cost`). For a new or unpriced model, a capped real run stops after the first ticket. Not tested live (no API key); flagging the interaction.
3. **`.env` location differs.** `pipeline.py:126` loads `PROJECT_ROOT/.env`; `evals/cli.py:72`, `service/main.py:52` and `demo/replay.py:213` call `load_dotenv()` with no path (searches from the current folder). Same result when run from the project folder; different from elsewhere.

## Step 3: demo replay + real service

`demo.replay.main` sent 3 generated tickets from `demo/output/tickets.jsonl` to `create_app(...)` with the real pipeline (httpx.Client swapped for FastAPI's TestClient). Body is `TicketInput.model_dump(mode="json")`, header `X-DeskPilot-Key` (`replay.py:277`) matches `KEY_HEADER` in `service/app.py:23`. All 3 accepted, same ticket IDs, results file written. A wrong key does not get through. **No mismatch.**

## Step 4: settings names

Read from code (`os.environ` / `getenv` across `agent/`, `evals/`, `demo/`, `bench/*.py`) against `.env.example`:

| Variable | Read by | In `.env.example` |
| --- | --- | --- |
| `DESKPILOT_MODEL` | `pipeline.py:69,127`, `service/main.py:39`, `evals/runner.py:182` | yes |
| `DESKPILOT_SPEND_CAP_USD` | `evals/runner.py:30`, `evals/cli.py:91` | yes |
| `DESKPILOT_SERVICE_KEY` | `service/main.py:58`, `demo/replay.py:216` | yes |
| `DESKPILOT_SHOP_DB` | `pipeline.py:70,138` | **no: read but undocumented** |
| `DESKPILOT_TRACE_DIR` | `agent/core/tracing.py:29,33` | **no: read but undocumented** |
| `DESKPILOT_SERVICE_URL` | `demo/replay.py:215` | **no: read but undocumented** |
| `DESKPILOT_TAU2_NL_JUDGE_LLM`, `..._ARGS` | `bench/run_tau2.py:38-39` | **no: read but undocumented** |
| `DEEPSEEK_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY` | LiteLLM itself (not our code) | yes |
| `GENERIC_TIMEZONE`, `TZ` | `docker-compose.yml` | yes |
| `N8N_BASE_URL`, `N8N_API_KEY` | nothing in Python yet (Phase 5 scripts) | **documented but unread** (expected for now) |

No variable is named differently in two places.

## Step 5: full suites (2026-12-20)

- Python: `uv run --no-sync pytest -q` → **463 passed, 0 failed** (2 Starlette warnings from my replay test passing `timeout=` to TestClient; harmless).
- Node: `npm test` in `apps-script/` → **88 passed, 0 failed**.
- `ruff check` and `ruff format` pass on `tests/test_integration_*.py`.

Steps not reached: none.
