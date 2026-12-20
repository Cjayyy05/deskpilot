# Workflow: DeskPilot - Send customer reply

This workflow sends one reply to a customer by email. It never runs by itself. Two workflows call it:

- **Process ticket**, when the AI agent answers a question by itself.
- **Send approved reply**, when a person approves or edits a draft in the Sheet.

Keeping the sending in one place means there is one email setup to get right.

> **Not yet tried with a real mailbox.** These steps follow how the workflow is built and n8n's documentation as of 20 December 2026. If a screen looks different, follow what it says, and tell the project owner so this guide can be fixed.

## What it does

1. Checks that the address it was given really is an email address. A chat ticket without an email address is refused here, so nothing goes to a wrong place.
2. Builds the email: from `REPLY_FROM` in **DeskPilot - Settings**, with the subject `Re: <customer's subject> [T-20261220-000123]`. The ticket number in the subject helps you find the ticket later.
3. Sends it as plain text.
4. Reports back when it was sent. The calling workflow writes that time into the `sent_at` column.

If sending fails, this workflow fails on purpose. The calling workflow then marks the ticket instead of pretending the reply went out.

## Set it up

You need a **test mailbox** that allows sending by SMTP. Never use your personal inbox.

1. In n8n, go to **Overview > Credentials > Create credential**, and choose **SMTP**.
2. Name it exactly `DeskPilot outgoing mail`. The name matters: the workflow looks for it.
3. Fill in the mailbox's SMTP server, port, user and password, from the mail provider's help pages. Save.
4. Make sure `REPLY_FROM` in **DeskPilot - Settings** is this mailbox's address.
5. Open **DeskPilot - Send customer reply**, check that the **Send email** node shows the credential, and click **Publish**.

Publish it after **DeskPilot - Settings** and before **Process ticket**.

## When something goes wrong

| What you see | Why | What to do |
| --- | --- | --- |
| A ticket is `failed` and its `draft_reply` says "sending it failed" | The mail server refused the email | Check the SMTP credential: server, port, user, password. Some providers need an "app password" |
| "Cannot send: "chat:..." is not an email address" | The ticket came from a chat without an email address | Nothing to fix. Contact the customer another way if you can |
| "Set REPLY_FROM in the "DeskPilot - Settings" workflow" | The sender address is missing | Fill in `REPLY_FROM` in **DeskPilot - Settings** |
| Replies land in the customer's spam folder | Normal for a test mailbox | Fine for a demo. A real shop would use its own domain |
