# Weekly report: what DeskPilot did last week

Every Monday at 08:00, the **DeskPilot - Weekly report** workflow sends you a short summary of the last 7 days:

- how many tickets came in, and from which channel
- how many the AI answered by itself, as a share of all tickets
- how many went to a person, and why (the handoff reasons, most common first)
- how many failed, and how many are still in progress
- what the AI cost, and how long it took per ticket
- what the watchdog raised during the week, and how long each problem lasted
- how many workflow runs failed
- an **estimate** of the hours saved

This guide is for whoever sets up n8n. No coding is needed.

> **Partly tested.** On 20 December 2026 the report was imported and run on a test copy of n8n 3.6.8, without a Google account. It ran, sent its message, and listed what it could not read. The ticket figures need your Google Sheet, so they were not tried with real rows.

## About "hours saved"

The report cannot measure time saved. Nobody times what a person would have spent on a ticket the AI answered. So the report works it out from a number **you** choose:

> hours saved = tickets answered automatically × minutes per ticket ÷ 60

Optionally, it adds tickets where a person sent the AI's draft unchanged, times a smaller number of minutes.

Until you set the minutes, the report says **"Not calculated"**. It does not invent a figure. When you set them, the report prints your assumption next to the figure, so readers know where it came from.

How to choose the minutes: time yourself answering five routine questions (a delivery date, a return address, opening hours). Use the average. Be honest, because this number may end up in a portfolio or a pitch.

## Set it up

You need **Send alert** set up and published first. See [the Send alert guide](reliability-send-alert.md).

1. In n8n, open **DeskPilot - Weekly report**.
2. Double-click **Read all tickets**. Choose the credential `DeskPilot Google Sheets`. If it does not exist yet, see [the watchdog guide](reliability-watchdog.md#2-let-the-watchdog-read-the-sheet).
3. Double-click **Get all workflows** and **Get failed executions**. Choose the credential `DeskPilot n8n API`. If it does not exist yet, see [the watchdog guide](reliability-watchdog.md#1-let-the-watchdog-read-n8n).
4. Double-click **Settings** and change:
   - `SHEET_ID`: the long ID from the Sheet's web address.
   - `MINUTES_SAVED_PER_AUTO_REPLY`: your timed minutes, such as `5`. Leave it as `REPLACE_ME_...` if you have not timed it yet.
   - `MINUTES_SAVED_PER_APPROVED_DRAFT` (optional): minutes saved when a person sends the draft unchanged, such as `2`.
   - `REPORT_DAYS` (7) only if you want a different period.
5. Click **Save**, then **Publish**.

The report uses n8n's timezone. That is `GENERIC_TIMEZONE` in the project's `.env` file. If it is not set, the timezone is UTC, so "08:00" may not be your morning.

## Try it now

Click **Execute workflow** to send a report straight away. It covers the 7 days up to this moment.

## Reading the report

- **Handled automatically** counts tickets whose status is `auto_replied`. Those got the AI's reply with no person involved.
- **Handed to a person** splits into: sent as drafted, sent after edit, rejected, and still waiting.
- **Incidents** come from the watchdog's memory. If the watchdog was not running on its schedule, the report says so.
- **Gaps in this report**, at the end, lists anything it could not read, such as the Sheet or the n8n API. A figure is left out rather than guessed.

Every figure names where it came from: the Tickets tab, the watchdog, or n8n's run history.
