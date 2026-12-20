# Workflow: DeskPilot - Settings

This workflow holds the DeskPilot settings that are not secret, such as which Google Sheet to use. The other DeskPilot workflows read them from here, so you type each value only once.

It never runs by itself. Other workflows call it.

> **Not yet tried with a real account.** These steps follow how the workflow is built and n8n's documentation as of 20 December 2026. If a screen looks different, follow what it says, and tell the project owner so this guide can be fixed.

## What is in it

| Setting | What it is | What to do |
| --- | --- | --- |
| `SHEET_ID` | Which Google Sheet holds the tickets | Fill it in (see below) |
| `REPLY_FROM` | The email address replies to customers come from | Fill it in. Use the test mailbox's address |
| `AGENT_URL` | Where the AI agent runs | Leave it as `http://agent:8000` |
| `AGENT_TIMEOUT_MS` | How long to wait for the agent, in thousandths of a second. `120000` is two minutes | Leave it |
| `TICKETS_TAB` | The name of the tab with one row per ticket | Leave it as `Tickets` |
| `SHOP_NAME` | The demo shop's name, used in email subjects | Leave it |

Passwords and keys are **not** kept here. They live in n8n's credentials, which are encrypted.

## Fill it in

1. Open the Google Sheet. Look at its address in the browser. It looks like `https://docs.google.com/spreadsheets/d/1AbC...xyz/edit`. The long part between `/d/` and `/edit` is the Sheet ID. Copy it.
2. In n8n, open the workflow **DeskPilot - Settings**.
3. Double-click the **Settings** node.
4. Paste the Sheet ID into `SHEET_ID`, replacing `REPLACE_ME_SHEET_ID`.
5. Type the test mailbox's address into `REPLY_FROM`, replacing `REPLACE_ME_REPLY_FROM`.
6. Close the node and click **Save**.
7. Click **Publish**. The other workflows can only be published after this one.

## When something goes wrong

| What you see | Why | What to do |
| --- | --- | --- |
| A failed run that says "DeskPilot is not set up yet: fill in SHEET_ID, REPLY_FROM" | A setting still holds its `REPLACE_ME_` placeholder | Fill it in as above, and save |
| Tickets fail with "Could not reach the agent service at http://agent:8000" | The agent is not running, or `AGENT_URL` was changed | Start everything with `docker compose up -d`. Put `AGENT_URL` back to `http://agent:8000` |
| Google Sheets nodes say the document is not found | `SHEET_ID` is wrong, or the Google account in n8n cannot open the Sheet | Copy the ID again. Make sure the Sheet is owned by, or shared with, that Google account |
