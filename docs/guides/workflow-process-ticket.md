# Workflow: DeskPilot - Process ticket

This is the heart of DeskPilot in n8n. It takes one customer message, asks the AI agent what to do, writes the result into the Google Sheet, and sends the answer when the agent may answer by itself.

It never runs by itself. The three intake workflows (web form, chat, email) call it, and so does **Send approved reply** when someone retries a failed ticket.

> **Not yet tried with a real account.** These steps follow how the workflow is built and n8n's documentation as of 20 December 2026. If a screen looks different, follow what it says, and tell the project owner so this guide can be fixed.

## What it does, step by step

1. **Gives the ticket a number**, such as `T-20261220-000123` (the date and a running number).
2. **Writes a row in the `Tickets` tab with status `processing`**, before asking the agent. If anything stops halfway, the row stays `processing`, so a stuck ticket is visible.
3. **Asks the agent.** It sends the ticket to the agent service and waits up to two minutes.
4. **Records the answer** in the same row: category, decision, handoff reason, draft reply, model, cost, time taken and the other columns.
5. Then one of three things happens:

| The agent... | Status becomes | Sent to the customer |
| --- | --- | --- |
| answers by itself | `auto_replied`, with `final_reply` and `sent_at` filled in | The reply by email. In a chat, the reply appears on screen |
| hands the ticket to a person | `awaiting_approval`. The ticket appears on the **Approvals** tab | **Nothing.** A person decides |
| cannot be reached, is too slow, refuses, or gives a broken answer | `failed`. The reason is written in `draft_reply` | **Nothing** |

If the agent answered but the email could not be sent, the ticket is also `failed`, with the reason in `draft_reply`.

## Set it up

You need two credentials in n8n (**Overview > Credentials > Create credential**). Use exactly these names:

| Name | Type | What to fill in |
| --- | --- | --- |
| `DeskPilot Google Sheets` | Google Sheets OAuth2 API | Sign in with the project's Google account. n8n's help page explains the Google Cloud part |
| `DeskPilot service key` | Header Auth | **Name:** `X-DeskPilot-Key`. **Value:** the same value as `DESKPILOT_SERVICE_KEY` in the project's `.env` file |

Then:

1. Make sure **DeskPilot - Settings** is filled in and published, and **DeskPilot - Send customer reply** is published.
2. Open **DeskPilot - Process ticket**. Check that no node shows a red credential warning.
3. Set the error workflow: open the **…** menu > **Settings** > **Error workflow**, choose **DeskPilot - Error handler**, and save.
4. Click **Publish**.

## Reading a failed ticket

Open the ticket's row on the `Tickets` tab and read `draft_reply`. It starts with `[DeskPilot could not finish this ticket, <time>]`, then says why:

| The reason says | What it means | What to do |
| --- | --- | --- |
| "Could not reach the agent service" | The agent is not running | Run `docker compose up -d`, then retry the ticket from the Sheet menu |
| "did not answer within 120000 ms" | The agent took longer than two minutes | Retry. If it keeps happening, tell the project owner |
| "refused the key (401)" | The key in n8n and the key in `.env` differ | Make the `DeskPilot service key` credential match `DESKPILOT_SERVICE_KEY` |
| "cannot take tickets (503)" | The agent runs but has no model set up | The project owner sets `DESKPILOT_MODEL` in `.env` and restarts the agent |
| "failed on this ticket (500)" | The agent hit an error on this ticket | Retry once. If it fails again, tell the project owner and give them the ticket number |
| "not valid (422)" or "not a valid TicketResult" | A bug between n8n and the agent | Tell the project owner |
| "sending it failed" | The agent answered, but the email did not go out | Fix the email credential, then retry |

To try again, select the row and use **DeskPilot > Retry failed ticket** in the Sheet. See [approving-replies.md](approving-replies.md).

## Good to know

- A ticket that stays `processing` for more than a few minutes is stuck. The Watchdog workflow reports it.
- The draft of a handed-off ticket is never shown to the customer by this workflow, not even in the chat.
- Customer text that starts with `=` is stored as plain text, never as a Sheet formula.
