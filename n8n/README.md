# n8n workflows

DeskPilot uses n8n only for plumbing: it moves a ticket from a customer to the agent service, into the Google Sheet, and back to the customer. All judgement is in the agent service (`agent/`).

| Folder | What | Built by |
| --- | --- | --- |
| [`workflows/tickets/`](workflows/tickets/) | Intake, Process ticket, Send approved reply, and two helpers | Ticket workflows session |
| [`workflows/reliability/`](workflows/reliability/) | Error handler, Watchdog, Weekly report, Send alert | Reliability session |

This file covers the ticket workflows: the n8n facts they rely on, how to install them, and what has and has not been tested. Plain-language guides for each workflow are in [`docs/guides/`](../docs/guides/README.md) (`workflow-*.md`).

## The ticket workflows

| File | Workflow | Starts when | Does |
| --- | --- | --- | --- |
| `00-settings.json` | DeskPilot - Settings | Called by the others | Holds the settings that are not secret, in one place |
| `01-send-customer-reply.json` | DeskPilot - Send customer reply | Called by the others | Sends one reply by email |
| `02-process-ticket.json` | DeskPilot - Process ticket | Called by the intake workflows and by a retry | Writes the row as `processing`, calls `POST /tickets`, then records the result and sends the auto-reply, or queues for approval, or marks `failed` |
| `10-intake-web-form.json` | DeskPilot - Intake: web form | A customer submits the n8n form | Builds a `web_form` ticket, calls Process ticket |
| `11-intake-chat.json` | DeskPilot - Intake: chat | A customer sends a chat message | Builds a `chat` ticket with the conversation so far, calls Process ticket, shows the answer |
| `12-intake-email.json` | DeskPilot - Intake: email | A new email arrives in the test mailbox | Builds an `email` ticket per email (skipping robots), calls Process ticket |
| `20-send-approved-reply.json` | DeskPilot - Send approved reply | The Sheet menu calls the webhook | Checks the secret and the ticket's state, then sends, rejects or retries |

How a ticket moves:

```mermaid
flowchart LR
    F[Intake: web form] --> P[Process ticket]
    C[Intake: chat] --> P
    E[Intake: email] --> P
    P -->|row: processing| S[(Tickets tab)]
    P -->|POST /tickets| A[Agent service]
    P -->|auto_reply| R[Send customer reply]
    P -->|auto_replied / awaiting_approval / failed| S
    M[Sheet menu] -->|webhook| W[Send approved reply]
    W --> R
    W -->|approved_sent / edited_sent / rejected| S
    W -->|retry| P
```

What each outcome does to the `Tickets` row:

| Outcome | Row status | Sent to the customer |
| --- | --- | --- |
| Ticket arrives | `processing`, written **before** the agent is called | Nothing |
| Agent hands off | `awaiting_approval`, with every result field | Nothing |
| Agent auto-replies | `auto_replied`, with every result field, `final_reply` and `sent_at` | The reply (email; for chat, on screen) |
| Agent call fails: no answer, timeout, 401, 422, 500, 503, or an invalid result | `failed`, with the reason in `draft_reply` | Nothing |
| Auto-reply could not be sent | `failed`, with the reason in `draft_reply` | Nothing (the send failed) |
| Approve | `approved_sent`, `final_reply` = the draft, `approver`, `sent_at` | The draft |
| Send edited reply | `edited_sent`, `final_reply` = the edited text, `approver`, `sent_at` | The edited text |
| Reject | `rejected`, `approver` | Nothing |
| Retry (failed tickets only) | `processing`, then as above | Depends on the new result |

Two choices to know about:

- **The failure reason goes in `draft_reply`**, starting with `[DeskPilot could not finish this ticket, <time>]`. The `Tickets` tab has no error column, and a failed ticket never has a draft worth sending. A retry clears it. See "Changes needed in files this session does not own".
- **Ticket IDs** look like `T-20261220-000123`: the date and the n8n execution number of Process ticket. They are unique within one n8n database. If the n8n volume is ever deleted, numbers start again, but the date keeps old and new IDs apart unless both happen on the same day.

## Facts about n8n 3.6.8, checked on 2026-12-20

n8n 3.x is much newer than most written material. These facts come from the current docs, from the node definitions inside the `n8nio/n8n:3.6.8` image, from n8n's own source in that image, and from running the throwaway instance described under "What was verified".

### Workflow JSON

- A workflow file is one JSON object: `id`, `name`, `nodes`, `connections`, `settings`, `active`, `pinData`, `meta`, `tags`.
- Each node has `id` (a UUID), `name`, `type`, `typeVersion`, `position`, `parameters`, and where needed `credentials`, `webhookId`, `onError`, `alwaysOutputData`.
- `connections` is keyed by the **name** of the source node, then `main`, then the output number, then a list of `{ node, type: "main", index }`.
- `settings` holds `executionOrder` (`v1`), `callerPolicy` (who may call it as a sub-workflow) and `errorWorkflow` (the ID of the error workflow).
- Exported workflows contain credential **names and IDs**, never the secret values. Source: [Export and import](https://docs.n8n.io/build/manage-workflows/export-and-import.md).
- A credential reference with `"id": null` and a name is bound on import to the credential with that exact name and type in the target project. Source: `replaceInvalidCredentials` in `dist/workflow-helpers.js` of the image, called from `dist/services/import.service.js`. This is why the files reference credentials by name only.
- Import keeps the `id` in the file (`upsertImportedContent` in the same service). The workflows call each other by these fixed IDs, so **import with the CLI**, not with the editor's "Import from file", which gives new IDs.

### Command line

Run the n8n CLI inside the container: `docker compose exec -u node n8n n8n <command>`. Source: [Use the command line](https://docs.n8n.io/deploy/host-n8n/configure-n8n/use-the-command-line.md).

| Command | What it does |
| --- | --- |
| `n8n import:workflow --input=file.json` | Import one file |
| `n8n import:workflow --separate --input=folder/` | Import every `.json` in a folder |
| `--projectId=<id>` or `--userId=<id>` | Who owns the imported workflows. Default: the owner's personal project |
| `--activeState=false` (default) | Imported workflows are left unpublished |
| `n8n export:workflow --all --separate --pretty --output=folder/` | Export every workflow, one file each |
| `n8n export:workflow --id=<id> --output=file.json` | Export one workflow |
| `n8n list:workflow` | List IDs and names |
| `n8n publish:workflow --id=<id>` | Publish (activate) a workflow. Runs the same checks as the editor's Publish button |
| `n8n execute --id=<id>` | Run a workflow once from its Manual Trigger |

Since n8n 2.0, "active" is now **publish / unpublish**. `update:workflow --active` is deprecated. Source: [2.0 breaking changes](https://docs.n8n.io/changelog/v20-breaking-changes.md).

There is also a separate **n8n CLI** package, `@n8n/cli` (`npx @n8n/cli workflow list`). It talks to the public API with an API key, so it needs an owner account. Source: [n8n CLI](https://docs.n8n.io/connect/n8n-cli.md). The **Workflow SDK** (`@n8n/workflow-sdk`) builds workflows in TypeScript and has a validator; its MCP tools need an owner to switch MCP access on. Source: [Workflow SDK](https://docs.n8n.io/connect/workflow-sdk.md). Neither was used: the JSON here was written directly against the node definitions in the image (`node_modules/n8n-nodes-base/dist/node-definitions/`). The n8n docs also offer an MCP server (`https://docs.n8n.io/~gitbook/mcp`). It was not connected in this session, so the docs pages above were read over the web.

### Nodes used, with their current type names and versions

The version is the newest one in 3.6.8, read from the image.

| Node in the editor | Type | Version | Used for |
| --- | --- | --- | --- |
| n8n Form Trigger | `n8n-nodes-base.formTrigger` | 2.8 | Web form intake |
| Chat Trigger | `@n8n/n8n-nodes-langchain.chatTrigger` | 1.5 | Chat intake (hosted chat page) |
| Webhook | `n8n-nodes-base.webhook` | 2.3 | The Sheet menu's webhook |
| Respond to Webhook | `n8n-nodes-base.respondToWebhook` | 1.5 | The answer to the Sheet |
| HTTP Request | `n8n-nodes-base.httpRequest` | 4.5 | `POST /tickets` |
| Google Sheets | `n8n-nodes-base.googleSheets` | 4.7 | Append, update and read `Tickets` rows |
| Email Trigger (IMAP) | `n8n-nodes-base.emailReadImap` | 2.2 | Email intake |
| Send Email | `n8n-nodes-base.emailSend` | 2.1 | Replies by SMTP |
| Execute Sub-workflow | `n8n-nodes-base.executeWorkflow` | 1.4 | Calling Process ticket, Settings, Send customer reply |
| Execute Sub-workflow Trigger ("When Executed by Another Workflow") | `n8n-nodes-base.executeWorkflowTrigger` | 1.3 | Start of the three called workflows |
| Code | `n8n-nodes-base.code` | 2 | Checks and shaping, in JavaScript |
| Switch | `n8n-nodes-base.switch` | 3.5 | Routing, in "expression" mode |
| Edit Fields (Set) | `n8n-nodes-base.set` | 3.5 | The Settings values |
| Loop Over Items | `n8n-nodes-base.splitInBatches` | 3 | One email at a time |
| Sticky Note | `n8n-nodes-base.stickyNote` | 1 | Notes on the canvas |

Not used, but checked: Gmail (`n8n-nodes-base.gmail`) and Gmail Trigger need Google OAuth for mail. IMAP and SMTP work with any test mailbox, so they were chosen. The Chat node (`@n8n/n8n-nodes-langchain.chat`, formerly "Respond to Chat") only works with an agent and not in a sub-workflow, so the chat intake answers with "When Last Node Finishes" and an `output` field instead.

Options that matter here:

- **Webhook 2.3** with `authentication: headerAuth` checks the header against a Header Auth credential, before the workflow runs. A missing or wrong header gets **403** "Authorization data is wrong!". A credential with no name or value gets 500. Sources: `nodes/Webhook/utils.js` and `error.js` in the image's `n8n-nodes-base`; [Webhook node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook.md). The node shows the header value as `**hidden**`. `responseMode: responseNode` hands the answer to a Respond to Webhook node, whose `responseCode` can be an expression. Streaming is switched off in this setup.
- **HTTP Request 4.5**: `timeout` (ms), and under Response `fullResponse` (status and headers) and `neverError` (non-2xx is not an error). A refused connection or a timeout still errors, so the node uses the error output (`onError: continueErrorOutput`). Source: [HTTP Request node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.httprequest.md).
- **Google Sheets 4.7**: Update Row matches on `columns.matchingColumns` (here `ticket_id`). Append can use the Sheets "append" call (`useAppend`), which is safer when two tickets arrive at once. "Get Row(s)" returns **every** match unless `returnFirstMatch` is on. (Older docs say it returns only the first.) All writes use `cellFormat: RAW`, so a customer message that starts with `=` stays text and never becomes a formula. Source: node definition in the image; [Google Sheets node](https://docs.n8n.io/integrations/builtin/app-nodes/n8n-nodes-base.googlesheets.md).
- **Sub-workflows**: the called workflow starts with "When Executed by Another Workflow". "Accept all data" (`inputSource: passthrough`) is used here. Only the "Database" source is left in 3.0, and "Run once for each item" was removed. A workflow can only be published after every sub-workflow it calls is published. Sources: [Execute Sub-workflow](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.executeworkflow.md), [3.0 breaking changes](https://docs.n8n.io/changelog/v30-breaking-changes.md), and the publish check shown below.
- **Error workflow**: set per workflow under Settings > "Error workflow" (`settings.errorWorkflow` in the JSON). It must start with an Error Trigger. Source: [Error handling](https://docs.n8n.io/build/flow-logic/handle-errors-gracefully.md).

### Where settings live on the free self-hosted edition

| Option | Available on the free Community edition? | Source |
| --- | --- | --- |
| Custom variables (`$vars`) | **No**: self-hosted Business and Enterprise only | [Custom variables](https://docs.n8n.io/build/code-in-n8n/define-custom-variables.md) |
| Environment variables in expressions (`$env`) | Blocked by default since 2.0 (`N8N_BLOCK_ENV_ACCESS_IN_NODE=true`). Turning it on exposes every n8n environment variable to every workflow | [Security variables](https://docs.n8n.io/deploy/host-n8n/configure-n8n/basic-configuration/use-environment-variables/security.md) |
| External secrets | Enterprise | [3.0 breaking changes](https://docs.n8n.io/changelog/v30-breaking-changes.md) |
| Credentials | Yes, and encrypted | — |

So DeskPilot uses:

- **Secrets in credentials**, always. No key, password or secret appears in any workflow file.
- **Everything else in one workflow, "DeskPilot - Settings"**: an Edit Fields node with the values below, plus a check that stops with a clear message if one is still a placeholder. The other workflows call it.

### The naming scheme

Credentials (create them with exactly these names, and the workflows find them on import):

| Credential name | n8n credential type | What goes in it | Used by |
| --- | --- | --- | --- |
| `DeskPilot Google Sheets` | Google Sheets OAuth2 API (`googleSheetsOAuth2Api`) | Sign in with the project Google account | Process ticket, Send approved reply (and the reliability workflows) |
| `DeskPilot service key` | Header Auth (`httpHeaderAuth`) | Name `X-DeskPilot-Key`, Value = `DESKPILOT_SERVICE_KEY` from `.env` | Process ticket |
| `DeskPilot Sheet webhook secret` | Header Auth (`httpHeaderAuth`) | Name `X-DeskPilot-Key`, Value = the Sheet's `DESKPILOT_WEBHOOK_SECRET` Script Property. Use a different value from the service key | Send approved reply |
| `DeskPilot outgoing mail` | SMTP (`smtp`) | The test mailbox's SMTP server, user and password | Send customer reply |
| `DeskPilot test mailbox` | IMAP (`imap`) | The same test mailbox's IMAP server, user and password | Intake: email |

Settings, in the "Settings" node of **DeskPilot - Settings**. They use the same style as the reliability workflows: upper-case names, and placeholders that start with `REPLACE_ME_`.

| Setting | Default in the file | What to put |
| --- | --- | --- |
| `AGENT_URL` | `http://agent:8000` | Keep it when n8n and the agent both run from `docker-compose.yml` |
| `AGENT_TIMEOUT_MS` | `120000` | How long to wait for the agent before marking the ticket `failed` |
| `SHEET_ID` | `REPLACE_ME_SHEET_ID` | The ID in the Sheet's address, between `/d/` and `/edit` |
| `TICKETS_TAB` | `Tickets` | Keep it |
| `REPLY_FROM` | `REPLACE_ME_REPLY_FROM` | The address replies come from: the SMTP mailbox |
| `SHOP_NAME` | `Larkspoke Goods` | The fictional demo shop |

Fixed names and addresses:

| Thing | Value |
| --- | --- |
| Workflow names | `DeskPilot - <name>` |
| Workflow IDs | `dpSettings000001`, `dpSendCustReply1`, `dpProcessTicket1`, `dpIntakeWebForm1`, `dpIntakeChat0001`, `dpIntakeEmail001`, `dpApprovedReply1` |
| Sheet webhook | `POST <n8n address>/webhook/deskpilot/sheet-action` |
| Web form | `<n8n address>/form/deskpilot-contact` |
| Chat page | Shown on the Chat node once published (`<n8n address>/webhook/<id>/chat`) |

### What works without an owner account

All of this was tried on a throwaway n8n 3.6.8 that never had an account. `/rest/settings` still said `showSetupOnFirstLoad: true` at the end.

| Action | Works without an account? |
| --- | --- |
| `import:workflow`, `export:workflow`, `list:workflow` | Yes |
| `publish:workflow` | Runs every check and reports problems. Publishes only when nothing is missing, so here only "Settings" (no credentials) published |
| `execute --id` | Yes, for a workflow with a Manual Trigger. When the n8n server runs in the same container, give the CLI its own task-broker port (`N8N_RUNNERS_BROKER_PORT=5699`), or it stops with "port 5679 is already in use" |
| Open the editor, create credentials, use the REST API or `@n8n/cli` | No |
| Production form, chat and webhook URLs | Only after publishing, which needs the credentials |

## Owner checklist

Do these in order. Nothing here is done for you.

**1. Accounts and values you need first** (see [docs/SETUP-CHECKLIST.md](../docs/SETUP-CHECKLIST.md)):

- [ ] The n8n owner account (n8n asks on first start).
- [ ] A Google Cloud OAuth client for the Google Sheets credential. n8n's guide: [Google OAuth2 single service](https://docs.n8n.io/integrations/builtin/credentials/google/oauth-single-service.md).
- [ ] A **test mailbox** with SMTP and IMAP access. Never a personal inbox.
- [ ] `.env` with `DESKPILOT_SERVICE_KEY` (and a model, when you are ready to spend money).
- [ ] The Sheet, set up with `docs/guides/sheet-setup.md`.
- [ ] A public `https://` address for n8n, **only** for the Sheet menu (Google's servers cannot reach `localhost`). The form, chat and email work locally without it. Choosing and setting this up may need an account, so it is your decision.

**2. Create the five credentials** in n8n (Overview > Credentials > Create), with the names in the table above. Create them before importing, so the import binds them.

**3. Import the workflows** from the project folder (PowerShell, with n8n running):

```powershell
docker compose cp n8n/workflows/tickets n8n:/tmp/tickets
```

```powershell
docker compose exec -u node n8n n8n import:workflow --separate --input=/tmp/tickets
```

Then open each workflow and check that no node shows a credential warning. If one does, pick the credential by name in that node.

**4. Fill in "DeskPilot - Settings"**: open it, open the Settings node, set `SHEET_ID` and `REPLY_FROM`, and save.

**5. Point each workflow at the error handler.** Import the reliability workflows first. Then in each of the seven ticket workflows, open the `…` menu > Settings > Error workflow, choose **DeskPilot - Error handler**, and save. This is left to you on purpose.

**6. Publish, in this order** (sub-workflows first, or n8n refuses):

1. DeskPilot - Settings
2. DeskPilot - Send customer reply
3. DeskPilot - Process ticket
4. DeskPilot - Intake: web form
5. DeskPilot - Intake: chat
6. DeskPilot - Intake: email (only once the test mailbox is ready, because it starts reading mail)
7. DeskPilot - Send approved reply

**7. Connect the Sheet**: in the Sheet's Script Properties, set `DESKPILOT_WEBHOOK_URL` to `<public n8n address>/webhook/deskpilot/sheet-action` (copy the Production URL from the "Sheet menu webhook" node), and `DESKPILOT_WEBHOOK_SECRET` to the value in the `DeskPilot Sheet webhook secret` credential.

**8. Time zone**: set `GENERIC_TIMEZONE` and `TZ` in `.env` to the Sheet's time zone (File > Settings in the Sheet). `received_at` and `sent_at` are written in n8n's time zone as text like `2026-12-20 14:05:00`. With nothing set, `docker-compose.yml` uses UTC. A bare n8n with no `GENERIC_TIMEZONE` uses New York time (seen on the throwaway instance).

**After any change in the editor**, export the workflows back into this folder so the change can be reviewed:

```powershell
docker compose exec -u node n8n n8n export:workflow --all --separate --pretty --output=/tmp/export
```

```powershell
docker compose cp n8n:/tmp/export ./n8n-export
```

Then copy the DeskPilot files over the ones here, under the same file names.

## What was verified, and what was not

Throwaway setup used on 2026-12-20: container `deskpilot-n8n-scratch-flow` (image `docker.io/n8nio/n8n:3.6.8`, volume `deskpilot_n8n_scratch_flow`, port `127.0.0.1:5690`), with no account and no credentials. For the agent tests, two throwaway copies of the `deskpilot-agent:local` image ran on an internal Docker network with no internet access, with a random test key: one with no model, and one naming a model it could not reach. Both answered 503, because the image lacked the pipeline module. No model provider could be reached, and nothing cost money. All of it was removed afterwards. The real `deskpilot` compose project and its volume were not touched.

| What | Result | How |
| --- | --- | --- |
| Every file is valid JSON; connections point at real nodes; every `$('Node')` in code points at a real node; every Code node compiles; every sub-workflow call points at a real workflow ID; no email address, key or Sheet ID in any file; no error workflow preset | **Verified** | Static check script over the seven files |
| All seven files import into n8n 3.6.8 without error | **Verified** | `n8n import:workflow --separate` printed "Successfully imported 7 workflows" |
| n8n keeps the files exactly as written: same IDs, nodes, parameters, credential references and connections, all unpublished | **Verified** | Exported again and compared node by node |
| The only publish problems are missing credentials and publishing order | **Verified** | `n8n publish:workflow` on each workflow |
| Process ticket, run in n8n with the real HTTP Request node against the real agent service: 503 (no model), 401 (wrong key), 422 (invalid body), an unknown host and a timeout all end as `failed` with a clear reason, and nothing is sent | **Verified** | Test copies of the workflow with only the Sheets and email nodes replaced by stubs; `n8n execute`; see "How the runtime tests worked" |
| A 500 from the agent ends as `failed` with the service's message | **Verified with a stubbed answer only.** The `deskpilot-agent:local` image used did not contain `agent.domains.shop.pipeline`, so it answered 503 even with a model named. Rebuild it with `docker compose up -d --build` | Same method |
| Process ticket: the row is written as `processing` before the agent call; a handoff becomes `awaiting_approval` with every field and sends nothing; an auto-reply saves every field, sends, then becomes `auto_replied` with `final_reply` and `sent_at`; a chat auto-reply is returned, not emailed; a send error, a wrong `ticket_id`, a non-JSON body or an inconsistent result becomes `failed`; a retry updates the existing row instead of adding one; bad input from an intake stops before anything is written | **Verified** (with a stubbed agent answer for the 200 cases) | Same method |
| Send approved reply: approve, edit, reject and retry do the right thing, and every refusal (already sent, wrong state, duplicate row, missing ticket, missing `final_reply`, edit equal to draft, text in `final_reply` on approve, bad approver, no email address) answers 409 or 422 and sends nothing; send failure answers 502 and leaves the row; "sent but row not updated" answers 500 and says so; a Sheet read error answers 500; exactly one answer every time | **Verified** (Sheets, email and webhook stubbed) | Same method |
| Intake: the form builds a valid `web_form` ticket; chat finds an email in the text, shows the auto-reply, never shows a handoff draft, and apologises when Process ticket fails; email turns four emails into two tickets (an out-of-office and DeskPilot's own reply skipped) and processes them one at a time | **Verified** (trigger output stubbed) | Same method |
| Send customer reply builds `Re: <subject> [T-…]` and refuses a non-address; Settings stops with a clear message while placeholders remain | **Verified** | Same method |
| The Google Sheets nodes really append, update by `ticket_id` and read rows in the real Sheet, with `RAW` values and `useAppend` | **Not verified**: needs the Google credential | — |
| Update Row with "auto-map" writes an empty string to clear a cell (used to clear `draft_reply` on retry) | **Not verified** | — |
| The SMTP node sends, and the IMAP trigger reads, a real test mailbox; the exact field names the IMAP trigger gives in "resolved" format | **Not verified**: needs the mailbox. The code accepts both the "resolved" and "simple" shapes | — |
| The production form page, the hosted chat page, and the webhook's Header Auth with a real credential | **Not verified**: needs publishing, which needs credentials. n8n's source says a wrong or missing secret gets 403 | — |
| Static data in the chat intake (the conversation history) is kept between production runs | **Not verified**: static data is only saved for production runs | — |
| The Chat Trigger answers with the last node's `output` when no AI agent is connected. The docs say an agent or chain is required, but the publish check did not complain | **Not verified** | — |
| The Sheet menu (Apps Script) reaches the webhook over a public https address and shows n8n's message | **Not verified**: needs the public address and the Sheet | — |
| An error in a sub-workflow reaches the error handler | **Not verified**: needs the error handler published | — |

### How the runtime tests worked

A script built test copies of the real workflow files. In each copy, only the nodes that reach outside n8n (Google Sheets, Send Email, the IMAP, form, chat and webhook triggers, sub-workflow calls, and Respond to Webhook) were replaced by Code nodes **with the same names**, which return fixed data or throw an error. The real connections, Code nodes and Switch nodes ran unchanged inside n8n's task runner. For the agent tests, the real HTTP Request node ran too, with the key sent as a plain header instead of a credential. `n8n execute --rawOutput` printed every node's output, and a second script checked it: what each Sheets node would have written, what would have been sent, and what the Sheet would have been told. The test scripts were throwaway and are not part of the project.

**Status of the runtime tests (honest record).** The full run of 40 scenarios was made on the files *before* the settings were renamed to upper case (`AGENT_URL`, `SHEET_ID`, …). 37 passed. The 3 that did not were P3 (the agent image could not produce a real 500; replaced by a stubbed 500), and P6 and P13, which stopped with `SQLITE_BUSY` because four CLI runs shared n8n's SQLite file at once (a test-harness problem, not a workflow one). After the rename, the final files passed the static checks, imported cleanly, came back unchanged on export, and gave the same publish results. A sequential re-run of all 40 scenarios on the final files was stopped by the session's time limit after 23 runs, **before it was evaluated**. Treat the "Verified" rows above that depend on the runtime tests as verified on the pre-rename files only. The rename was a mechanical find-and-replace of the six setting names. Re-run before relying on it.

## Changes needed in files this session does not own

Written out for the reviewer. None of these were made.

1. **`docker-compose.yml`**, n8n service, `environment`: add the public base address, so the form, chat and webhook show and use the right URLs behind a tunnel or proxy (`WEBHOOK_URL` is the deprecated older name):

   ```yaml
         # Public https address of n8n, for the Sheet menu's webhook. Empty means localhost.
         N8N_WEBHOOK_URL: ${N8N_WEBHOOK_URL:-}
   ```

   Nothing else is needed: the workflows read no environment variables. Do **not** set `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`.
2. **`.env.example`**, n8n section: add `N8N_WEBHOOK_URL=` with the comment "Public https address of n8n, such as a tunnel. Only needed for the Sheet menu (Phase 6)."
3. **`docs/CONTRACT.md`**, "The Sheet and n8n", after the JSON body: the webhook path is `/webhook/deskpilot/sheet-action`. n8n answers `200 {"ok": true, "status": "...", "message": "..."}` when done. A missing or wrong `X-DeskPilot-Key` gets **403** from n8n's Header Auth (not 401; `Rules.js` already treats both the same). A ticket in the wrong state gets 409. An invalid body, or a ticket that does not exist, gets 422. A send error gets 502. "Sent but the row could not be updated" and Sheet errors get 500. Every refusal has `{"ok": false, "message": "..."}`. For `approve`, n8n copies the draft into `final_reply`.
4. **`apps-script/src/Schema.js`, `docs/ARCHITECTURE.md`** (owner decision): add a `last_error` column to `Tickets`, so failure reasons stop borrowing `draft_reply`. Once it exists, change the "Row: failed" and "Row for a retry" Code nodes in Process ticket, and "Row: processing again" in Send approved reply, to write `last_error` instead. The Sheet scripts session also asked whether `reply_kind` should get a column. Process ticket does not write it today.
5. **`docs/ARCHITECTURE.md`**, "n8n workflows" table: add "Settings (called by the others: holds non-secret settings)" and "Send customer reply (called by Process ticket and Send approved reply: sends one email)". Move "Node names and settings in n8n 3.x" out of "Not yet verified", and add the facts above to "Facts checked", in particular: `$vars` is Business/Enterprise only; `$env` is blocked by default; publish replaces activate and needs sub-workflows published first; import binds `id: null` credentials by name; Google Sheets 4.7 "Get Row(s)" returns all matches by default; `N8N_WEBHOOK_URL` replaces `WEBHOOK_URL`.
6. **`CLAUDE.md`**, Commands table:

   | What | Command |
   | --- | --- |
   | Import the ticket workflows into n8n | `docker compose cp n8n/workflows/tickets n8n:/tmp/tickets`, then `docker compose exec -u node n8n n8n import:workflow --separate --input=/tmp/tickets` |
   | Export all workflows from n8n | `docker compose exec -u node n8n n8n export:workflow --all --separate --pretty --output=/tmp/export`, then `docker compose cp n8n:/tmp/export ./n8n-export` |

7. **`docs/SETUP-CHECKLIST.md`**: under the test mailbox, say it needs **both SMTP and IMAP** access. The ticket workflows send with SMTP and read with IMAP.
8. **Reliability workflows** (other session): they already set `settings.errorWorkflow` to `dpRelErrHandler1`. The ticket workflows leave it empty as instructed. If the reviewer prefers one approach, it is a one-line change per file. Their Settings nodes repeat `SHEET_ID` and `TICKETS_TAB`. They could call `DeskPilot - Settings` instead, so the Sheet ID is typed once.

## Limits to know

- **Chat**: a person can only answer a handed-off chat by email, so the welcome message asks for the order email. Without one, the chat asks the customer to write in by email. Each chat message becomes its own row, carrying the conversation so far.
- **Retry** sends the agent the `message` cell only, so a retried chat ticket loses its earlier turns.
- **Email** replies are not threaded (Send Email does not set `In-Reply-To`), but the subject carries `Re:` and the ticket ID.
- **The Sheet is not a database.** Two tickets at the same moment are safe for appends (`useAppend`). Two people acting on the same ticket rely on the Sheet's document lock and on n8n checking the status again.
- **A ticket stuck in `processing`** (for example, n8n stopped mid-run) is left for the Watchdog to report.
