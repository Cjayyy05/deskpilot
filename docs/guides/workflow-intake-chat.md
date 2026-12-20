# Workflow: DeskPilot - Intake: chat

This workflow gives customers a chat page. Each message they send becomes one ticket. When the AI agent may answer by itself, the answer appears in the chat.

> **Not yet tried with a real account.** These steps follow how the workflow is built and n8n's documentation as of 20 December 2026. If a screen looks different, follow what it says, and tell the project owner so this guide can be fixed.

## What the customer sees

A chat window titled **Customer support**. It opens with:

> Hi! I can help with orders, shipping, returns and our products. If your question is about an order, please include your order number and the email address you ordered with.

Then, after each message:

| The agent... | The chat shows |
| --- | --- |
| answers by itself | The answer |
| hands the ticket to a person, and the customer gave an email address | "A member of our team needs to look at this one, and will reply to <their email>." plus the ticket number |
| hands it to a person, with no email address | A request to write in by email, with the ticket number |
| fails | An apology and a request to try again later, or to write in by email |

The draft written for a person is **never** shown in the chat.

## Why it asks for an email address

A person who approves a reply later can only send it by email. The chat window may be closed by then. The workflow looks for an email address anywhere in the customer's messages and uses the most recent one.

## What happens next

1. The message becomes a ticket with channel `chat`. It carries the conversation so far, up to the last 10 messages, so the agent understands follow-up questions. Conversations are forgotten after 24 hours.
2. **Process ticket** takes over. See [workflow-process-ticket.md](workflow-process-ticket.md).
3. Each chat message makes its own row in the `Tickets` tab. `customer_ref` is the email address, or `chat:<session>` when there is none.

## Set it up

1. Make sure **DeskPilot - Process ticket** is published.
2. Open **DeskPilot - Intake: chat**.
3. Set the error workflow: **…** menu > **Settings** > **Error workflow** > **DeskPilot - Error handler**. Save.
4. Click **Publish**.
5. Open the **Chat** node. It shows the address of the public chat page. Copy it.

To change the welcome text or the title, double-click the **Chat** node.

## Try it

1. Open the chat page in your browser.
2. Ask "How long does shipping take?".
3. The answer appears after a few seconds. A new row appears in the `Tickets` tab with channel `chat`.

The conversation memory only works while the workflow is published. When you test from the editor, each message starts a new conversation.

## When something goes wrong

| What you see | Why | What to do |
| --- | --- | --- |
| The chat page does not load | The workflow is not published | Publish it |
| The chat always apologises | Process ticket fails | Open n8n's **Executions** list, and read the newest `failed` row in the Sheet |
| A handed-off customer never got an answer | They gave no email address in the chat | Nothing can be sent. The row shows `chat:<session>` in `customer_ref` |
