# Workflow: DeskPilot - Send approved reply

This workflow is what the Sheet's **DeskPilot** menu talks to. When someone clicks **Approve and send**, **Send edited reply**, **Reject** or **Retry failed ticket**, the Sheet calls this workflow, and this workflow does the work: it sends the reply and updates the ticket's row.

> **Not yet tried with a real account.** These steps follow how the workflow is built and n8n's documentation as of 20 December 2026. If a screen looks different, follow what it says, and tell the project owner so this guide can be fixed.

## What it does

1. **Checks the secret.** The Sheet sends a secret with every request. If it does not match, n8n refuses before anything else happens.
2. **Checks the request**: a ticket number, a known action, the approver's email address, and the edited text when the action is "Send edited reply".
3. **Reads the ticket's row again** in the `Tickets` tab, and checks that the action is allowed. The Sheet checks this too, but n8n checks again, in case someone else acted first.
4. Does the action:

| Menu item | Allowed when the status is | What happens | New status |
| --- | --- | --- | --- |
| Approve and send | `awaiting_approval` | Sends the draft to the customer. Copies it into `final_reply`. Records who approved and when | `approved_sent` |
| Send edited reply | `awaiting_approval` | Sends the text from `final_reply`. Records who and when | `edited_sent` |
| Reject | `awaiting_approval` | Sends nothing. Records who rejected | `rejected` |
| Retry failed ticket | `failed` | Sends the ticket back to the agent (see [workflow-process-ticket.md](workflow-process-ticket.md)) | `processing`, then the new result |

5. **Answers the Sheet** with a short message, which the Sheet shows in a box.

If anything is wrong, nothing is sent, and the message says why. For example: the ticket was already sent, it appears twice, it has no email address, or the edited reply is the same as the draft.

## Set it up

1. In n8n, create a credential (**Overview > Credentials > Create credential**) of type **Header Auth**, named exactly `DeskPilot Sheet webhook secret`:
   - **Name:** `X-DeskPilot-Key`
   - **Value:** a long random secret of at least 16 characters. Use a different one from the agent's key.
2. You also need `DeskPilot Google Sheets` and `DeskPilot outgoing mail` (see the Process ticket and Send customer reply guides).
3. Make sure **DeskPilot - Settings**, **DeskPilot - Send customer reply** and **DeskPilot - Process ticket** are published.
4. Open **DeskPilot - Send approved reply**. Set the error workflow: **…** menu > **Settings** > **Error workflow** > **DeskPilot - Error handler**. Save.
5. Click **Publish**.
6. Open the **Sheet menu webhook** node and copy the **Production URL**. It ends in `/webhook/deskpilot/sheet-action`.
7. In the Sheet's Apps Script **Project Settings > Script Properties**, set:
   - `DESKPILOT_WEBHOOK_URL` = the Production URL
   - `DESKPILOT_WEBHOOK_SECRET` = the same secret as in step 1

   See [sheet-setup.md](sheet-setup.md), step 4.

**The address must be public and start with `https://`.** The Sheet's script runs on Google's computers, so it cannot reach `localhost`. The project owner decides how n8n gets a public address, and then sets `N8N_WEBHOOK_URL` so n8n shows the right Production URL.

## Try it

1. Make a ticket that needs a person, for example a refund request through the web form, using a test email address you can read.
2. Wait until its status is `awaiting_approval`.
3. In the Sheet, select its row and click **DeskPilot > Approve and send**.
4. The box says the reply was sent. The row shows `approved_sent`, your email in `approver`, and the time in `sent_at`. The test inbox receives the reply.

## When something goes wrong

The Sheet shows the message n8n sends back. Common ones:

| Message | Why | What to do |
| --- | --- | --- |
| "n8n refused ... because the secret did not match" | The secret in the Sheet and in n8n differ | Make `DESKPILOT_WEBHOOK_SECRET` and the credential's value the same |
| "n8n could not find the webhook" | The workflow is not published, or the address is wrong | Publish it, and copy the Production URL again |
| "... is not in a state that allows ..." | Someone already acted on the ticket, or it is still processing | Look at the row's status. Nothing was sent |
| "has no customer email address" | A chat ticket without an email address | Contact the customer another way, then use Reject |
| "could not be sent" | The email server refused | Fix the `DeskPilot outgoing mail` credential and try again. The ticket is unchanged |
| "WAS sent to the customer, but the Tickets row could not be updated" | The reply went out, but writing to the Sheet failed | **Do not send again.** Set the status, approver and sent_at by hand |
| "n8n had an error" or "could not read the Tickets tab" | A Google problem, or the settings | Check the ticket's status before trying again. Look at n8n's **Executions** list |
