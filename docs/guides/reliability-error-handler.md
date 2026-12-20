# Error handler: get told when a workflow fails

When any DeskPilot workflow fails, for example the agent service does not answer while a ticket is being processed, the **DeskPilot - Error handler** workflow sends you one alert. It says which workflow failed, at which step, what the error was, and gives a link to that run in n8n.

This guide is for whoever sets up n8n. No coding is needed.

> **Tested on a copy of n8n 3.6.8 on 20 December 2026**, with a workflow made to fail every minute. The alert came through with the workflow name, the failed step, the error and a working link. Delivery to a real phone was not tried, because no alert channel was chosen yet.

## Two things n8n will not tell you

1. **The error handler must be published.** If it is not, n8n skips it quietly. Nothing fails, and nothing is sent.
2. **Each workflow must be told to use it.** There is no "use for everything" switch in n8n. A workflow you forget is a workflow whose failures nobody hears about.

The watchdog checks both every 5 minutes and alerts you if either is wrong. See [the watchdog guide](reliability-watchdog.md).

## Set it up

1. Set up **DeskPilot - Send alert** first, and publish it. See [the Send alert guide](reliability-send-alert.md). n8n will not publish the error handler until Send alert is published.
2. Open **DeskPilot - Error handler** and click **Publish**.
3. Attach it to every other workflow. For each workflow in n8n **except the error handler itself**:
   1. Open the workflow.
   2. Open its **Settings** (the "..." menu at the top right, then **Settings**).
   3. Find **Error workflow** and choose **DeskPilot - Error handler**.
   4. Click **Save**, close Settings, then click **Publish** again.

   The three other reliability workflows (Send alert, Watchdog, Weekly report) already have it set. Do it for the ticket workflows: the intake workflows, Process ticket and Send approved reply.
4. Wait 5 minutes for the watchdog. If it reports "... has no error handler attached", that workflow was missed. Repeat step 3 for it.

## What an alert looks like

```text
🔴 DeskPilot Run failed: DeskPilot - Process ticket

Workflow: DeskPilot - Process ticket (id ...)
Failed node: Call agent
Error: Request failed with status code 503
Execution: 231 (mode webhook)
Further identical failures in the next 10 minutes will be counted, not sent.

From: DeskPilot - Error handler
Open: http://localhost:5678/workflow/.../executions/231
```

If a workflow's **trigger** fails, for example the mailbox login is refused, the title says "Trigger failed". That workflow may receive nothing until you fix it and publish it again.

## Fewer messages when one thing breaks many times

If the agent service is down and 30 tickets arrive, 30 runs fail. You get **one** alert, not 30. The same failure (same workflow, same step, same error) within 10 minutes is counted, not sent again. When that failure comes back after the 10 minutes, the next alert says how many repeats you did not see.

To change the 10 minutes, open the error handler's **Settings** step and change `REPEAT_WINDOW_MINUTES`. `0` sends every single failure.

## What it does not catch

The error handler only hears about runs that **fail**. These need the watchdog instead:

- A run that says "successful" but did nothing.
- A workflow that is switched off, or whose timer has stopped, so it never runs at all.
- A run that n8n itself lost because n8n crashed.
- n8n being down completely. Only the outside heartbeat can catch that.
- Tests you run by hand in the editor. n8n never sends those to the error handler.

## Testing it yourself

1. Make a new workflow with two steps: **Schedule Trigger** (every 1 minute), then **Stop and Error** (any message).
2. In its Settings, set **Error workflow** to **DeskPilot - Error handler**. Save and publish.
3. Within about 2 minutes, a "Run failed" alert should arrive. Click its link: it should open the failed run.
4. **Unpublish or delete the test workflow**, or it fails every minute.
