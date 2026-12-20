/**
 * Apps Script only. The DeskPilot menu and the four ticket actions.
 *
 * Each action: checks the settings, checks the selection, finds the ticket on
 * the Tickets tab, checks its state, asks "are you sure?", then (holding a
 * document lock) reads the row again, checks again, and calls the n8n webhook.
 * n8n sends the reply and updates the row. This file never writes to Tickets.
 *
 * The decisions themselves are in Rules.js, which is tested under Node.
 */

var DESKPILOT_LOCK_WAIT_MS = 10000;

/** Simple trigger: adds the menu when the spreadsheet opens. Needs no permission. */
function onOpen(e) {
  SpreadsheetApp.getUi()
    .createMenu('DeskPilot')
    .addItem('Approve and send', 'deskpilotApprove')
    .addItem('Send edited reply', 'deskpilotSendEdited')
    .addItem('Reject', 'deskpilotReject')
    .addItem('Retry failed ticket', 'deskpilotRetry')
    .addSeparator()
    .addItem('Clean Raw import into Cleaned', 'deskpilotCleanRawImport')
    .addSeparator()
    .addItem('Set up or repair this Sheet', 'deskpilotSetup')
    .addItem('Check settings', 'deskpilotCheckSettings')
    .addToUi();
}

function deskpilotApprove() {
  deskpilotRunAction_('approve');
}

function deskpilotSendEdited() {
  deskpilotRunAction_('edit');
}

function deskpilotReject() {
  deskpilotRunAction_('reject');
}

function deskpilotRetry() {
  deskpilotRunAction_('retry');
}

/** Menu item: Check settings. Shows whether the webhook settings are filled in, never the secret. */
function deskpilotCheckSettings() {
  var ui = SpreadsheetApp.getUi();
  ui.alert('DeskPilot settings', DeskPilotRules.describeSettings(deskpilotReadSettings_()), ui.ButtonSet.OK);
}

function deskpilotRunAction_(action) {
  var ui = SpreadsheetApp.getUi();
  var title = DeskPilotRules.ACTIONS[action].label;
  var result;
  try {
    result = deskpilotPerformAction_(action, ui);
  } catch (err) {
    result = {
      ok: false,
      message:
        'Something went wrong before DeskPilot could finish: ' +
        (err && err.message ? err.message : err) +
        '\n\nCheck the ticket\'s status before trying again.',
    };
  }
  ui.alert(title, result.message, ui.ButtonSet.OK);
}

/**
 * Returns { ok, message }. Every path ends in a message for the user;
 * the webhook is called at most once, and only after every check passed.
 */
function deskpilotPerformAction_(action, ui) {
  var R = DeskPilotRules;
  var S = DeskPilotSchema;

  // 1. Settings.
  var settings = R.checkSettings(deskpilotReadSettings_());
  if (!settings.ok) return settings;

  // 2. Selection.
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sheet = ss.getActiveSheet();
  var rangeList = ss.getActiveRangeList();
  var ranges = rangeList ? rangeList.getRanges() : [];
  if (ranges.length === 0) return { ok: false, message: 'Click a cell in the ticket\'s row first.' };
  var first = ranges[0];
  var selection = R.checkSelection({
    sheetName: sheet.getName(),
    numRanges: ranges.length,
    startRow: first.getRow(),
    numRows: first.getNumRows(),
  });
  if (!selection.ok) return selection;

  // 3. Which ticket. On Approvals the row is a copy, so look it up on Tickets.
  var selectedHeader = sheet.getRange(1, 1, 1, Math.max(sheet.getLastColumn(), 1)).getValues()[0];
  var idCol = S.headerPositions(selectedHeader).ticket_id;
  if (!idCol) {
    return { ok: false, message: 'This tab has no ticket_id column in row 1. Run DeskPilot > Set up or repair this Sheet.' };
  }
  var ticketId = sheet.getRange(first.getRow(), idCol).getValue();

  var tickets = ss.getSheetByName(S.TABS.TICKETS);
  if (!tickets) return { ok: false, message: 'There is no Tickets tab. Run DeskPilot > Set up or repair this Sheet.' };
  var found = deskpilotReadTicket_(tickets, ticketId);
  if (!found.ok) return found;

  // 4. Who is acting, and is the action allowed?
  var approver = R.checkApprover(Session.getActiveUser().getEmail());
  if (!approver.ok) return approver;
  var allowed = R.checkAction(action, found.ticket);
  if (!allowed.ok) return allowed;

  // 5. Are you sure?
  var prompt = R.confirmPrompt(action, found.ticket);
  var answer = ui.alert(prompt.title, prompt.text, ui.ButtonSet.YES_NO);
  if (answer !== ui.Button.YES) return { ok: false, message: 'Cancelled. Nothing was sent.' };

  // 6. Lock, read again (someone may have acted while the question was open), send.
  var lock = LockService.getDocumentLock();
  if (!lock || !lock.tryLock(DESKPILOT_LOCK_WAIT_MS)) {
    return {
      ok: false,
      message: 'Someone else is acting on a ticket right now. Wait a few seconds and try again. Nothing was sent.',
    };
  }
  try {
    var again = deskpilotReadTicket_(tickets, ticketId);
    if (!again.ok) return again;
    var stillAllowed = R.checkAction(action, again.ticket);
    if (!stillAllowed.ok) return stillAllowed;
    if (action === 'edit' && String(again.ticket.final_reply).trim() !== String(found.ticket.final_reply).trim()) {
      return {
        ok: false,
        message: 'The final_reply of this ticket changed while the question was open. Check it and try again. Nothing was sent.',
      };
    }

    var request = R.buildWebhookRequest(action, again.ticket, approver.email, settings);
    var response;
    try {
      response = UrlFetchApp.fetch(request.url, request.params);
    } catch (fetchErr) {
      return { ok: false, message: R.describeFetchError(fetchErr && fetchErr.message ? fetchErr.message : fetchErr, request.url) };
    }
    return R.describeResponse(response.getResponseCode(), response.getContentText(), action, again.ticket.ticket_id);
  } finally {
    lock.releaseLock();
  }
}

/** Find one ticket on the Tickets tab by id. Returns { ok, row, ticket } or a refusal. */
function deskpilotReadTicket_(tickets, ticketId) {
  var R = DeskPilotRules;
  var lastCol = tickets.getLastColumn();
  var lastRow = tickets.getLastRow();
  if (lastCol === 0 || lastRow < 2) return R.checkTicketRows(ticketId, []);
  var header = tickets.getRange(1, 1, 1, lastCol).getValues()[0];
  var idCol = DeskPilotSchema.headerPositions(header).ticket_id;
  if (!idCol) {
    return { ok: false, message: 'The Tickets tab has no ticket_id column. Run DeskPilot > Set up or repair this Sheet.' };
  }
  var ids = tickets
    .getRange(2, idCol, lastRow - 1, 1)
    .getValues()
    .map(function (r) {
      return r[0];
    });
  var where = R.checkTicketRows(ticketId, R.findTicketRows(ids, ticketId));
  if (!where.ok) return where;
  var values = tickets.getRange(where.row, 1, 1, lastCol).getValues()[0];
  return { ok: true, row: where.row, ticket: R.rowToTicket(header, values) };
}
