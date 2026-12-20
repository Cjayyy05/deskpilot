# Benchmark: DeskPilot on tau-bench retail

This folder runs the DeskPilot agent core on the tau-bench retail benchmark, next to tau-bench's own built-in agent as a baseline. It has its own Python environment, because tau-bench has its own dependencies.

| File | What it is |
| --- | --- |
| `tau2_adapter.py` | Wraps the agent core (`agent.core.agent.Agent`) as a tau-bench text agent. Converts tools and messages. No shop logic. |
| `run_tau2.py` | The `tau2` command with the DeskPilot agent added as `--agent deskpilot`. Use it for every run, baseline included. |
| `tau2_results.py` | Summarises a run, estimates the cost of a full run, and saves a run into `results/` with its command and label. |
| `record_dry_runs.ps1` | Re-records the dry-run output of the commands below into `results/dry-runs/`. |
| `tests/` | Offline tests. They use a fake model and cost nothing. |
| `.tau2-bench/` | The tau-bench checkout. Ignored by git. |
| `results/` | Saved runs. Committed. |

All commands below are for **Windows PowerShell** (the normal `powershell`), run from this `bench` folder. JSON arguments are written as `'{\"key\":\"value\"}'`, because Windows PowerShell 5.1 removes plain double quotes before Python sees them. In PowerShell 7 or Git Bash, write `'{"key":"value"}'` instead.

## Pinned versions

| What | Version | Where it is set |
| --- | --- | --- |
| tau-bench | tag `v2.0.0`, commit `989d3285ae669e49503324bdb9981bf14fccedeb` (2026-10-19) | the clone command below |
| Python | 3.13 | `.python-version`, `pyproject.toml` |
| LiteLLM | 1.114.2 | `uv.lock`, forced by `override-dependencies` in `pyproject.toml` |

## Set up from scratch

1. Get tau-bench at the pinned tag. `core.autocrlf=false` matters on Windows (see "Windows problems" below).

   ```powershell
   git clone --branch v2.0.0 --depth 1 --config core.autocrlf=false https://github.com/sierra-research/tau2-bench.git .tau2-bench
   ```

   ```powershell
   git -C .tau2-bench rev-parse HEAD
   ```

   The second command must print `989d3285ae669e49503324bdb9981bf14fccedeb`.

2. Install this folder's environment. It goes in `bench\.venv` and does not touch the root project's environment.

   ```powershell
   uv sync
   ```

3. Check it works. This runs the offline tests (about four minutes on Windows; add `-m "not slow"` to skip the three slowest).

   ```powershell
   uv run --no-sync pytest
   ```

   ```powershell
   uv run --no-sync ruff check .
   ```

   ```powershell
   uv run --no-sync ruff format --check .
   ```

## How the adapter is plugged in

tau-bench 2.0 has no plugin system. `tau2 run --agent NAME` only accepts names already in its registry when the command line is parsed. Official benchmark runs (`--benchmark text`) also run every conversation in a separate worker process, started as `python -m tau2.runner.worker`, which would not know about an agent registered elsewhere.

`run_tau2.py` deals with both. Before handing over to tau-bench's own command line, it:

1. registers `deskpilot` with `registry.register_agent_factory(create_deskpilot_agent, "deskpilot")`, the method tau-bench's agent guide describes;
2. makes tau-bench start its workers as `python run_tau2.py worker ...`, so they register the agent too;
3. restarts itself in Python's UTF-8 mode on Windows;
4. loads API keys from the repo-root `.env` (variables already set in the shell win);
5. if asked with `--nl-judge-llm`, swaps the natural-language assertion judge (budget runs only).

Everything else is tau-bench's own `tau2` command, unchanged. `--agent llm_agent` (the baseline) behaves exactly as with plain `tau2`.

Inside, for each turn, the adapter converts tau-bench's customer message or tool results into DeskPilot `Message`s, calls `Agent.step` once, and converts the reply back. tau-bench runs the tools and keeps the database. The agent gets tau-bench's policy and tools, and the same instruction text tau-bench's built-in agent uses, so the comparison isolates the agent core.

## The two configurations

Both run the official task set: the 50 frozen English retail tasks (`retail_50`, one cell of tau-bench's `text-v1` benchmark), seed 300, one trial, `--benchmark text --language en --domain retail`.

| Part | Official | Budget |
| --- | --- | --- |
| Agent | your choice, the same for baseline and DeskPilot | same |
| Simulated customer | `openai/gpt-5.5`, `reasoning_effort: low` (tau-bench's default) | `--user-llm gemini/gemini-3.8-flash --user-llm-args '{\"reasoning_effort\":\"low\"}'` |
| Communication judge | `gpt-5.5`, `reasoning_effort: low` (default) | `--communicate-judge '{\"model\":\"gemini/gemini-3.8-flash\"}'` |
| NL-assertion judge | `gpt-5.4-mini-2026-03-17`, `reasoning_effort: low` (hard-coded in tau-bench) | `--nl-judge-llm gemini/gemini-3.8-flash` (a `run_tau2.py` option; tau-bench has no flag for it) |

Notes:

- In retail, a task's reward comes from the final database state and, for 16 of the 50 tasks, natural-language assertions checked by the NL-assertion judge. The communication judge is configured but not used by any retail task. The budget configuration overrides it anyway, so no OpenAI model is involved at all.
- If you change `--user-llm` without `--user-llm-args`, tau-bench drops `reasoning_effort: low` and uses `temperature: 0`. Always pass both.
- Use a judge model that is different from the agent model. The commands below use DeepSeek for the agent and Gemini for the customer and judges. If the agent is a Gemini model, use `deepseek/deepseek-flash` for the customer and judges instead.

### Model strings

These are LiteLLM model strings: `provider/model`. They are listed in the price table of the installed LiteLLM 1.114.2 (`litellm/model_prices_and_context_window_backup.json`), with tool calling supported, checked 2026-12-20.

| Model | LiteLLM string | API key variable |
| --- | --- | --- |
| DeepSeek Flash | `deepseek/deepseek-flash` | `DEEPSEEK_API_KEY` |
| DeepSeek V4 Pro | `deepseek/deepseek-v4-pro` | `DEEPSEEK_API_KEY` |
| Gemini 3.8 Flash | `gemini/gemini-3.8-flash` | `GEMINI_API_KEY` (LiteLLM reads `GOOGLE_API_KEY` first if both are set) |
| GPT-5.5 (official customer) | `openai/gpt-5.5` | `OPENAI_API_KEY` |
| GPT-5.4 mini (official NL judge) | `gpt-5.4-mini-2026-03-17` | `OPENAI_API_KEY` |

`--agent deskpilot` needs the `provider/` prefix (the core's `LiteLLMClient` insists on it). tau-bench's built-in agent accepts both forms.

### API keys

Put them in the repo-root `.env` (copy `.env.example`). Never commit it.

| Run | Keys needed |
| --- | --- |
| Dry run | none |
| Official, agent on DeepSeek | `OPENAI_API_KEY`, `DEEPSEEK_API_KEY` |
| Budget, agent on DeepSeek | `DEEPSEEK_API_KEY`, `GEMINI_API_KEY` |
| Offline tests | none |

## Commands

Every run follows the same four steps, as in `docs/EVALUATION.md`: dry run, two-task smoke test, cost estimate, then the full run **only after the owner agrees to the cost**.

`--save-to` names a folder under `.tau2-bench\data\simulations\`. tau-bench resumes a run when the folder exists, so use a new name for every new run; the date in the name helps. The names below are examples.

The agent model in these commands is `deepseek/deepseek-flash`. To compare another model, change `--agent-llm` in both the baseline and the DeskPilot command.

### 1. Dry run (free, nothing written)

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --agent llm_agent --agent-llm deepseek/deepseek-flash --save-to baseline-official-dsflash-2026-12-20 --dry-run
```

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --agent deskpilot --agent-llm deepseek/deepseek-flash --save-to deskpilot-official-dsflash-2026-12-20 --dry-run
```

Add `--json` to see the full resolved plan: every model, argument and task. Add the budget flags (below) to check a budget run. The recorded output of each dry run is in `results/dry-runs/`.

### 2. Smoke test: 2 tasks (costs money)

Official configuration:

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --num-tasks 2 --agent llm_agent --agent-llm deepseek/deepseek-flash --save-to baseline-official-dsflash-smoke-2026-12-20
```

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --num-tasks 2 --agent deskpilot --agent-llm deepseek/deepseek-flash --save-to deskpilot-official-dsflash-smoke-2026-12-20
```

Budget configuration:

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --num-tasks 2 --agent llm_agent --agent-llm deepseek/deepseek-flash --user-llm gemini/gemini-3.8-flash --user-llm-args '{\"reasoning_effort\":\"low\"}' --communicate-judge '{\"model\":\"gemini/gemini-3.8-flash\"}' --nl-judge-llm gemini/gemini-3.8-flash --save-to baseline-budget-dsflash-smoke-2026-12-20
```

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --num-tasks 2 --agent deskpilot --agent-llm deepseek/deepseek-flash --user-llm gemini/gemini-3.8-flash --user-llm-args '{\"reasoning_effort\":\"low\"}' --communicate-judge '{\"model\":\"gemini/gemini-3.8-flash\"}' --nl-judge-llm gemini/gemini-3.8-flash --save-to deskpilot-budget-dsflash-smoke-2026-12-20
```

`--num-tasks 2` runs the first two frozen tasks, `6` and `8`. Neither has NL assertions, so the smoke test never calls the NL-assertion judge. To test that path as well, replace `--num-tasks 2` with `--task-ids 6 16` (task 16 has NL assertions).

### 3. Estimate the cost of a full run

```powershell
uv run --no-sync python tau2_results.py summary .tau2-bench\data\simulations\deskpilot-official-dsflash-smoke-2026-12-20
```

It prints the pass rate, tokens and cost of the smoke test, then an estimate for 50 tasks:

- **Agent and customer:** the mean cost per conversation in the smoke test, times 50. tau-bench records these costs in `results.json`, priced by LiteLLM.
- **NL-assertion judge:** tau-bench does not record judge cost. The script estimates it as one call for each of the 16 tasks with assertions, each about the size of one full conversation, priced by LiteLLM. Add `--nl-judge-llm gemini/gemini-3.8-flash` for a budget run.
- Two tasks are a small sample, and conversation length varies a lot between tasks. Allow a margin (for example, half as much again) when asking for approval. `--trials N` scales the estimate for more trials.

Run the summary for both the baseline and the DeskPilot smoke tests: a full comparison costs both.

### 4. Full run: 50 tasks (costs money; needs the owner's go-ahead)

Remove `--num-tasks 2` and use new `--save-to` names.

Official configuration:

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --agent llm_agent --agent-llm deepseek/deepseek-flash --save-to baseline-official-dsflash-2026-12-20
```

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --agent deskpilot --agent-llm deepseek/deepseek-flash --save-to deskpilot-official-dsflash-2026-12-20
```

Budget configuration:

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --agent llm_agent --agent-llm deepseek/deepseek-flash --user-llm gemini/gemini-3.8-flash --user-llm-args '{\"reasoning_effort\":\"low\"}' --communicate-judge '{\"model\":\"gemini/gemini-3.8-flash\"}' --nl-judge-llm gemini/gemini-3.8-flash --save-to baseline-budget-dsflash-2026-12-20
```

```powershell
uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail --agent deskpilot --agent-llm deepseek/deepseek-flash --user-llm gemini/gemini-3.8-flash --user-llm-args '{\"reasoning_effort\":\"low\"}' --communicate-judge '{\"model\":\"gemini/gemini-3.8-flash\"}' --nl-judge-llm gemini/gemini-3.8-flash --save-to deskpilot-budget-dsflash-2026-12-20
```

If a run stops part way, run the same command again: it resumes, keeps finished conversations, and retries failed ones. To look through a run, use `uv run --no-sync python run_tau2.py view --file .tau2-bench\data\simulations\<name>`.

## Where results go, and saving them here

tau-bench writes inside its own folder:

```
.tau2-bench\data\simulations\<save-to>\
    benchmark-frame.json    the frozen task frame the run is scored against
    benchmark-plan.json     the tasks requested
    execution.json          workers and concurrency
    en-retail\results.json  every conversation, its reward, and its cost
```

That folder is ignored by git. Copy each run you want to keep into `results\` with the command that produced it:

1. Paste the exact run command, as you typed it, into a new text file `command.txt` in this folder. (A file avoids a second layer of PowerShell quoting.)
2. Run:

   ```powershell
   uv run --no-sync python tau2_results.py save .tau2-bench\data\simulations\deskpilot-official-dsflash-2026-12-20 --name deskpilot-official-dsflash-2026-12-20 --command-file command.txt
   ```

This creates `results\<name>\` with:

- `tau2-output\`: the whole tau-bench folder, unchanged;
- `run-info.json`: command, date, agent and customer models, judges, seed, trials, tau-bench version and commit, LiteLLM version, DeskPilot commit, the label, and the summary;
- `RUN.md`: the same, for reading. Generated: do not edit by hand.

It refuses to overwrite an existing folder. Any number quoted in the project README must come from one of these files.

## How to label results

`tau2_results.py save` picks the label from what tau-bench recorded, not from the folder name.

| Kind | When | Label |
| --- | --- | --- |
| Official | `--benchmark text`, tau-bench's default customer and judges, all 50 tasks | "tau-bench 2.0 retail, official configuration" |
| Budget | anything else: a different customer model or arguments, a different judge, `--nl-judge-llm`, or a run without `--benchmark text` | "non-standard configuration, not comparable to the leaderboard" |
| Smoke test | fewer than 50 tasks | "smoke test on N of 50 tasks, not a benchmark result", followed by one of the above |

Whatever the kind, also say:

- **which agent:** the built-in `LLMAgent` (baseline) or the DeskPilot core through this adapter. The adapter counts as a custom agent scaffold, so a leaderboard submission of it would be of type "custom";
- **the scope:** English retail is one cell of tau-bench's 18-cell `text-v1` benchmark (6 languages x 3 domains). tau-bench calls a score on part of the frame a "requested-scope" score, not an official `text-v1` score. tau-bench 2.0 has no text leaderboard tab yet;
- **the number of trials** (1 here), the agent model, the full command, and that 2.0 scores are not comparable with 1.x.

## Windows problems and workarounds

| Problem | Symptom | Workaround |
| --- | --- | --- |
| tau-bench imports `audioop`, which Python 3.13 removed. tau-bench's own checkout pins Python 3.12, so it never meets this. | `ModuleNotFoundError: No module named 'audioop'` on any `tau2` command | `audioop-lts` (the standard backport) is a dependency here, for Python 3.13 only. |
| Git for Windows converts line endings (`core.autocrlf=true`). tau-bench checks SHA-256 pins of its frozen task files. | `ValueError: Frozen subset digest changed for airline_50` | Clone with `--config core.autocrlf=false`, as above. |
| tau-bench reads its data files with the default encoding, which is cp1252 on Windows. | `UnicodeDecodeError: 'charmap' codec can't decode byte 0x8f` | `run_tau2.py` restarts itself with `PYTHONUTF8=1`. For plain `tau2`, set `$env:PYTHONUTF8 = "1"` first. |
| Windows PowerShell 5.1 removes double quotes inside arguments to programs. | `'{"reasoning_effort":"low"}'` arrives as `{reasoning_effort:low}` and tau-bench fails to parse it | Write `'{\"reasoning_effort\":\"low\"}'`. |
| A fresh Python process that imports tau-bench takes 30 to 60 seconds here. | slow dry runs and slow tests | None needed; it is start-up time, not a hang. |

## Known differences from a plain tau2 install

- **LiteLLM 1.114.2 instead of tau-bench's `>=1.80.15,<1.82.7`.** The agent core and tau-bench share one process, so they must share one LiteLLM. The core is built and tested on the root project's 1.114.2, and the model strings above were checked in 1.114.2's price table. tau-bench's own offline tests for its LLM calls, costs, agent, orchestrator, evaluator and user simulator pass on 1.114.2: see `results/tau2-own-tests-with-litellm-1.114.2.txt`. This is an infrastructure difference: models, prompts, tasks and scoring are tau-bench's.
- **`audioop-lts`** is added for Python 3.13, as above.
- **The root project is not installed as a package.** It has no build system, so `pyproject.toml` here installs only its dependencies (`package = false`), and `run_tau2.py` and pytest put the repo root on the Python path.

## Verified live vs. not yet tested

Verified live on 2026-12-20 via 2-task non-standard Gemini smoke tests (`--task-ids 6 16`, saved in [results/deskpilot-gemini-smoke-2026-12-20/RUN.md](results/deskpilot-gemini-smoke-2026-12-20/RUN.md) and [results/baseline-gemini-smoke-2026-12-20/RUN.md](results/baseline-gemini-smoke-2026-12-20/RUN.md)):

- Real model calls through `bench/tau2_adapter.py` (`LiteLLMClient` against `gemini/gemini-3.8-flash` inside tau-bench), including multi-step tool calling and Gemini thought-signature preservation.
- tau-bench worker processes launching through `run_tau2.py worker` and building `--agent deskpilot` for real (2/2 tasks passed, 0 infrastructure errors).
- Budget overrides inside worker processes (`gemini/gemini-4-hydrogen` customer simulator and NL-assertion judge).
- **Quirk 1 (Gemini NL-assertion judge):** `tau2`'s `NLAssertionsEvaluator` calls `json.loads(assistant_message.content)` directly, so Gemini models wrap JSON in markdown fences and fail unless passed `--nl-judge-llm-args '{\"reasoning_effort\":\"low\",\"response_format\":{\"type\":\"json_object\"}}'`.
- **Quirk 2 (`tau2` `agent_cost` summary):** `tau2 2.0.0`'s `get_cost()` returns `None` (`unknown` in `RUN.md`) for both `deskpilot` and `llm_agent` because the static initial greeting `"Hi! How can I help you today?"` has `cost=None`. Individual assistant turn costs are still recorded inside `results.json`.

Not yet tested:

- A full 50-task retail benchmark run (needs owner budget sign-off; ~$6.20 estimated raw cost for both agents on the non-standard Gemini config).
- Live calls against DeepSeek (`DEEPSEEK_API_KEY`) or the official OpenAI customer/judge configuration (`OPENAI_API_KEY`).
