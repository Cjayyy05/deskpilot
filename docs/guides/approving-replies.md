# Approve, edit or reject replies

The AI agent answers routine questions by itself. Anything risky, such as a refund, a complaint or a request to delete personal data, comes to a person instead, with a draft reply attached. This guide is for that person. You work in the Google Sheet, using the **DeskPilot** menu.

> **Not yet tried in a real Google account.** These steps follow how the script is built and Google's documentation as of 20 December 2026. If the screen looks different, follow what it says, and tell the project owner so this guide can be fixed.

## The daily routine

1. Open the `DeskPilot tickets` spreadsheet and go to the **Approvals** tab. It lists every ticket waiting for a person, oldest first. If it says "Nothing is waiting for approval", you are done.
2. For each ticket, read the customer's `message`, the `handoff_reason` (why it came to you), and the `draft_reply`.
3. Decide:
   - The draft is right: **approve and send** it.
   - The draft needs changes: **send an edited reply**.
   - No reply should go out from DeskPilot: **reject** it.
4. The ticket leaves the Approvals tab once n8n has dealt with it. This can take a few seconds.

Every action works on **one ticket at a time**. Click any cell in that ticket's row first. Every action asks "are you sure?" and shows the text before anything is sent. If you click **No**, nothing happens.

## Approve and send

Use this when the draft is right as written.

1. Click any cell in the ticket's row, on **Approvals** or **Tickets**.
2. Click **DeskPilot > Approve and send**.
3. Read the draft in the question box. Click **Yes**.
4. A message confirms that n8n accepted it. The ticket's status becomes `approved_sent`, and your email is recorded as the approver.

## Send an edited reply

Use this when the draft needs changes.

1. Go to the **Tickets** tab and find the ticket's row. The Approvals tab is a copy, so you cannot type there.
   Tip: press Ctrl+F and type the ticket id, such as `T-000123`.
2. Type your reply in the `final_reply` cell of that row. To start from the draft, copy the `draft_reply` cell and paste it into `final_reply`, then change it. To start a new line inside a cell, press Ctrl+Enter.
3. With a cell in that row selected, click **DeskPilot > Send edited reply**.
4. Read your text in the question box. Click **Yes**.
5. The status becomes `edited_sent`.

If your text is exactly the same as the draft, DeskPilot asks you to use **Approve and send** instead. That way the log shows the draft went out unchanged.

## Reject

Use this when DeskPilot should not reply at all. For example, the ticket is spam, or you will phone the customer yourself.

1. Click a cell in the ticket's row.
2. Click **DeskPilot > Reject**, then **Yes**.
3. The status becomes `rejected`. **No reply is sent.** If the customer still needs an answer, someone has to give it outside DeskPilot.

## Retry a failed ticket

Sometimes a ticket fails while the agent is working on it, for example when the model service is down. Its status is then `failed`, and it is not on the Approvals tab.

1. On the **Tickets** tab, click a cell in the failed ticket's row.
2. Click **DeskPilot > Retry failed ticket**, then **Yes**.
3. The status goes back to `processing`, and the agent tries again. The ticket then ends up either answered or on the Approvals tab.

## What the statuses mean

| Status | Meaning | What you can do |
| --- | --- | --- |
| `processing` | The agent is working on it | Wait |
| `auto_replied` | The agent answered by itself | Nothing |
| `awaiting_approval` | Waiting for a person | Approve, edit or reject |
| `approved_sent` | A person approved the draft and it was sent | Nothing |
| `edited_sent` | A person edited the reply and it was sent | Nothing |
| `rejected` | A person decided no reply should go out | Nothing |
| `failed` | Something broke while processing | Retry |

## When DeskPilot says no

DeskPilot refuses, and explains why, rather than guess. Nothing is sent when it refuses.

| Message starts with | Why | What to do |
| --- | --- | --- |
| "You selected 3 rows" | More than one row is selected | Click a single cell in one row |
| "This works on the Tickets or Approvals tab" | You are on another tab | Go to Tickets or Approvals |
| "... was already sent" | Someone already dealt with it | Nothing. The message says who and when |
| "... has text in final_reply" | You chose Approve, but there is an edited reply | Use Send edited reply, or clear `final_reply` to send the draft |
| "... has an empty final_reply" | You chose Send edited reply, but typed nothing | Type the reply in `final_reply` on the Tickets tab |
| "Only failed tickets can be retried" | The ticket did not fail | Nothing to retry |
| "Someone else is acting on a ticket right now" | Another person clicked at the same moment | Wait a few seconds and try again |
| "DeskPilot is not set up yet" | The n8n address or secret is missing | Tell whoever set up the Sheet. See the setup guide, step 4 |
| "n8n refused ... the secret did not match" | The secret in the Sheet and in n8n differ | Tell whoever runs n8n |
| "n8n could not find the webhook" | The n8n workflow is off, or the address is wrong | Tell whoever runs n8n |
| "could not get an answer from n8n" | n8n is down or cannot be reached | Check the ticket's status before trying again. Tell whoever runs n8n |
| "n8n had an error" | Something failed inside n8n | Check the ticket's status before trying again. The reply may or may not have gone out |

## Good habits

- Do not change the `status`, `draft_reply` or `ticket_id` cells by hand. n8n and the agent write those.
- Do not type in the Approvals or Daily tabs. They fill themselves.
- If a reply promises a refund or anything else that costs money, make sure your team has actually agreed to it before you approve.
