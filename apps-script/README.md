# Sheet scripts

Google Apps Script for the DeskPilot Google Sheet: the setup step, the approval menu, and the cleaning function. Guides for the people who use the Sheet are in [docs/guides/](../docs/guides/).

## What is here

| Path | What it is | Runs in |
| --- | --- | --- |
| `src/Schema.js` | Tab names, the 22 `Tickets` columns, the fixed value lists, setting names | Apps Script and Node |
| `src/Rules.js` | Which action is allowed in which state, selection checks, settings checks, the webhook request, how n8n's answer is explained, header planning, the `Approvals` and `Daily` formulas | Apps Script and Node |
| `src/Cleaning.js` | Each cleaning step: trim, drop blank rows, fix dates, standardise categories (and channels, emails), remove duplicates, flag id clashes | Apps Script and Node |
| `src/Setup.js` | Menu item "Set up or repair this Sheet" | Apps Script only |
| `src/Actions.js` | `onOpen` menu and the four ticket actions | Apps Script only |
| `src/CleanTab.js` | Menu item "Clean Raw import into Cleaned" | Apps Script only |
| `src/appsscript.json` | The manifest: runtime, time zone, permissions | Apps Script |
| `dist/DeskPilot.gs` | All of `src/*.js` joined into one file, for pasting into the editor. Generated | Apps Script |
| `build.js` | Writes `dist/DeskPilot.gs`; `--check` fails if it is stale | Node |
| `test/` | `node --test` tests, fakes of the Google services, the messy sample data | Node |
| `tools/demo-clean.js` | Runs the cleaning steps on a CSV and prints before and after | Node |

## How the code is split

The three Apps Script-only files are thin. They read cells, call a plain function, and act on its answer. Every decision is in a plain function in `Schema.js`, `Rules.js` or `Cleaning.js`, which use no Google service, so they run under Node unchanged.

Apps Script has no modules: all files share one global scope. Each plain file defines one global object (`DeskPilotSchema`, `DeskPilotRules`, `DeskPilotCleaning`) and ends with `if (typeof module !== 'undefined') module.exports = ...`, which does nothing in Apps Script and lets Node `require` it. A file that needs another looks it up when a function runs, not when the file loads, so the order of files in the editor does not matter. `test/appsscript.test.js` loads the files in reverse order to prove it.

## Commands

Run these from the `apps-script` folder. They need Node 22 or later and no packages.

| What | Command |
| --- | --- |
| Run all tests | `node --test "test/*.test.js"` |
| Rebuild the single paste-in file | `node build.js` |
| Check the paste-in file is current | `node build.js --check` |
| Show the cleaning before and after | `node tools/demo-clean.js` (add a CSV path, or `--day-first`) |

Do not run a bare `node --test` from the repository root: it would also pick up JavaScript in other folders, such as the tau-bench checkout.

## Permissions the manifest asks for

| Scope | Why |
| --- | --- |
| `https://www.googleapis.com/auth/spreadsheets.currentonly` | Read and write the one spreadsheet the script is attached to. Not `spreadsheets`, which would cover every Sheet the user can open |
| `https://www.googleapis.com/auth/script.external_request` | `UrlFetchApp`, to call the n8n webhook |
| `https://www.googleapis.com/auth/userinfo.email` | `Session.getActiveUser().getEmail()`, to record who approved |

Not asked for, and why:

- `script.container.ui`. The Apps Script reference lists it only for dialogs and sidebars (`showModalDialog`, `showSidebar` and similar). `Ui.alert` and `Ui.createMenu` list no scope, and the script uses only those. If Google refuses the alerts, add this scope first.
- Script Properties and `LockService`. Their reference pages list no scope.
- `urlFetchWhitelist`. The webhook address is a setting, so it cannot be written into the manifest. The docs say the allowlist is needed only for versioned deployments, and this script is used from a menu, not deployed.

## Facts checked on 2026-12-20

Read from developers.google.com that day:

- Simple triggers such as `onOpen` cannot use services that need authorization and must finish within 30 seconds. They can add a custom menu. A function run from a custom menu runs with the user's authorization. ([triggers](https://developers.google.com/apps-script/guides/triggers), [menus](https://developers.google.com/apps-script/guides/menus))
- `UrlFetchApp.fetch` takes `method`, `contentType`, `payload`, `headers`, `muteHttpExceptions`, `followRedirects`, `validateHttpsCertificates`, `escaping` and `timeoutSeconds` (default 360). It works over http as well as https. Scope `script.external_request`. Consumer accounts get 20,000 calls a day. ([UrlFetchApp](https://developers.google.com/apps-script/reference/url-fetch/url-fetch-app), [quotas](https://developers.google.com/apps-script/guides/services/quotas))
- Script Properties are set in the editor under Project Settings, Script Properties, "Add script property". ([properties guide](https://developers.google.com/apps-script/guides/properties))
- Leaving out `runtimeVersion` gives the old Rhino runtime, so the manifest sets `"V8"`. ([manifest](https://developers.google.com/apps-script/manifest))
- `getEmail()` returns a blank string when policy hides the user's identity. Simple triggers are one such case. Menu clicks are not on the documented list, but the docs do not promise the email for two separate Gmail accounts. ([Session](https://developers.google.com/apps-script/reference/base/session))
- `LockService.getDocumentLock().tryLock(ms)` returns true or false. ([Lock](https://developers.google.com/apps-script/reference/lock/lock))
- `requireValueInList(values, showDropdown)` and `setAllowInvalid(true)` give a warning, not a block. ([DataValidationBuilder](https://developers.google.com/apps-script/reference/spreadsheet/data-validation-builder))

## Verified in a real Google Sheet vs. not yet tested

Verified live on 2026-12-20 in a real Google Sheet with 42 tickets:

1. **The formulas:** `Approvals!A2` (`QUERY`) worked out of the box. Testing `Daily!A1` live uncovered a real Google Sheets quirk: `Tickets!A2:A <> ""` inside `LET()` evaluated in scalar (1×1) mode rather than array mode, causing `FILTER` to fail with a range-size mismatch (and `IFERROR` to display headers only). Wrapping `keep` in `ARRAYFORMULA(...)` and coercing `cost_usd` to numeric via `MAP(..., LAMBDA(c, IF(ISNUMBER(c), c, IFERROR(VALUE(c), 0))))` fixed `Daily!A1` live (populating 18 aggregated rows across 42 tickets).
2. **Permissions & menu:** The three scopes in `src/appsscript.json` (`spreadsheets.currentonly`, `script.external_request`, `userinfo.email`) were sufficient — `onOpen`, `Ui.alert`, `Check settings`, `Set up or repair this Sheet`, and `Approve and send` all ran without needing `script.container.ui`.
3. **Approver email & reaching n8n:** `Session.getActiveUser().getEmail()` returned the signed-in Gmail owner's email, and `UrlFetchApp.fetch` reached local Docker n8n over a public `cloudflared` HTTPS tunnel, updating the approved ticket row to `approved_sent` with `approver` and `sent_at` and removing it from `Approvals`.
4. **Idempotent setup:** Running `DeskPilot > Set up or repair this Sheet` on an already-populated 42-row spreadsheet preserved all ticket data, verified headers and drop-downs, and rebuilt `Approvals` and `Daily`.

Still not yet verified in a real Google Sheet:

- `Session.getActiveUser().getEmail()` for a second consumer Gmail editor who is not the spreadsheet owner.
- `Clean Raw import into Cleaned` on real `Date` cells in Google Sheets (verified via Node CLI `tools/demo-clean.js`).
- Concurrent `LockService` contention between two people clicking at the same moment, and performance on thousands of rows.
