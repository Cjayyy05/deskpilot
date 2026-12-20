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

## Not tested outside Google Sheets

The Node tests cover every plain function, and run the Apps Script-only files against fakes we wrote ourselves (`test/fake-gas.js`). The fakes copy the method names in Google's reference, so the tests prove the control flow, not how Google behaves. Check these first, in a real Sheet:

1. **The formulas.** `Approvals!A2` uses `QUERY`. `Daily!A1` uses `LET`, `MAP`, `LAMBDA`, `HSTACK`, `REGEXMATCH`, `SEQUENCE` and `QUERY`. Their text is tested, but no spreadsheet has worked them out. Check that the `Daily` tab shows rows once `Tickets` has data, and that the header still shows when `Tickets` is empty.
2. **Permissions.** That the three scopes are enough. Most likely failure: alerts need `script.container.ui` after all.
3. **The approver email.** That `Session.getActiveUser().getEmail()` returns the email of an editor who is not the owner, on Gmail accounts. If it comes back blank, every action is refused with a clear message, and this needs a decision (see the report).
4. **Reaching n8n.** Apps Script runs on Google's servers, so it cannot reach `localhost:5678`. n8n needs a public https address. The request has never been sent to a real n8n.
5. **Setup on a real spreadsheet.** Renaming the first tab, `insertSheet`, `setDataValidation` with `setHelpText`, warning-only protection on the view tabs, `insertRowsAfter`. Also check that running setup twice leaves the Sheet the same.
6. **The menu.** That `onOpen` adds it, that the first click asks for permission, and that the Yes/No question and the result message show.
7. **The selection.** `getActiveRangeList()` with one cell, a row, several rows, and Ctrl-click areas.
8. **The document lock.** Two people clicking at the same time.
9. **Dates from the Raw import tab.** Real date cells arrive as `Date` objects and are turned into text with `Utilities.formatDate` in the spreadsheet's time zone. The fake handles only UTC.
10. **Writing Cleaned as plain text.** That `setNumberFormat('@')` before `setValues` keeps `2026-10-05` and ids as text.
11. **Data validation and n8n.** The lists warn rather than block. Check that n8n can write a value that is not on the list, and that the cell then shows a warning mark.
12. **Speed.** Each action reads the `ticket_id` column twice. Fine for hundreds of rows. Not measured on thousands.
