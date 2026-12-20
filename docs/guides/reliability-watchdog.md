# Watchdog: notice when DeskPilot stops working

Some failures make no noise. A workflow switches off. A timer stops. A run says "successful" but did nothing. The AI service stops answering. A ticket sits half-finished. The **DeskPilot - Watchdog** workflow looks for these every 5 minutes and sends you an alert.

It tells you when a problem **starts**, and again when it **clears**. It does not repeat the same alert every 5 minutes.

This guide is for whoever sets up and looks after n8n. No coding is needed.

> **Partly tested.** On 20 December 2026 the watchdog was imported and run on a test copy of n8n 3.6.8. It found the problems it could see there, sent one alert, and stayed quiet on the next runs. Reading the Google Sheet, the n8n API and the outside heartbeat need your accounts, so they were not tried. The test plan in [n8n/RELIABILITY.md](../../n8n/RELIABILITY.md#test-plan-prove-each-alert-fires) shows how to prove each alert yourself.

## What it checks

| It checks that... | You get an alert like... |
| --- | --- |
| the AI agent service answers | "Agent service is down" |
| the error handler exists and is published | "Error handler is not published" |
| every published workflow has the error handler attached | "DeskPilot - Process ticket has no error handler attached" |
| Send alert is published, so alerts can go out at all | (no message can go out, so the heartbeat stops instead) |
| no run failed or crashed without anyone being told | "... had 2 failed or crashed run(s) the error handler did not report" |
| no run is stuck for more than 15 minutes | "... has a run that has been going for over 15 minutes" |
| runs that say "successful" actually produced something | "... finished successful but produced nothing" |
| workflows that should run on a timer did run | "DeskPilot - Weekly report has not run for 10200 minutes" |
| no ticket sits in `processing` for more than 10 minutes | "Ticket T-000123 is stuck in processing" |
| it can read n8n and the Sheet itself | "Watchdog cannot read the n8n API" |

The watchdog runs inside n8n, so it cannot tell you when **n8n itself** is down. For that, it sends a "still alive" signal (a heartbeat) to an outside service every 5 minutes. If the signals stop, that service alerts you.

## Set it up

You need the owner account in n8n first, and **Send alert** and the **Error handler** set up and published. See [Send alert](reliability-send-alert.md) and [Error handler](reliability-error-handler.md).

### 1. Let the watchdog read n8n

1. In n8n, open **Settings > n8n API** and create an API key. Copy it.
2. Open **DeskPilot - Watchdog**. Double-click **Get all workflows**. Under "Credential", create a new **n8n API** credential:
   - Name: `DeskPilot n8n API`
   - API Key: the key you copied
   - Base URL: `http://localhost:5678/api/v1`
3. Open **Get recent executions** and choose the same credential.

### 2. Let the watchdog read the Sheet

1. Double-click **Read tickets in processing**. Under "Credential", create a Google Sheets credential named `DeskPilot Google Sheets` and sign in with the Google account that owns the Sheet.
2. Open the Sheet in your browser. Its address looks like `https://docs.google.com/spreadsheets/d/LONG-ID/edit`. Copy the `LONG-ID` part.

No Google account yet? Right-click **Read tickets in processing** and choose **Deactivate**. The watchdog then sends one warning that the stuck-ticket check is off. Switch the step back on later.

### 3. Set up the outside heartbeat

1. Make a free account at a heartbeat service that runs on the internet, not on this computer. Examples: healthchecks.io, Better Stack, Cronitor.
2. Create a check. Set the period to **5 minutes** and the grace time to **10 minutes**. Choose how it should alert you (email, phone app).
3. Copy the check's **ping URL**.

### 4. Fill in Settings

Double-click the **Settings** step and change:

- `HEARTBEAT_URL`: the ping URL from step 3.
- `SHEET_ID`: the long ID from step 2.
- `EXPECTED_RUNS`: the workflows that must run on a timer, with the most minutes allowed between runs. It starts with the weekly report: `{"DeskPilot - Weekly report": 10140}` (one week plus an hour). Add a mailbox intake if you have one, for example `"DeskPilot - Intake email": 30`. Do not add workflows that only run when a customer writes: on a quiet day they would look broken.
- `WATCH_OUTPUTS`: the workflows that must produce something every time they run "successfully". For example `{"DeskPilot - Process ticket": "*"}`. The `"*"` means "the last step that ran must output at least one item". You can name a step instead, such as the one that writes the Sheet row.

Leave the other values unless you have a reason. `STUCK_MINUTES` (10) is how long a ticket may sit in `processing`.

### 5. Publish

Click **Save**, then **Publish**. Within 5 minutes you get a first alert listing anything already wrong. Fix each one. The next run tells you it cleared.

## Day to day

- **Silence is good.** No message means nothing changed.
- **A 🔴 or 🟠 message** lists what went wrong, with a link. Fix it. You will get a 🟢 "cleared" message once the watchdog sees it is fixed.
- **A message from the heartbeat service** means n8n, the watchdog, or alert sending has stopped. Check that Docker Desktop and n8n are running (`docker compose ps` in the project folder), then look at the watchdog's **Executions** in n8n.
- A message starting "Repeating an alert that could not be delivered" means an earlier alert failed to send. It is shown again so nothing is lost.

## Good to know

- Running the watchdog by hand in the editor reports every current problem as new, every time. Only the 5-minute schedule remembers what it already told you.
- After you edit the watchdog, publish again.
- The watchdog can only see runs that n8n saved. Keep each workflow's "Save successful production executions" setting on its default.
