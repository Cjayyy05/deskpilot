# Build the dashboard in Looker Studio

This guide builds the one-page DeskPilot dashboard. It reads the `Daily` and `Tickets` tabs of the Google Sheet and shows seven things:

1. tickets per day
2. share resolved automatically
3. handoff reasons, ranked
4. top ticket categories
5. median reply time
6. cost per ticket
7. a "last updated" time

Looker Studio is free and works in the browser. Reports are built by clicking, so there is no code here. Save screenshots of the finished page into `docs/` for the project write-up.

> **Verified live on 2026-12-20.** Built end-to-end in Looker Studio against the real `Daily` and `Tickets` tabs (42 live tickets, both data sources set to **Owner's credentials**, clean View-mode export saved in [docs/dashboard.png](../dashboard.png)). Note: Looker Studio automatically detected `date` (Date), `received_at`/`sent_at` (Date & Time), and `cost_usd` (Number) without needing `PARSE_DATE`/`PARSE_DATETIME`; adding a `Non-blank categories` filter (`RegExp Match` `.+`) keeps the Top categories bar chart tidy. Public link sharing (`Unlisted`) is gated by reCAPTCHA and should be saved manually in a normal browser.

## Before you start

- The Sheet is set up (see [sheet-setup.md](sheet-setup.md)), and the `Tickets` tab has some tickets in it. With an empty Sheet the charts have nothing to show.
- You are signed in with the project Google account, the one that owns the Sheet.

## 1. Make the report and connect the Daily tab

1. Go to [lookerstudio.google.com](https://lookerstudio.google.com) and click **Create > Report**. **(not verified)**
2. When asked to add data, choose **Google Sheets**. Pick the `DeskPilot tickets` spreadsheet, then the **Daily** worksheet. **(not verified)**
3. Leave **Use first row as headers** ticked. Click **Add**. **(not verified)**
4. Name the report `DeskPilot dashboard` (click the title at the top left).

## 2. Add the Tickets tab as a second data source

1. Click **Add data** in the toolbar. Choose **Google Sheets**, the same spreadsheet, and the **Tickets** worksheet. Click **Add**. **(not verified)**

## 3. Check the field types

Looker Studio guesses a type for each column. Check the ones the charts depend on. Open **Resource > Manage added data sources**, click **Edit** next to a source, and look at the **Type** column. **(not verified: menu names)**

| Source | Field | Type it should be |
| --- | --- | --- |
| Daily | `date` | Date (Year Month Day) |
| Daily | `tickets` | Number |
| Daily | `cost_usd` | Number |
| Tickets | `received_at` | Date & Time |
| Tickets | `sent_at` | Date & Time |
| Tickets | `cost_usd` | Number |

If a date field shows as Text and cannot be switched, add a calculated field instead (see step 4), for example:

- `PARSE_DATE("%Y-%m-%d", date)` for Daily's `date`
- `PARSE_DATETIME("%Y-%m-%d %H:%M:%S", received_at)` for Tickets' `received_at` text such as `2026-11-05 10:12:00`. If the text has no seconds, use `"%Y-%m-%d %H:%M"`.

While editing each data source, set **Data freshness** to **Every 15 minutes**. That is the shortest choice for Google Sheets, and also the default.

## 4. How to add a calculated field

Some charts need a field that is worked out from others. In the data source editor, click **Add a field**, type the name and formula, and click **Save**. **(not verified: button names)** The formulas below use only functions in Google's function list (`SUM`, `CASE`, `DATETIME_DIFF`, `MEDIAN`, `MAX`, `PARSE_DATE`, `PARSE_DATETIME`).

## 5. The charts

Put them on one page, roughly in this order. For each one: **Add a chart**, pick the type, then set the data source, dimension and metric in the panel on the right.

### Tickets per day

- Chart: **Time series**
- Data source: Daily
- Dimension: `date`
- Metric: `tickets`, aggregation **Sum**

### Share resolved automatically

- Chart: **Scorecard**
- Data source: Daily
- Add a calculated field to Daily, called `auto_share`:

  ```text
  SUM(CASE WHEN decision = "auto_reply" THEN tickets ELSE 0 END) / SUM(tickets)
  ```

- Metric: `auto_share`. Set its type to **Percent**.

### Handoff reasons, ranked

- Chart: **Bar chart**
- Data source: Tickets
- Dimension: `handoff_reason`
- Metric: **Record Count**
- Filter: add a filter "Include `decision` Equal to `handoff`"
- Sort: Record Count, descending

### Top ticket categories

- Chart: **Bar chart**
- Data source: Daily
- Dimension: `category`
- Metric: `tickets`, aggregation **Sum**
- Sort: tickets, descending. Show the top 10.

### Median reply time

The reply time is the gap between `received_at` and `sent_at`. Tickets that were never sent (rejected, failed, still waiting) have no `sent_at`, so they are left out.

- Chart: **Scorecard**
- Data source: Tickets
- Add a calculated field to Tickets, called `reply_minutes`:

  ```text
  DATETIME_DIFF(sent_at, received_at, MINUTE)
  ```

- Metric: `reply_minutes`, aggregation **Median**. Label it "Median reply time (minutes)".

If `received_at` or `sent_at` are text, use the parsed fields from step 3 in the formula instead.

### Cost per ticket

- Chart: **Scorecard**
- Data source: Tickets
- Metric: `cost_usd`, aggregation **Average**. Set its type to **Currency (USD)**.

This is the average over tickets whose cost is known. A blank cost means the price of the model was unknown, and blanks are left out of the average. Say so in a note under the scorecard.

### Last updated

Show when the newest ticket arrived:

- Chart: **Scorecard**
- Data source: Tickets
- Metric: `received_at`, aggregation **Max**. Label it "Newest ticket". **(not verified: whether a scorecard can show Max of a date-time; if it cannot, use a table with that one metric)**

Looker Studio also shows when it last fetched the data, at the bottom left of the report.

## 6. Share the dashboard

The finish line is that someone who is not the owner can open the link and see every chart.

1. For each data source, open it in the editor and set **Data credentials** to **Owner's credentials**. Viewers then see the data through your access, without needing access to the Sheet itself. **(Checked in Google's documentation: Owner's credentials lets a viewer without access to the data see the report.)**
2. Click **Share** at the top right. Under link sharing, choose that anyone with the link can **view**. **(not verified: exact wording)**
3. Copy the link. Open it in a private browser window, where you are not signed in, and check that every chart shows data and the "Newest ticket" time is recent.
4. Take a screenshot of the whole page and save it in `docs/` for the README.

## If a chart is empty or shows an error

| What you see | What to check |
| --- | --- |
| Every chart is empty | The Sheet has no tickets yet, or the data source points to the wrong tab |
| Tickets per day shows one point | `date` is Text, not Date. See step 3 |
| Median reply time is blank | No ticket has both `received_at` and `sent_at`, or they are Text. See step 3 |
| "Data Studio can't convert … to a date" | Use the `PARSE_DATE` or `PARSE_DATETIME` fields from step 3 |
| A viewer sees "no access" | Data credentials are set to Viewer's credentials. See step 6 |
