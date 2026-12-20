# Clean a messy dataset

The `Raw import` tab holds a dataset exactly as it arrived: extra spaces, dates written five different ways, the same ticket twice, category names spelled many ways. One menu item cleans it into the `Cleaned` tab. The raw tab is never changed, so you can always compare the two or run the cleaning again.

> **Not yet tried in a real Google account.** The cleaning steps were tested on a 60-row sample outside Google Sheets. The import and menu steps below have not been clicked through in a real Sheet.

## 1. Import the data

1. Go to the **Raw import** tab and click cell A1.
2. Open **File > Import > Upload** and pick a CSV file. **(not verified: menu wording)**
3. For **Import location**, choose **Replace current sheet**. Turn off **Convert text to numbers, dates, and formulas** if you see it, so the dates stay exactly as written. **(not verified)**
4. Click **Import data**.

The first row must be the column names. The cleaning recognises common names, such as `Ticket ID`, `Created` or `Date`, `Email`, `Channel`, `Category`, `Subject`, and `Message` or `Body`. Columns it does not recognise are kept, with tidied names.

To practise, use the sample file `apps-script/test/fixtures/raw_tickets.csv`. It has 60 invented tickets with typical mess.

## 2. Run the cleaning

1. Click **DeskPilot > Clean Raw import into Cleaned**.
2. A message lists what was changed. With the sample file it says 60 rows in, 2 blank rows and 8 duplicates removed, and 50 rows written.
3. Go to the **Cleaned** tab.

## What the cleaning does

| Step | Example before | After |
| --- | --- | --- |
| Trims spaces, tabs and invisible characters | `  shipping  ` | `shipping` |
| Removes rows that are completely empty | an empty row | gone |
| Writes every date the same way, year first | `02-Oct-2026 3:30 PM` | `2026-10-02 15:30` |
| | `Oct 1, 2026` | `2026-10-01` |
| | `46300` (a spreadsheet date number) | `2026-10-05` |
| Puts categories into the shop's fixed list | `warranty claim`, `Defect` | `warranty` |
| | `Billing`, `Invoice` | `payment` |
| Writes channels the same way | `Live Chat`, `WEB`, `E-mail` | `chat`, `web_form`, `email` |
| Lower-cases emails | `KWAME.OSEI@EXAMPLE.NET` | `kwame.osei@example.net` |
| Removes rows that are the same once cleaned | the same ticket pasted twice | kept once |

Two columns are added at the end:

- `cleaning_notes` says what to check by hand on that row.
- `source_row` is the row number on the Raw import tab, so you can find the original.

## What it will not guess

When the cleaning is not sure, it keeps the value and writes a note instead of guessing quietly:

- **Dates like `07/10/2026`.** This could be 10 July (US) or 7 October (most other places). The script reads them the US way, because the demo shop is in the US, and notes each one. To read them the other way, the setting is `DESKPILOT_DATES_DAY_FIRST` near the top of the `CleanTab` part of the script. Change `false` to `true`.
- **Dates it cannot read**, such as `yesterday` or `TBD`. These stay as written, with a note.
- **Unknown categories**, such as `legal`. These become `other`, with a note giving the original label.
- **Two different rows with the same ticket id.** Both are kept and both get a note, because only a person can tell which one is right.
- **Time zones.** A time like `08:15Z` keeps its clock time, the zone is dropped, and a note says so.

## Public datasets

If you want a bigger, real-looking dataset than the sample, read the licence first. Two were checked on 20 December 2026:

| Dataset | Licence | Can the demo use it? | Can its rows go in the public repository? |
| --- | --- | --- | --- |
| [bitext/Bitext-customer-support-llm-chatbot-training-dataset](https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset) | CDLA-Sharing-1.0 | Yes, including commercially | Yes, but only under the same licence, with its text or a link, credit to Bitext, and a note on any file you changed. A cleaned copy counts as changed data, so the same rules apply. Charts and counts made from it are free of these rules. Simplest: do not commit its rows; link to it |
| [Tobi-Bueck/customer-support-tickets](https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets) | CC BY-NC 4.0 | Yes, for a non-commercial portfolio, with credit to the author | Allowed with credit for non-commercial use, but anyone reusing the repository commercially could not. Simplest: do not commit its rows; link to it |

Import either one straight into the Sheet. Do not save a copy in the project folder.
