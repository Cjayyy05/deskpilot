# Send alert: choose where DeskPilot's alerts go

DeskPilot watches itself. When something breaks, it sends you a message. Every message goes through one n8n workflow called **DeskPilot - Send alert**, so you choose where alerts go in one place: Telegram, Slack or email.

This guide is for whoever sets up n8n, once. No coding is needed.

> **Not yet tried with a real Telegram, Slack or email account.** The workflow was imported and run on a test copy of n8n 3.6.8 on 20 December 2026, in "log only" mode. If a screen looks different, follow what it says, and tell the project owner so this guide can be fixed.

## Before you start

- n8n is running, and you can sign in at http://localhost:5678.
- The four DeskPilot reliability workflows are imported. See the owner checklist in [n8n/RELIABILITY.md](../../n8n/RELIABILITY.md#owner-checklist).
- You have picked a channel, and you have what it needs:
  - **Telegram:** a bot token (from Telegram's @BotFather) and the chat ID where the bot should post.
  - **Slack:** a Slack app token that may post messages, and a channel name.
  - **Email:** your mail server's details (SMTP), a "from" address and a "to" address.
  - **Not decided yet:** use `log`. Alerts are then kept in n8n only, under this workflow's **Executions**. Nothing reaches your phone, so do not leave it like this.

## Set it up

1. In n8n, open **DeskPilot - Send alert**.
2. Double-click the **Settings** step. You will see a list of values.
3. Change `ALERT_CHANNEL` from `REPLACE_ME_ALERT_CHANNEL` to one word: `telegram`, `slack`, `email` or `log`.
4. Fill in the values for your channel. Leave the others as they are.
   - Telegram: `TELEGRAM_CHAT_ID`.
   - Slack: `SLACK_CHANNEL`, for example `#deskpilot-alerts`.
   - Email: `ALERT_EMAIL_TO` and `ALERT_EMAIL_FROM`.
5. Close Settings. Double-click the step for your channel (**Telegram**, **Slack** or **Email**). Under "Credential", create a new one and name it as shown here, so every guide matches:
   - `DeskPilot alerts - Telegram`, `DeskPilot alerts - Slack` or `DeskPilot alerts - Email`.
6. **Switch off the two channel steps you do not use.** Right-click each one and choose **Deactivate**. It turns grey. n8n will not publish a workflow whose steps are missing a credential, and the unused ones would be.
7. Click **Save**, then **Publish**.

You must publish. The other DeskPilot workflows can only use the **published** version. After any later change here, publish again, or the change is not used.

## Test it

1. Click **Execute workflow** (the test button).
2. n8n asks for test input. Type a title such as `Test alert`, a message such as `Hello from DeskPilot`, and the severity `info`.
3. A message should arrive on your channel within a few seconds.

If nothing arrives, click the step that turned red to read why. Common causes: a wrong chat ID, the bot not added to the chat, or the Slack app not invited to the channel.

## What the alerts look like

Each alert starts with a coloured mark, then the title, the details, and a link into n8n.

- 🔴 something is broken now
- 🟠 a warning or a setup gap
- 🟢 a problem has cleared
- 📊 the weekly report

Links point to `http://localhost:5678`, so they open only on the computer that runs n8n.

## If the channel is not set up

If `ALERT_CHANNEL` is still `REPLACE_ME_ALERT_CHANNEL`, or a value it needs is missing, this workflow **stops with an error on purpose**. A missing alert is then never silent:

- The failed run shows in n8n's **Executions** list, with the alert text in the error.
- The watchdog stops sending its heartbeat, so your outside heartbeat service warns you. See [the watchdog guide](reliability-watchdog.md).

## Changing channel later

Do steps 3 to 7 again for the new channel: change `ALERT_CHANNEL`, fill in its values, give its step a credential, switch it on, switch the old one off, then save and publish. No other workflow needs to change.
