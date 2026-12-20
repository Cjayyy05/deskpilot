# Keeping DeskPilot honest: the reliability workflows

DeskPilot should keep running, and notice when it does not. Four n8n workflows do that. This page has the facts they rely on, which check covers each watchdog requirement, the owner's setup checklist, a test plan, and a record of what was verified.

Plain-language guides for each workflow are in [docs/guides](../docs/guides/): [Send alert](../docs/guides/reliability-send-alert.md), [Error handler](../docs/guides/reliability-error-handler.md), [Watchdog](../docs/guides/reliability-watchdog.md), [Weekly report](../docs/guides/reliability-weekly-report.md).

## The four workflows

| File | Name in n8n | Fixed ID | Trigger | Job |
| --- | --- | --- | --- | --- |
| [send-alert.json](workflows/reliability/send-alert.json) | DeskPilot - Send alert | `dpRelSendAlert01` | Called by the other three | Sends one alert to the chosen channel (Telegram, Slack, email or "log only"). Change the channel here, nowhere else. |
| [error-handler.json](workflows/reliability/error-handler.json) | DeskPilot - Error handler | `dpRelErrHandler1` | Error Trigger | One alert per failed production run: workflow, failed node, error, link to the run. Identical repeats within 10 minutes are counted, not re-sent. |
| [watchdog.json](workflows/reliability/watchdog.json) | DeskPilot - Watchdog | `dpRelWatchdog001` | Every 5 minutes | Runs every check in the table below, alerts when a problem starts and when it clears, then pings the outside heartbeat. |
| [weekly-report.json](workflows/reliability/weekly-report.json) | DeskPilot - Weekly report | `dpRelWeeklyRpt01` | Mondays 08:00, n8n's timezone | Ticket volume, share handled automatically, handoff reasons, cost, incidents, failed runs, and an hours-saved estimate whose assumption is a setting. |

[tests/check-code-nodes.js](workflows/reliability/tests/check-code-nodes.js) runs offline scenario checks on the Code steps inside these files: `node n8n/workflows/reliability/tests/check-code-nodes.js`. It needs Node.js, nothing else.

The IDs are fixed in the files so the workflows can find each other: the CLI import keeps them. Send alert, Watchdog and Weekly report already name `dpRelErrHandler1` as their error workflow.

### Settings and placeholders

n8n 3.x blocks `$env` in workflows by default, and custom Variables (`$vars`) are not in the free Community edition (see the facts below). So each workflow keeps its settings in a node called **Settings**, the first node after the trigger. A value the owner must fill in starts with `REPLACE_ME_`. The workflows treat any `REPLACE_ME_` value as "not set up" and say so in an alert, never silently.

| Placeholder | Workflow | What to put there |
| --- | --- | --- |
| `REPLACE_ME_ALERT_CHANNEL` | Send alert | `telegram`, `slack`, `email` or `log` |
| `REPLACE_ME_TELEGRAM_CHAT_ID` | Send alert | Chat ID for the Telegram bot to post in |
| `REPLACE_ME_SLACK_CHANNEL` | Send alert | Channel name, such as `#deskpilot-alerts` |
| `REPLACE_ME_ALERT_EMAIL_TO`, `REPLACE_ME_ALERT_EMAIL_FROM` | Send alert | Addresses for email alerts |
| `REPLACE_ME_HEARTBEAT_URL` | Watchdog | The ping URL from the outside heartbeat service |
| `REPLACE_ME_SHEET_ID` | Watchdog, Weekly report | The Google Sheet's ID, from its address bar |
| `REPLACE_ME_MINUTES_SAVED_PER_AUTO_REPLY` | Weekly report | Minutes a person spends answering one routine ticket, timed by you |
| `REPLACE_ME_MINUTES_SAVED_PER_APPROVED_DRAFT` | Weekly report | Minutes saved when a person sends the agent's draft unchanged (optional) |

Credentials are created in n8n, never stored in these files. Use these names so every guide matches:

| Credential name | n8n credential type | Used by |
| --- | --- | --- |
| DeskPilot n8n API | n8n API (API key + base URL `http://localhost:5678/api/v1`) | Watchdog, Weekly report |
| DeskPilot Google Sheets | Google Sheets OAuth2 API (or Google Service Account) | Watchdog, Weekly report |
| DeskPilot alerts - Telegram | Telegram API | Send alert, if Telegram is chosen |
| DeskPilot alerts - Slack | Slack API | Send alert, if Slack is chosen |
| DeskPilot alerts - Email | SMTP | Send alert, if email is chosen |

Settings with real defaults, which you may change: `N8N_EDITOR_URL` (`http://localhost:5678`, used in links), `AGENT_HEALTH_URL` (`http://agent:8000/health`), `TICKETS_TAB` (`Tickets`), `STUCK_MINUTES` (10), `LONG_RUNNING_MINUTES` (15), `EXECUTIONS_PER_WORKFLOW` (20), `REPEAT_WINDOW_MINUTES` (10), `REPORT_DAYS` (7), `EXPECTED_RUNS`, `WATCH_OUTPUTS`, `EXEMPT_FROM_ERROR_HANDLER`.

## Facts checked on 2026-12-20

Sources are the n8n docs (fetched 2026-12-20) and, where the docs are silent, the code inside the `docker.io/n8nio/n8n:3.6.8` image itself (`/usr/local/lib/node_modules/n8n`). "Older guides" means material written for n8n 1.x, which is most of what is online.

### Error workflows

| Fact | Source | Differs from older guides? |
| --- | --- | --- |
| The Error Trigger fires only when an automatic (production) run fails. Manual test runs never trigger it. | [Error Trigger docs](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.errortrigger.md) | No |
| The error workflow must be **published**. If it is not, n8n logs "is not active and cannot be executed" and sends nothing: no alert, no visible failure. | Docs as above; code `workflows/workflow-execution.service.js`, `loadErrorWorkflowData` | "Active" is now called "published" |
| n8n runs the **published version** of the error workflow. Unpublished edits to it are not used until you publish again. | Same code: it loads `activeVersion` nodes | Yes, new with publishing in 2.x |
| The error workflow is set **per workflow**, in Workflow settings > "Error workflow". There is no instance-wide default and no inheritance. A workflow that itself contains an Error Trigger uses itself if nothing is set. | [Workflow settings docs](https://docs.n8n.io/build/manage-workflows/configure-workflow-settings.md); code `workflows/error-workflow-id.js` | No |
| Two payload shapes. A failed run: `execution.{id, url, error, lastNodeExecuted, mode, retryOf}` plus `workflow.{id, name}`. A trigger that failed to start (for example a mailbox login): `trigger.{error, mode}` plus `workflow`, with no execution ID or URL. | [Handle errors docs](https://docs.n8n.io/build/flow-logic/handle-errors-gracefully.md); code `execution-lifecycle/execute-error-workflow.js` | No |
| `execution.url` is built from n8n's instance base URL (`N8N_EDITOR_BASE_URL`, or protocol, host and port; default `http://localhost:5678`). | Code `execute-error-workflow.js` (`UrlService.getInstanceBaseUrl()`) | Not in the docs |
| Loop guard: an error workflow that fails does not trigger itself again. | Code `execute-error-workflow.js` (`mode === 'error' && errorWorkflow === workflowId`) | Not in the docs |
| The error workflow's "This workflow can be called by" setting is checked. The default (same owner) is fine for one owner. | Code `executeErrorWorkflow` (`subworkflowPolicyChecker`) | Not in the docs |
| **What it does not catch:** manual runs; runs that "succeed" with zero items; nodes set to "continue on error" (the run still succeeds); workflows that never start because they are unpublished or their schedule died; runs marked `crashed` when n8n itself dies mid-run (no error data reaches the hook); n8n being down; policy refusals (skipped in code). The watchdog covers each of these. | Code `execute-error-workflow.js`; docs as above | Older guides rarely list these |

### Reading workflows and executions

| Fact | Source | Differs? |
| --- | --- | --- |
| The public REST API is on **all self-hosted editions**, including the free Community edition. Header `X-N8N-API-KEY`. It can be switched off with `N8N_PUBLIC_API_DISABLED`. | [n8n API docs](https://docs.n8n.io/connect/n8n-api.md); [deployment variables](https://docs.n8n.io/deploy/host-n8n/configure-n8n/basic-configuration/use-environment-variables/deployment.md) | No |
| An API key is created in the n8n UI under Settings > n8n API, by a signed-in user. So it needs the owner account to exist. From 2.14.0 keys have scopes on every plan; the watchdog needs `workflow:list` and `execution:list`. | [API authentication docs](https://docs.n8n.io/connect/n8n-api/authentication.md) | Scopes are new |
| `GET /api/v1/workflows` returns every workflow with `settings.errorWorkflow`, `staticData` and `activeVersionId`. `active` still exists but is **deprecated**: "published" means `activeVersionId` is not null. | `dist/public-api/v1/openapi.yml` in the 3.6.8 image; [workflows API docs](https://docs.n8n.io/connect/n8n-api/build-and-run/workflows.md) | Yes |
| `GET /api/v1/executions` filters by `status` (canceled, crashed, error, new, running, success, unknown, waiting), `workflowId`, `startedAfter`, `startedBefore`; `includeData=true` adds the run data. Max 250 per page. Rate limits (HTTP 429) exist from 2.47.0. | Same openapi.yml; [executions API docs](https://docs.n8n.io/connect/n8n-api/build-and-run/executions.md) | `crashed` and date filters are newer |
| The built-in **n8n node** (credential type "n8n API": API key + base URL) lists workflows and executions and returns each API object unchanged. Its execution filter offers only error, success and waiting. Its "Include Execution Details" option is stored internally as `activeWorkflows` but sends `includeData`. | `nodes.json` and `nodes/N8n/v1/*.js` in the image | Not in the docs |
| Trap: in the n8n node, "Return Only Published Workflows" switched **off** sends `active=false`, which returns only **unpublished** workflows. To get all workflows, leave the filter out. The watchdog does that. | `nodes/N8n/v1/WorkflowDescription.js` | Not in the docs |
| When an n8n-node step fails and "On Error: Continue" is set, n8n 3.6.8 passes the step's **input** item on, without an `error` field. The watchdog treats an item that does not look like an API object as a failed read. | Seen in a real run on the throwaway instance (see "Verified" below) | Not in the docs |
| Successful and failed executions are saved by default (`EXECUTIONS_DATA_SAVE_ON_SUCCESS=all`, `..._ON_ERROR=all`) and pruned after 336 hours (14 days) or 10,000 executions. | [executions variables](https://docs.n8n.io/deploy/host-n8n/configure-n8n/basic-configuration/use-environment-variables/executions.md) | No |

### Workflow files and the command line

| Fact | Source | Differs? |
| --- | --- | --- |
| A workflow file is JSON with `name`, `nodes`, `connections`, `settings`, and optionally `id`, `active`, `pinData`, `meta`, `tags`. Each node has `id`, `name`, `type`, `typeVersion`, `position`, `parameters`, optionally `credentials`, `disabled`, `onError`, `alwaysOutputData`, `executeOnce`, `retryOnFail`. `continueOnFail` is deprecated in favour of `onError`. | [workflows API docs](https://docs.n8n.io/connect/n8n-api/build-and-run/workflows.md); [2.0 breaking changes](https://docs.n8n.io/changelog/v20-breaking-changes.md) | `onError` replaces `continueOnFail` |
| Import: `n8n import:workflow --input=file.json`, or `--separate --input=folder/`. It keeps the file's IDs and overwrites a workflow with the same ID. `--activeState` defaults to `false`, which **unpublishes** every imported workflow, including one that was published before the re-import ("Deactivating workflow ..."). Files in subfolders are ignored. | `n8n import:workflow --help` in 3.6.8; [CLI docs](https://docs.n8n.io/deploy/host-n8n/configure-n8n/use-the-command-line.md); seen on the throwaway instance | Yes: `--activeState` is new |
| Publish: `n8n publish:workflow --id=<ID>`; unpublish: `n8n unpublish:workflow --id=<ID>`. `update:workflow --active=true` is deprecated since 2.0. | `n8n publish:workflow --help`; CLI docs | Yes |
| Publishing is refused while an enabled node lacks a required credential ("Missing required credential: slackApi"). Disabled nodes are not checked. | Seen on the throwaway instance | Not in the docs |
| Publishing is refused while a workflow calls a sub-workflow that is not published ("Please publish all referenced sub-workflows first"). | Seen on the throwaway instance | Yes, new |
| `n8n execute --id=<ID>` runs a workflow once, but only from a Manual Trigger or "When Executed by Another Workflow" node. Inside a container already running n8n it needs `N8N_RUNNERS_BROKER_PORT` set to a free port. | Seen on the throwaway instance | Not in the docs |
| In 3.0 the Cron and Interval nodes were removed; use Schedule Trigger. Self-hosting is Docker only. | [3.0 breaking changes](https://docs.n8n.io/changelog/v30-breaking-changes.md) | Yes |

### Sub-workflows, settings and memory

| Fact | Source | Differs? |
| --- | --- | --- |
| In production, a parent workflow runs the **published** version of a sub-workflow, and fails with "Workflow is not active and cannot be executed" if it is not published. Manual test runs use the unpublished draft. So Send alert must be published, and after editing it you must publish again. | Code `workflow-execute-additional-data.js` (`getPublishedWorkflowData`, `isManualOrChatExecution`) | Yes |
| "When Executed by Another Workflow" input modes: define fields, JSON example, accept all data. "Execute Sub-workflow" source: database (by ID or from list) or parameter; "Wait for sub-workflow completion" option. Local File and URL sources were removed in 3.0. | [trigger docs](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.executeworkflowtrigger.md); [node docs](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.executeworkflow.md); 3.0 breaking changes | Yes |
| `$env` is blocked in expressions and Code nodes by default (`N8N_BLOCK_ENV_ACCESS_IN_NODE=true` since 2.0). | [security variables](https://docs.n8n.io/deploy/host-n8n/configure-n8n/basic-configuration/use-environment-variables/security.md) | Yes |
| Custom Variables (`$vars`) are not in the Community edition. | [$vars docs](https://docs.n8n.io/build/code-in-n8n/cookbook/built-in-methods-and-variables-examples/vars.md); [Community features](https://docs.n8n.io/deploy/host-n8n/community-edition-features.md) | No |
| Workflow static data (`$getWorkflowStaticData('global')`) is saved after every non-manual run, **even a failed one**, and never after a manual test run. The docs call it experimental. The watchdog keeps its "what is already open" memory there. | Code `execution-lifecycle/execution-lifecycle-hooks.js`; [static data docs](https://docs.n8n.io/build/code-in-n8n/cookbook/built-in-methods-and-variables-examples/getworkflowstaticdata.md) | No |
| A Schedule Trigger runs only while the workflow is published. Timezone: the workflow's, else `GENERIC_TIMEZONE`. | [Schedule Trigger docs](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.scheduletrigger.md) | "Published", not "active" |
| Node versions used, all present in 3.6.8: Schedule Trigger 1.2, Code 2, Edit Fields (Set) 3.4, If 2.2, Switch 3.2, HTTP Request 4.2, n8n 1, Google Sheets 4.7, Execute Sub-workflow 1.2, Execute Workflow Trigger 1.1, Telegram 1.2, Slack 2.3, Send Email 2.1, Stop and Error 1, Error Trigger 1. | `nodes.json` in the image | - |

### What can be done without an owner account

| Action | Works without an account? |
| --- | --- |
| Import workflow files with the CLI | Yes (shown below) |
| List, export, publish and unpublish with the CLI | Yes (shown below) |
| Run a workflow once with `n8n execute` | Yes, if it starts with a Manual Trigger |
| Have the running server fire Schedule Triggers and error workflows | Yes, once published with the CLI |
| Create credentials, an API key, or open the editor | No: the editor shows "Set up owner account" first |

## Watchdog requirements and the checks that cover them

The requirements come from [ARCHITECTURE.md, "Watchdog requirements"](../docs/ARCHITECTURE.md#watchdog-requirements). Step names are the node names in [watchdog.json](workflows/reliability/watchdog.json). Each problem has a key. The watchdog alerts when a key first appears and when it disappears.

| Requirement | Check | Steps | Alert key | When it alerts |
| --- | --- | --- | --- | --- |
| A run can finish "successful" after processing zero items. Check outputs, not only status. | For each workflow named in `WATCH_OUTPUTS`, read its successful runs since the last watchdog run, with run data. Count the items the named node produced (`"*"` means the last node that ran). Zero is a problem. If the run data cannot be read, it says so (`empty_check_blind:<id>`) instead of passing. | Get recent executions (Include Execution Details on) > Evaluate checks | `empty_success:<workflow id>` | Next watchdog run after the empty run (≤ 5 min). Clears after a later successful run with items. |
| The error handler only fires if it is active (published). | Find the workflow named `ERROR_HANDLER_NAME`. Alert if it is missing, duplicated, not published, or has no enabled Error Trigger. | Get all workflows > Evaluate checks | `eh_missing`, `eh_duplicate`, `eh_unpublished`, `eh_no_trigger` | ≤ 5 min |
| Each workflow must have the error handler set. | Every published workflow except the error handler itself, and any named in `EXEMPT_FROM_ERROR_HANDLER`, must have `settings.errorWorkflow` equal to the error handler's ID. | Get all workflows > Evaluate checks | `eh_not_attached:<workflow id>` | ≤ 5 min |
| (Backstop) The error handler did not report a failure. | Failed runs of workflows without a working error handler, and every `crashed` run (n8n died mid-run, which never reaches the error handler), since the last watchdog run. | Get recent executions > Evaluate checks | `failed_runs:<workflow id>` | ≤ 5 min |
| (Backstop) A run is hung. | Any run still `running` or `new` after `LONG_RUNNING_MINUTES`. | Get recent executions > Evaluate checks | `long_running:<workflow id>` | 15 to 20 min after it started |
| A workflow whose trigger has died produces no executions at all. Alert when an expected run is missing. | For each workflow in `EXPECTED_RUNS` (name: most minutes allowed between runs): alert if it does not exist, is not published, or its last non-manual run is older than that. Also warns if the workflow discards successful runs, which would blind this check. | Get all workflows, Get recent executions > Evaluate checks | `expected_missing:<name>`, `not_published:<id>`, `missed_run:<id>`, `missed_run_blind:<id>` | Within 5 min of the allowed gap running out |
| A ticket stuck in `processing` for more than a few minutes is a failure. | Read `Tickets` rows whose `status` is `processing`. The watchdog remembers when it first saw each one in that state. It alerts after `STUCK_MINUTES` (10). It measures from "first seen" rather than `received_at`, because a retry puts an old ticket back into `processing`. | Read tickets in processing > Evaluate checks | `stuck:<ticket_id>` | 10 to 15 min after the ticket entered `processing` |
| The agent service is down. (Brief) | `GET AGENT_HEALTH_URL` (`http://agent:8000/health`), 5 s timeout, one retry after 3 s. Anything but HTTP 200 with `{"status": "ok"}` is down. | Check agent service > Evaluate checks | `agent_down` | ≤ 5 min |
| If n8n itself is down, nothing inside it can alert. Send a heartbeat to an outside service. | The last step pings `HEARTBEAT_URL`. The outside service alerts the owner when pings stop. Pings are only sent after the run's alert, if any, went out. So silence also means "the watchdog stopped" or "alerts are failing". The heartbeat is withheld on purpose when Send alert is not published. | Heartbeat set up? > Ping heartbeat | Raised by the outside service | Its check period plus grace time, for example 5 + 10 = 15 min |
| (Self-check) The watchdog cannot see. | API unreadable (`n8n_api`, `n8n_api_executions`), Sheet unreadable (`sheet_unreadable`), Send alert unpublished (`send_alert_unpublished`), heartbeat or Sheet not configured (`gap_heartbeat`, `gap_stuck_check`). Earlier problems it can no longer check stay open instead of being reported as fixed. | Evaluate checks | as listed | ≤ 5 min |

How "alert once, then on clear" works: the watchdog keeps the set of open problems in its static data. Each run sends **one** message listing new problems and cleared problems, or nothing if neither changed. If that message fails to send, the copy is kept and repeated at the top of the next run's message. Static data is only saved for scheduled runs, so a manual test run always reports every current problem as new and remembers nothing.

## Owner checklist

Do these in order. Nothing here is done for you, because each step needs your account or your choice.

1. **Create the n8n owner account.** Open http://localhost:5678 and fill in "Set up owner account".
2. **Import the four workflows**, keeping their IDs. From the project folder, with n8n running:

   ```powershell
   docker compose cp n8n/workflows/reliability n8n:/tmp/reliability
   ```

   ```powershell
   docker compose exec n8n n8n import:workflow --separate --input=/tmp/reliability
   ```

   It should print "Successfully imported 4 workflows." Re-importing later **unpublishes** the workflows it overwrites (it prints "Deactivating workflow ..."), so publish them again afterwards (step 8).

   Importing through the editor (Import from file) also works, but n8n may give the workflows new IDs. If so, open each "Send alert" / "Send report" step and pick "DeskPilot - Send alert" again, and set each workflow's Error workflow again (step 6).
3. **Create the credentials** listed above in n8n (Overview > Credentials > Create). For "DeskPilot n8n API", first create an API key under Settings > n8n API, and use the base URL `http://localhost:5678/api/v1`. That is n8n talking to itself inside its own container. Give the key at least the `workflow:list` and `execution:list` scopes.
4. **Choose the alert channel.** In "DeskPilot - Send alert" > Settings, set `ALERT_CHANNEL` and its `REPLACE_ME_` values. Give that channel's node its credential. Disable the other two channel nodes. Use `log` until a channel is chosen: alerts then appear only in that workflow's Executions list.
5. **Set up the outside heartbeat.** Create a check at a hosted service that alerts when pings stop, such as healthchecks.io, Better Stack or Cronitor. It must run **outside this computer**: a monitor on the same machine dies with it. Settings: period 5 minutes, grace 10 minutes, alerts to your phone or email. Paste its ping URL into the watchdog's `HEARTBEAT_URL`. A push heartbeat is used because n8n is bound to 127.0.0.1, so no outside monitor can reach it to poll.
6. **Attach the error handler to every workflow.** For each workflow except the error handler itself, including the ticket workflows from `n8n/workflows/tickets/`: open it > Settings > Error workflow > "DeskPilot - Error handler" > Save > Publish. The three reliability workflows already have it set. The watchdog will list any you missed.
7. **Fill in the watchdog and report Settings.** `SHEET_ID` in both, the minutes in the weekly report, and in the watchdog:
   - `EXPECTED_RUNS`: add each workflow that must run on a timer. It already holds the weekly report (10140 minutes = one week plus an hour). Add the email intake workflow if it polls a mailbox, with a gap of a few polling intervals. Do **not** add workflows that run only when a customer writes, unless you also accept an alert on quiet days.
   - `WATCH_OUTPUTS`: add the ticket workflows, for example `{"DeskPilot - Process ticket": "*"}`. Better, name the step that writes the Sheet row instead of `"*"`.
8. **Publish in this order.** n8n refuses to publish a workflow that calls an unpublished sub-workflow.
   1. DeskPilot - Send alert
   2. DeskPilot - Error handler
   3. The ticket workflows
   4. DeskPilot - Watchdog
   5. DeskPilot - Weekly report

   Or from the command line, one at a time: `docker compose exec n8n n8n publish:workflow --id=dpRelSendAlert01`, then `dpRelErrHandler1`, `dpRelWatchdog001`, `dpRelWeeklyRpt01`.
9. **Run the test plan below** and keep the alerts as evidence.

After any later edit to Send alert or the Error handler, **publish again**. Production runs use the published version.

## Test plan: prove each alert fires

Run these after the checklist. "Within N minutes" assumes the 5-minute watchdog. Keep a screenshot of each alert.

| # | What to do | What should happen |
| --- | --- | --- |
| 1 | Run "DeskPilot - Send alert" from the editor with test input (title "Test", severity "info"). | One message arrives on your channel. |
| 2 | Publish the watchdog and wait 5 minutes. | A first alert lists any problems still open (for example a workflow without the error handler). Fix them; the next run sends "cleared". Then silence while all is well. |
| 3 | Make a scratch workflow: Schedule Trigger (every minute) > Stop and Error. Set its Error workflow to the error handler and publish it. | Within 1 to 2 minutes, one "Run failed" alert with the workflow name, failed node, error text and a link that opens the run. Later identical failures within 10 minutes are not sent. Unpublish it afterwards. |
| 4 | Leave the scratch workflow from test 3 published, without the error handler attached. | Within 5 minutes: "... has no error handler attached" and "... had N failed or crashed run(s) the error handler did not report". Unpublish or delete it: "cleared" within 5 minutes. |
| 5 | `docker compose stop agent` | Within 5 minutes: "Agent service is down". No repeat while it stays down. `docker compose start agent`: "cleared" within 5 minutes. |
| 6 | Unpublish "DeskPilot - Error handler". | Within 5 minutes: "Error handler is not published". Publish it again: "cleared". |
| 7 | Unpublish "DeskPilot - Weekly report", or set its `EXPECTED_RUNS` gap to 1 minute. | Within 5 minutes: "... is not published" or "... has not run for N minutes". Undo: "cleared". |
| 8 | In the Sheet, set one test ticket's `status` to `processing`. | 10 to 15 minutes later: "Ticket T-... is stuck in processing". Set it back: "cleared". |
| 9 | Make a scratch workflow that ends in a step returning no items (for example a Filter that removes everything). Add it to `WATCH_OUTPUTS` and `EXPECTED_RUNS`, publish it on a schedule. | Within 5 minutes of a run: "... finished successful but produced nothing". |
| 10 | `docker compose stop n8n` | After the heartbeat service's period plus grace (for example 15 minutes), the outside service alerts you. `docker compose start n8n`: it reports the check is up again. |
| 11 | Set `ALERT_CHANNEL` to `REPLACE_ME_ALERT_CHANNEL` and publish Send alert, then cause test 5. | The watchdog run fails at "Send alert" (visible in Executions) and sends no heartbeat, so the outside service alerts within its grace time. Restore the channel: the next watchdog message starts with the alert that could not be delivered. |
| 12 | Run "DeskPilot - Weekly report" from the editor. | A report arrives. Until the minutes are set, hours saved says "Not calculated". |

## What was verified, and what was not

Verified on 2026-12-20, on a throwaway container `deskpilot-n8n-scratch-rel` (image `docker.io/n8nio/n8n:3.6.8`, volume `deskpilot_n8n_scratch_rel`, port `127.0.0.1:5691`), with **no owner account and no credentials**. The container and volume were removed afterwards. The owner's `deskpilot` project and its volume were not touched.

| Claim | Verified? | How |
| --- | --- | --- |
| All four files are valid JSON | Yes | `JSON.parse` on each file |
| All four import into n8n 3.6.8 without error | Yes | `n8n import:workflow --input=...` printed "Successfully imported 1 workflow." for each, exit 0. The checklist's folder command, `n8n import:workflow --separate --input=<folder>`, printed "Successfully imported 4 workflows." |
| n8n stores them exactly as written: same IDs, names, settings, nodes, parameters, connections | Yes | `n8n list:workflow`, then `n8n export:workflow --all` and a field-by-field comparison: identical |
| Every node type and version exists in 3.6.8 | Yes | `nodes.json` from the image, and a clean import |
| Import works without an owner account | Yes | `/rest/settings` showed `showSetupOnFirstLoad: true` throughout |
| Send alert cannot be published while channel nodes lack credentials; it can once unused nodes are disabled | Yes | `n8n publish:workflow`: "Missing required credential: slackApi ... smtp"; then published after disabling (in a scratch copy set to `log`) |
| The error handler cannot be published before Send alert | Yes | "Please publish all referenced sub-workflows first" |
| A failing production run fires the error handler, which sends one alert with workflow, node, error and link | Yes | Scratch workflow failing every minute, published: executions `trigger/error` > `DeskPilot - Error handler` mode `error` > `DeskPilot - Send alert`. The alert text held the workflow name, "Failed node: Call agent (simulated failure)", the error, and `http://localhost:5678/workflow/dpRelTestFail002/executions/5` |
| An identical failure within 10 minutes is counted, not re-sent | Yes | The second failure ran the error handler, but no Send alert execution followed |
| The watchdog's logic runs inside n8n's Code sandbox, alerts on new problems, stays quiet on repeats, and keeps memory between runs | Yes | Scratch copy with an added Manual Trigger, run 3 times with `n8n execute` (mode `cli`, which saves static data). Run 1: 4 new problems (API unreadable, agent down because no agent runs there, heartbeat and Sheet not set up), one alert sent through Send alert, marked delivered, no heartbeat. Runs 2 and 3: no alert |
| The weekly report runs and names its gaps instead of inventing figures | Yes | Scratch copy run with `n8n execute`: report sent, three gaps listed, hours "Not calculated" |
| Every watchdog rule (agent down and back, error handler missing, unpublished or unattached, Send alert unpublished, empty success, missed run, crashed run, hung run, stuck ticket, API failure not clearing earlier problems, placeholders, repeating an undelivered alert), the error handler's two payload shapes, Send alert routing, and the report's figures and hours | Yes, offline | 28 scenario checks that read the Code steps straight from the JSON files, with a fake `$()` and static data: `node n8n/workflows/reliability/tests/check-code-nodes.js` prints "28 checks passed" |
| The n8n node returns workflow objects with `settings`, `staticData`, `activeVersionId` | Partly | API spec in the image lists them as returned; the node's source passes items through unchanged. Not seen live: that needs an API key, so an account |
| Execution run data from `includeData=true` has `resultData.runData` as an object (needed for the empty-run check) | No | Needs an API key. If the shape differs, the watchdog raises "Cannot see the output of ... runs" instead of passing silently |
| Reading the Tickets sheet with a status filter | No | Needs a Google account and the Sheet |
| Telegram, Slack and email delivery | No | Needs a channel choice and credentials. The message text was checked, including HTML escaping for Telegram |
| The outside heartbeat ping and the outside service's alert | No | Needs the outside service account |
| `http://agent:8000/health` reachable from n8n on the compose network | No | The owner's `deskpilot` project was not started. The service and compose file say it is |
| The schedule triggers fire on the owner's instance at 5 minutes and Monday 08:00 | No | The real watchdog cannot be published without credentials. The scheduler itself was shown working by the scratch "every minute" workflow |
| Real timings in the test plan | No | Owner to measure with the test plan |

## Known limits

- **The watchdog can only see what n8n saved.** If a workflow is set not to save successful runs, the missed-run and empty-run checks are blind for it. The watchdog warns about this.
- **Empty-run detection needs a hint.** Nothing in n8n says how many items a workflow *should* produce. The watchdog checks only the workflows you list in `WATCH_OUTPUTS`, at the step you name.
- **Event-driven workflows have no expected rhythm.** A form or webhook intake that is quiet on a quiet day looks the same as one whose trigger died. Only timer and polling workflows belong in `EXPECTED_RUNS`. A synthetic test ticket would close this gap. It would change the intake workflows, which belong to another part.
- **Stuck-ticket timing** is measured from when the watchdog first saw the ticket in `processing`, so detection takes `STUCK_MINUTES` plus up to one watchdog interval. A `status_changed_at` column in the Sheet would make it exact. That is a change to the Sheet scripts, not made here.
- **Static data is experimental** in n8n's own words. If it is lost, the watchdog treats every current problem as new once. That means one extra alert, never a missed one.
- **Suppressed repeats** in the error handler are mentioned only when the same failure comes back after the window. A failure that repeats a few times and then stops is reported once, with no count.
- **Health means liveness.** `/health` shows the agent service answers. It does not show the model provider works. A failing pipeline shows up as failed Process ticket runs, which the error handler reports.
- **Execution history is pruned** after 14 days by default. A gap in `EXPECTED_RUNS` longer than that cannot be checked.
