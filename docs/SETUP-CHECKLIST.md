# Setup checklist for the owner

These need your own accounts, so a coding assistant cannot do them for you. Do each one when the roadmap phase that needs it comes up, not all at once.

Never paste a key into a chat, a commit or a document. Put it in the `.env` file only.

## Needed from Phase 0

| Item | Why | Cost |
| --- | --- | --- |
| Git repository for this folder | The folder is currently inside a repository rooted at your home directory | Free |
| A GitHub repository | Hosting, and the regression gate in Phase 9 | Free |
| Docker Desktop running | Runs n8n and the agent service | Free, already installed |

## Needed from Phase 2

| Item | Why | Cost |
| --- | --- | --- |
| API key for your main model | The agent's model calls | Depends on the provider; some have a free tier |
| API key for a second model | The model comparison in Phase 10 | Small |

## Needed from Phase 4

| Item | Why | Cost |
| --- | --- | --- |
| OpenAI API key | Only for the official tau-bench configuration, which uses OpenAI models for the simulated customer and the judges | Unknown; estimate it from the smoke test first |

You can skip this and use the budget configuration, but then the score cannot be compared with the public leaderboard.

## Needed from Phase 5

| Item | Why | Cost |
| --- | --- | --- |
| n8n owner account | n8n asks you to create one the first time it starts | Free |
| A Google account for the project | Owns the Sheet and the dashboard. A separate account from your personal one keeps things tidy | Free |
| Google credentials for n8n | Lets n8n read and write the Sheet. n8n's docs walk through this | Free |

## Needed from Phase 7

| Item | Why | Cost |
| --- | --- | --- |
| A test mailbox | The email channel. Needs **both SMTP and IMAP** access (SMTP to send replies, IMAP to read incoming mail). Do not use your personal inbox | Free |

## Needed from Phase 8

| Item | Why | Cost |
| --- | --- | --- |
| Looker Studio report | Built by hand in the browser, following the guide the project will produce | Free |

## Needed from Phase 9

| Item | Why | Cost |
| --- | --- | --- |
| An alert channel | Where failure alerts go: a Telegram bot, a Slack workspace, or email | Free |
| An outside heartbeat monitor | Tells you when n8n itself is down | Free tiers exist |
| Model API key as a GitHub secret | Lets the regression gate run | Small per run |

## Decisions that are yours

- The project name. "DeskPilot" is a placeholder.
- The fictional shop's name and what it sells.
- Which two models to compare.
- Whether to pay for the official tau-bench configuration.
