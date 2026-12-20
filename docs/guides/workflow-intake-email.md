# Workflow: DeskPilot - Intake: email

This workflow watches a test mailbox. Each new email becomes one ticket, and the answer goes back to the sender.

**Use a test mailbox made for this project. Never connect your personal inbox.** The workflow marks emails as read, and may reply to them.

> **Not yet tried with a real mailbox.** These steps follow how the workflow is built and n8n's documentation as of 20 December 2026. If a screen looks different, follow what it says, and tell the project owner so this guide can be fixed.

## What it does

1. Picks up each unread email in the mailbox's inbox, and marks it as read.
2. Skips emails a robot sent, so DeskPilot never gets into a loop:
   - bounces (`mailer-daemon`, `postmaster`)
   - `no-reply` senders
   - out-of-office and other automatic replies
   - emails from DeskPilot's own address (`REPLY_FROM` in **DeskPilot - Settings**)
3. Turns every other email into a ticket with channel `email`: the sender is the customer, and the subject and text are the message.
4. Hands the tickets to **Process ticket** one at a time. See [workflow-process-ticket.md](workflow-process-ticket.md).

If one email fails, the others are still processed.

## Set it up

You need a mailbox that allows **IMAP** (reading) and **SMTP** (sending). The mail provider's help pages list the server names and ports.

1. In n8n, go to **Overview > Credentials > Create credential**, choose **IMAP**, and name it exactly `DeskPilot test mailbox`. Fill in the server, port, user and password. Save.
2. Make sure the SMTP credential `DeskPilot outgoing mail` is for the same mailbox, and `REPLY_FROM` in **DeskPilot - Settings** is its address. See [workflow-send-customer-reply.md](workflow-send-customer-reply.md).
3. Make sure **DeskPilot - Process ticket** is published.
4. Open **DeskPilot - Intake: email**. Set the error workflow: **…** menu > **Settings** > **Error workflow** > **DeskPilot - Error handler**. Save.
5. Click **Publish** when the mailbox is ready. From then on it reads new mail.

## Try it

1. From another email account you own, send an email to the test mailbox. Subject "Shipping time", text "How long does shipping take?".
2. Within a minute or two, a row with channel `email` appears in the `Tickets` tab.
3. If the agent answered by itself, a reply arrives with the subject `Re: Shipping time [T-...]`.

## When something goes wrong

| What you see | Why | What to do |
| --- | --- | --- |
| No row appears | The workflow is not published, the IMAP credential is wrong, or the email was already read | Check the credential. Mark the email as unread and wait |
| An email was ignored | It looked automatic, or came from DeskPilot's own address | Send from a normal personal test account |
| Replies are not in the same email thread | n8n's Send Email cannot thread replies | Expected. The subject keeps `Re:` and the ticket number |
