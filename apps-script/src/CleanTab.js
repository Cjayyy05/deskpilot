/**
 * Apps Script only. Menu item "Clean Raw import into Cleaned".
 *
 * Reads the Raw import tab (never writes to it), runs the cleaning steps in
 * Cleaning.js, and replaces the contents of the Cleaned tab with the result.
 * The cleaning steps themselves are tested under Node.
 */

/**
 * How to read dates like 03/04/2026 where either part could be the month.
 * false: month first, the US way (the demo shop is in the US).
 * true: day first. Change this if your raw data comes from elsewhere.
 */
var DESKPILOT_DATES_DAY_FIRST = false;

function deskpilotCleanRawImport() {
  var ui = SpreadsheetApp.getUi();
  var result;
  try {
    result = deskpilotCleanSpreadsheet_(SpreadsheetApp.getActiveSpreadsheet());
  } catch (err) {
    result = { ok: false, message: 'Cleaning stopped with an error: ' + (err && err.message ? err.message : err) };
  }
  ui.alert('Clean Raw import', result.message, ui.ButtonSet.OK);
}

/** Returns { ok, message, report }. Separate from the menu so tests can call it. */
function deskpilotCleanSpreadsheet_(ss) {
  var S = DeskPilotSchema;
  var raw = ss.getSheetByName(S.TABS.RAW);
  if (!raw) {
    return { ok: false, message: 'There is no "' + S.TABS.RAW + '" tab. Run DeskPilot > Set up or repair this Sheet first.' };
  }
  if (raw.getLastRow() < 2 || raw.getLastColumn() < 1) {
    return {
      ok: false,
      message: 'The "' + S.TABS.RAW + '" tab has no data rows. Import a dataset into it (File > Import) and try again.',
    };
  }

  var tz = ss.getSpreadsheetTimeZone();
  var values = raw
    .getRange(1, 1, raw.getLastRow(), raw.getLastColumn())
    .getValues()
    .map(function (row) {
      return row.map(function (v) {
        return deskpilotDateCellToText_(v, tz);
      });
    });

  var result = DeskPilotCleaning.cleanTable(values, { dayFirst: DESKPILOT_DATES_DAY_FIRST });

  var cleaned = ss.getSheetByName(S.TABS.CLEANED) || ss.insertSheet(S.TABS.CLEANED);
  cleaned.clearContents();
  var out = [result.header].concat(result.rows);
  var range = cleaned.getRange(1, 1, out.length, result.header.length);
  // Plain text, so Sheets does not re-read the cleaned dates or ids its own way.
  range.setNumberFormat('@');
  range.setValues(
    out.map(function (row) {
      return row.map(function (v) {
        return v === null || v === undefined ? '' : String(v);
      });
    })
  );
  cleaned.setFrozenRows(1);
  cleaned.getRange(1, 1, 1, result.header.length).setFontWeight('bold');

  return { ok: true, message: DeskPilotCleaning.describeReport(result.report), report: result.report };
}

/** A real date cell becomes text in the spreadsheet's time zone; anything else is left alone. */
function deskpilotDateCellToText_(value, tz) {
  if (Object.prototype.toString.call(value) !== '[object Date]') return value;
  var time = Utilities.formatDate(value, tz, 'HH:mm');
  return Utilities.formatDate(value, tz, time === '00:00' ? 'yyyy-MM-dd' : 'yyyy-MM-dd HH:mm');
}
