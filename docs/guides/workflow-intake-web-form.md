# Workflow: DeskPilot - Intake: web form

This workflow gives customers a contact form. Each form they send becomes one ticket, and the answer goes to the email address they typed.

> **Not yet tried with a real account.** These steps follow how the workflow is built and n8n's documentation as of 20 December 2026. If a screen looks different, follow what it says, and tell the project owner so this guide can be fixed.

## What the customer sees

A page titled **Contact customer support** with five fields:

| Field | Required |
| --- | --- |
| Your email address | Yes |
| Your name | No |
| Order number (if your question is about an order) | No |
| Subject | Yes |
| Your message | Yes |

After clicking **Send**, they see: "Thank you. Your message has reached our support team, and we will reply by email." The agent starts working after that, so the customer never waits on the page.

## What happens next

1. The form answers become a ticket with channel `web_form`. The name and order number are added to the top of the message.
2. **Process ticket** takes over. See [workflow-process-ticket.md](workflow-process-ticket.md).
3. Within a minute or two, the ticket is in the `Tickets` tab: `auto_replied` (the customer got an email), `awaiting_approval` (a person must decide), or `failed`.

## Set it up

1. Make sure **DeskPilot - Process ticket** is published. This workflow cannot be published before it.
2. Open **DeskPilot - Intake: web form**.
3. Set the error workflow: **…** menu > **Settings** > **Error workflow** > **DeskPilot - Error handler**. Save.
4. Click **Publish**.
5. Open the **Contact form** node and copy the **Production URL**. On this computer it is `http://localhost:5678/form/deskpilot-contact`.

To change the wording, double-click the **Contact form** node. Do not rename the field names (`email`, `name`, `order_number`, `subject`, `message`). The next step reads them.

## Try it

1. Open the form address in your browser.
2. Use a test email address you can read, and a question the demo shop can answer, such as "How long does shipping take?".
3. Send it. Open the Sheet's `Tickets` tab. A new row appears with status `processing`, and soon changes.

## When something goes wrong

| What you see | Why | What to do |
| --- | --- | --- |
| The form page says the workflow is not active, or shows "not found" | The workflow is not published | Publish it (step 4) |
| The form works but no row appears | Process ticket failed before writing, often because of the Google credential or the settings | Open n8n's **Executions** list and read the error |
| The row says `failed` | The agent could not finish | See "Reading a failed ticket" in [workflow-process-ticket.md](workflow-process-ticket.md) |
