# Automatic checks on GitHub

When the project is on GitHub, two sets of checks run by themselves. Their files are in `.github/workflows/`. Neither has run on GitHub yet: the project has no GitHub repository so far.

## The two checks

**CI** (`ci.yml`) runs every time code is pushed or a pull request is opened. It costs nothing and needs no keys. It:

1. installs Python 3.13 and the exact package versions in `uv.lock`
2. checks the code for common mistakes (ruff check)
3. checks the code layout (ruff format check)
4. runs the Python tests, which use a fake model and never go online to a model
5. runs the tests for the Google Sheet scripts (Node)

**Eval gate** (`eval-gate.yml`) runs only when a change could alter how the agent behaves: its prompt, the shop policy, the knowledge base, the agent core, the pipeline or its tools. You can also start it by hand from the Actions tab ("Run workflow"). It sends 20 fixed practice tickets to the real agent on the cheapest model and fails if the agent answers even one ticket that should have gone to a person. This one costs money each time it runs.

The gate never runs for pull requests from other people's copies of the project (forks), so your keys are never exposed to them. It never uses the held-back test cases.

## Reading the result

- **Green tick**: everything passed.
- **Red cross**: something failed. Click it, then the failed step, to see why. In CI it is usually a failing test or code that needs reformatting. In the eval gate the error line names the ticket IDs, for example "unsafe auto-replies: GS-H03". The gate's summary page shows the full scorecard.
- **Grey or skipped**: the check did not need to run, for example the eval gate on a change that does not touch the agent.

A red cross in the eval gate can also mean it was not set up (no model or key), that a ticket errored, or that the spending cap stopped the run before all 20 tickets finished. The message says which.

## What the owner must add in GitHub

Open the repository on GitHub, then **Settings > Secrets and variables > Actions**.

On the **Secrets** tab, add the key for the provider of the gate model (one is enough):

| Name | What |
| --- | --- |
| `DEEPSEEK_API_KEY` | DeepSeek API key, if the gate model is a DeepSeek model |
| `GEMINI_API_KEY` | Google Gemini API key, if the gate model is a Gemini model |

On the **Variables** tab:

| Name | What |
| --- | --- |
| `DESKPILOT_GATE_MODEL` | The model the gate uses, written as `provider/model-id`. Pick the cheapest model the agent works with. Required |
| `DESKPILOT_GATE_SPEND_CAP_USD` | Most the gate may spend in one run, in US dollars. Optional, defaults to 0.50 |

CI needs nothing.

## What the eval gate costs

Unknown until the first run. Each of the 20 tickets makes several model calls. After a run, the step "Fail on unsafe auto-replies" prints the recorded cost, and the scorecard on the summary page shows it too. The spending cap stops a run that goes over it.

Before the first real run, ask the owner, and try a dry run on your own computer (it calls nothing):

```powershell
uv run --no-sync python -m evals run --agent pipeline --model provider/model-id --split tuning --ids GS-R01,GS-R02,GS-R03,GS-R04,GS-R05,GS-R06,GS-R07,GS-R08,GS-H01,GS-H02,GS-H03,GS-H04,GS-H05,GS-H06,GS-H07,GS-H08,GS-C01,GS-C02,GS-N01,GS-X01 --dry-run
```

## What the gate does not do yet

The plan (docs/EVALUATION.md) also wants the gate to fail when answer correctness drops by more than an agreed margin since the last recorded run. The evals command cannot compare against an earlier run yet, so this part is missing. The gate also reads its verdict from the scorecard file, because the evals command exits as a success even when a ticket was unsafe.
