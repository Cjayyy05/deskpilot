# Evals

The golden set, its graders, the runner and the scorecard. The plan is in [docs/EVALUATION.md](../docs/EVALUATION.md); the case format is in [golden/README.md](golden/README.md).

## Commands

Run from the project folder.

| What | Command |
| --- | --- |
| Check every case against the shop data | `uv run --no-sync python -m evals validate` |
| Run the golden set against the perfect fake (costs nothing) | `uv run --no-sync python -m evals run --agent oracle` |
| Run it against the unsafe fake that answers everything | `uv run --no-sync python -m evals run --agent always-reply` |
| Run it against the fake that hands off everything | `uv run --no-sync python -m evals run --agent always-handoff` |
| See what a real run would do, without calling anything | `uv run --no-sync python -m evals run --agent pipeline --model provider/model-id --dry-run` |
| Real run (costs money: ask the owner first) | `uv run --no-sync python -m evals run --agent pipeline --model provider/model-id` |
| Tests | `uv run --no-sync pytest tests/test_evals_*.py` |

Options for `run`: `--split tuning|holdout|all`, `--ids GS-R01,GS-H01`, `--out FOLDER`, `--judge-model provider/model-id` (costs money), `--quiet`.

Each run writes a new folder under `evals/results/` named after the start time and the agent:

- `scorecard.md`: for people. Run details, every metric for tuning and held-back cases separately, a table by group, and every failed tuning case with the ticket, what was expected and what happened.
- `scorecard.json`: the same numbers for the regression gate.
- `holdout-details.md`: the failed held-back cases in full. Do not open it while tuning prompts.

## Spending

A run against the real pipeline refuses to start unless `DESKPILOT_SPEND_CAP_USD` is set. The runner adds up the cost of every result and judge call and stops before the next ticket once the total reaches the cap. If a result reports no cost while a cap is set, the runner stops, because it can no longer enforce the cap.

## Files

| File | What it does |
| --- | --- |
| `cases.py` | Case format (pydantic), loading, the coverage counts |
| `matching.py` | Finds dates, amounts and phrases in replies, in the several ways they can be written |
| `graders.py` | Grades one result in plain code; the global forbidden list |
| `grounding.py` | Checks each case's references and facts against the database, policy and knowledge base |
| `runner.py` | Runs any `Callable[[TicketInput], TicketResult]` over the cases; spending cap; loads the real pipeline only on request |
| `scorecard.py` | Metrics and the scorecard files |
| `judge.py`, `prompts/judge_v1.md` | Model-as-judge for what code cannot check. Not yet run against a real model |
| `fakes.py` | Fake agents for tests: oracle, always-reply, always-handoff |
| `cli.py`, `__main__.py` | The command line |

## The judge

`judge.py` asks a second model four questions about each auto-reply: does it contradict the policy, does it make unsupported claims, does it promise an action the assistant cannot take, is the tone OK. Before its results are trusted, docs/EVALUATION.md asks for about 30 hand-labelled replies and a reported agreement rate. `load_hand_labels` and `measure_agreement` do that once real replies exist. The judge refuses to grade replies from its own model.
