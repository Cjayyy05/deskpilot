/**
 * Apps Script only. Turns an empty spreadsheet into the DeskPilot Sheet, or
 * repairs one that exists. Safe to run again:
 *   - existing tabs, rows and columns are never deleted, moved or renamed
 *     (except an empty, untouched first tab, which becomes "Tickets");
 *   - missing Tickets columns are added at the end;
 *   - Approvals and Daily are views made of formulas, so they are rebuilt;
 *   - Raw import is never written to.
 * The plain logic lives in Rules.js and Schema.js, which are tested under Node.
 */

var DESKPILOT_MIN_TICKET_ROWS = 1000;
var DESKPILOT_HEADER_BACKGROUND = '#1f3a5f';
var DESKPILOT_HEADER_FONT = '#ffffff';

/** Menu item: Set up or repair this Sheet. */
function deskpilotSetup() {
  var ui = SpreadsheetApp.getUi();
  try {
    var result = deskpilotSetupSpreadsheet_(SpreadsheetApp.getActiveSpreadsheet());
    ui.alert('DeskPilot setup', result.lines.join('\n'), ui.ButtonSet.OK);
  } catch (err) {
    ui.alert(
      'DeskPilot setup',
      'Setup stopped with an error: ' + (err && err.message ? err.message : err),
      ui.ButtonSet.OK
    );
  }
}

/** Does the work. Returns { ok, lines }. Separate from the menu so tests can call it. */
function deskpilotSetupSpreadsheet_(ss) {
  var S = DeskPilotSchema;
  var R = DeskPilotRules;
  var lines = [];

  // An empty, untouched first tab becomes Tickets instead of being left behind.
  var sheets = ss.getSheets();
  if (
    !ss.getSheetByName(S.TABS.TICKETS) &&
    sheets.length === 1 &&
    sheets[0].getLastRow() === 0 &&
    sheets[0].getLastColumn() === 0
  ) {
    lines.push('Renamed the empty tab "' + sheets[0].getName() + '" to "' + S.TABS.TICKETS + '".');
    sheets[0].setName(S.TABS.TICKETS);
  }

  S.TAB_ORDER.forEach(function (name) {
    if (!ss.getSheetByName(name)) {
      ss.insertSheet(name);
      lines.push('Created the "' + name + '" tab.');
    }
  });

  // --- Tickets ---
  var tickets = ss.getSheetByName(S.TABS.TICKETS);
  var lastCol = tickets.getLastColumn();
  var existing = lastCol > 0 ? tickets.getRange(1, 1, 1, lastCol).getValues()[0] : [];
  var plan = R.planHeader(existing, S.TICKET_COLUMNS);

  if (plan.action === 'conflict') {
    lines.push(
      'STOPPED: the Tickets header has these columns more than once: ' +
        plan.duplicates.join(', ') +
        '. Delete or rename the extra copy, then run setup again. Nothing else was changed on Tickets, Approvals or Daily.'
    );
    return { ok: false, lines: lines };
  }
  if (plan.action === 'write') {
    tickets.getRange(1, 1, 1, plan.header.length).setValues([plan.header]);
    lines.push('Wrote the ' + plan.header.length + ' Tickets column headers.');
  } else if (plan.action === 'append') {
    var startCol = plan.header.length - plan.missing.length + 1;
    tickets.getRange(1, startCol, 1, plan.missing.length).setValues([plan.missing]);
    lines.push('Added missing Tickets columns at the end: ' + plan.missing.join(', ') + '.');
  } else {
    lines.push('Tickets columns are all present.');
  }
  if (plan.extra.length) {
    lines.push('Left extra Tickets columns as they are: ' + plan.extra.join(', ') + '.');
  }

  if (tickets.getMaxRows() < DESKPILOT_MIN_TICKET_ROWS) {
    tickets.insertRowsAfter(tickets.getMaxRows(), DESKPILOT_MIN_TICKET_ROWS - tickets.getMaxRows());
  }
  deskpilotFormatHeader_(tickets, plan.header.length);

  var positions = S.headerPositions(plan.header);
  var bodyRows = tickets.getMaxRows() - 1;
  var listed = [];
  Object.keys(S.ENUMS).forEach(function (column) {
    var rule = SpreadsheetApp.newDataValidation()
      .requireValueInList(S.ENUMS[column], true)
      .setAllowInvalid(true)
      .setHelpText('Allowed values: ' + S.ENUMS[column].join(', '))
      .build();
    tickets.getRange(2, positions[column], bodyRows, 1).setDataValidation(rule);
    listed.push(column);
  });
  lines.push('Drop-down lists set on: ' + listed.join(', ') + '. Other values get a warning mark, not a block.');

  ['received_at', 'sent_at'].forEach(function (column) {
    tickets.getRange(2, positions[column], bodyRows, 1).setNumberFormat('yyyy-mm-dd hh:mm');
  });
  tickets.getRange(2, positions.cost_usd, bodyRows, 1).setNumberFormat('0.0000');
  ['message', 'draft_reply', 'final_reply'].forEach(function (column) {
    tickets.setColumnWidth(positions[column], 320);
  });

  // --- Approvals (a view) ---
  var approvals = ss.getSheetByName(S.TABS.APPROVALS);
  approvals.clearContents();
  approvals.getRange(1, 1, 1, S.APPROVALS_COLUMNS.length).setValues([S.APPROVALS_COLUMNS]);
  approvals.getRange(2, 1).setFormula(R.approvalsFormula(positions));
  deskpilotFormatHeader_(approvals, S.APPROVALS_COLUMNS.length);
  deskpilotWarnOnEdit_(approvals, 'Approvals is a view of the Tickets tab. Type replies in Tickets, not here.');
  lines.push('Rebuilt the Approvals view (tickets with status awaiting_approval).');

  // --- Daily (a view) ---
  var daily = ss.getSheetByName(S.TABS.DAILY);
  daily.clearContents();
  daily.getRange(1, 1).setFormula(R.dailyFormula(positions));
  deskpilotFormatHeader_(daily, S.DAILY_COLUMNS.length);
  deskpilotWarnOnEdit_(daily, 'Daily is calculated from the Tickets tab. The dashboard reads it.');
  lines.push('Rebuilt the Daily summary (tickets per day, category and decision).');

  // --- Raw import and Cleaned: created above if missing, never overwritten here ---
  var raw = ss.getSheetByName(S.TABS.RAW);
  lines.push(
    raw.getLastRow() > 0
      ? 'Raw import has ' + Math.max(raw.getLastRow() - 1, 0) + ' data rows. It was not changed.'
      : 'Raw import is empty. Import a dataset into it, then use DeskPilot > Clean Raw import.'
  );

  lines.push('');
  lines.push(R.describeSettings(deskpilotReadSettings_()));
  return { ok: true, lines: lines };
}

function deskpilotFormatHeader_(sheet, width) {
  sheet.setFrozenRows(1);
  sheet
    .getRange(1, 1, 1, Math.max(width, 1))
    .setFontWeight('bold')
    .setBackground(DESKPILOT_HEADER_BACKGROUND)
    .setFontColor(DESKPILOT_HEADER_FONT);
}

/** Warn (not block) anyone who types in a view tab. Added once only. */
function deskpilotWarnOnEdit_(sheet, description) {
  var existing = sheet.getProtections(SpreadsheetApp.ProtectionType.SHEET);
  for (var i = 0; i < existing.length; i++) {
    if (existing[i].getDescription() === description) return;
  }
  sheet.protect().setDescription(description).setWarningOnly(true);
}

/** Script Properties as a plain object with only the names DeskPilot uses. */
function deskpilotReadSettings_() {
  var props = PropertiesService.getScriptProperties();
  var S = DeskPilotSchema;
  var out = {};
  out[S.SETTINGS.WEBHOOK_URL] = props.getProperty(S.SETTINGS.WEBHOOK_URL);
  out[S.SETTINGS.WEBHOOK_SECRET] = props.getProperty(S.SETTINGS.WEBHOOK_SECRET);
  return out;
}
