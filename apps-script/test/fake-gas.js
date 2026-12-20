'use strict';
/**
 * In-memory stand-ins for the Google services the Apps Script-only files use.
 *
 * They follow the method names in the Apps Script reference, but they are our
 * own model of those services. Tests that use them check the control flow of
 * Setup.js, Actions.js and CleanTab.js (which branch runs, what gets written,
 * whether the webhook is called). They do not prove Google behaves the same
 * way; see apps-script/README.md, "Not tested outside Google Sheets".
 */

function isDate(v) {
  return Object.prototype.toString.call(v) === '[object Date]';
}

class FakeRange {
  constructor(sheet, row, col, numRows, numCols) {
    if (row < 1 || col < 1 || numRows < 1 || numCols < 1) {
      throw new Error(`Bad range ${row},${col},${numRows},${numCols}`);
    }
    if (row + numRows - 1 > sheet.maxRows) {
      throw new Error(`Range goes past the last row (${sheet.maxRows})`);
    }
    Object.assign(this, { sheet, row, col, numRows, numCols });
  }
  getRow() { return this.row; }
  getColumn() { return this.col; }
  getNumRows() { return this.numRows; }
  getNumColumns() { return this.numCols; }
  getSheet() { return this.sheet; }
  getValues() {
    const out = [];
    for (let r = 0; r < this.numRows; r++) {
      const line = [];
      for (let c = 0; c < this.numCols; c++) {
        const v = this.sheet.cell(this.row + r, this.col + c);
        line.push(typeof v === 'string' && v.startsWith('=') ? '' : v);
      }
      out.push(line);
    }
    return out;
  }
  getValue() { return this.getValues()[0][0]; }
  getFormula() {
    const v = this.sheet.cell(this.row, this.col);
    return typeof v === 'string' && v.startsWith('=') ? v : '';
  }
  setValues(values) {
    if (values.length !== this.numRows || values.some((r) => r.length !== this.numCols)) {
      throw new Error(
        `setValues size mismatch: range is ${this.numRows}x${this.numCols}, data is ${values.length}x${values[0] && values[0].length}`
      );
    }
    values.forEach((r, i) => r.forEach((v, j) => this.sheet.setCell(this.row + i, this.col + j, v)));
    this.sheet.spreadsheet.log.push(['setValues', this.sheet.name, this.row, this.col, this.numRows, this.numCols]);
    return this;
  }
  setValue(v) { return this.setValues([[v]]); }
  setFormula(f) {
    if (this.numRows !== 1 || this.numCols !== 1) throw new Error('setFormula on a multi-cell range');
    if (!String(f).startsWith('=')) throw new Error('A formula must start with =');
    this.sheet.setCell(this.row, this.col, f);
    return this;
  }
  record(kind, value) {
    this.sheet.formats.push({ kind, value, row: this.row, col: this.col, numRows: this.numRows, numCols: this.numCols });
    return this;
  }
  setFontWeight(v) { return this.record('fontWeight', v); }
  setBackground(v) { return this.record('background', v); }
  setFontColor(v) { return this.record('fontColor', v); }
  setNumberFormat(v) { return this.record('numberFormat', v); }
  setDataValidation(rule) {
    this.sheet.validations[this.col] = { rule, row: this.row, numRows: this.numRows, numCols: this.numCols };
    return this;
  }
}

class FakeProtection {
  constructor() { this.description = ''; this.warningOnly = false; }
  setDescription(d) { this.description = d; return this; }
  getDescription() { return this.description; }
  setWarningOnly(w) { this.warningOnly = w; return this; }
}

class FakeSheet {
  constructor(spreadsheet, name) {
    this.spreadsheet = spreadsheet;
    this.name = name;
    this.cells = new Map(); // "r,c" -> value
    this.maxRows = 1000;
    this.frozenRows = 0;
    this.formats = [];
    this.validations = {};
    this.protections = [];
    this.widths = {};
  }
  cell(r, c) {
    const v = this.cells.get(r + ',' + c);
    return v === undefined ? '' : v;
  }
  setCell(r, c, v) {
    if (v === '' || v === null || v === undefined) this.cells.delete(r + ',' + c);
    else this.cells.set(r + ',' + c, v);
  }
  getName() { return this.name; }
  setName(n) { this.name = n; return this; }
  getLastRow() {
    let m = 0;
    for (const k of this.cells.keys()) m = Math.max(m, +k.split(',')[0]);
    return m;
  }
  getLastColumn() {
    let m = 0;
    for (const k of this.cells.keys()) m = Math.max(m, +k.split(',')[1]);
    return m;
  }
  getMaxRows() { return this.maxRows; }
  insertRowsAfter(after, how) { this.maxRows += how; return this; }
  getRange(row, col, numRows, numCols) {
    return new FakeRange(this, row, col, numRows || 1, numCols || 1);
  }
  getDataRange() {
    return this.getRange(1, 1, Math.max(this.getLastRow(), 1), Math.max(this.getLastColumn(), 1));
  }
  clearContents() { this.cells.clear(); return this; }
  setFrozenRows(n) { this.frozenRows = n; return this; }
  setColumnWidth(c, w) { this.widths[c] = w; return this; }
  getProtections() { return this.protections.slice(); }
  protect() { const p = new FakeProtection(); this.protections.push(p); return p; }
  /** Test helper: put a 2D array at the top left. */
  load(table) {
    table.forEach((r, i) => r.forEach((v, j) => this.setCell(i + 1, j + 1, v)));
    return this;
  }
  /** Test helper: everything in the grid as a 2D array of raw cell contents. */
  dump() {
    const out = [];
    for (let r = 1; r <= this.getLastRow(); r++) {
      const line = [];
      for (let c = 1; c <= this.getLastColumn(); c++) line.push(this.cell(r, c));
      out.push(line);
    }
    return out;
  }
}

class FakeSpreadsheet {
  constructor(firstSheetName) {
    this.log = [];
    this.sheets = [new FakeSheet(this, firstSheetName || 'Sheet1')];
    this.active = { sheet: this.sheets[0], ranges: [] };
    this.timeZone = 'Etc/UTC';
  }
  getSheets() { return this.sheets.slice(); }
  getSheetByName(n) { return this.sheets.find((s) => s.name === n) || null; }
  insertSheet(name) {
    if (this.getSheetByName(name)) throw new Error('A sheet named ' + name + ' already exists');
    const s = new FakeSheet(this, name);
    this.sheets.push(s);
    return s;
  }
  getActiveSheet() { return this.active.sheet; }
  getActiveRangeList() {
    const ranges = this.active.ranges;
    return ranges.length ? { getRanges: () => ranges.slice() } : null;
  }
  getSpreadsheetTimeZone() { return this.timeZone; }
  /** Test helper: select ranges on a tab, each [row, col, numRows, numCols]. */
  select(sheetName, ...areas) {
    const sheet = this.getSheetByName(sheetName);
    this.active = { sheet, ranges: areas.map((a) => sheet.getRange(a[0], a[1], a[2] || 1, a[3] || 1)) };
  }
}

/** All the fake services, plus records of what happened. */
function createFakeGas(options) {
  const opts = options || {};
  const ss = opts.spreadsheet || new FakeSpreadsheet();
  const state = {
    alerts: [],
    confirmAnswers: (opts.confirmAnswers || ['YES']).slice(),
    fetches: [],
    menu: null,
    lockAvailable: opts.lockAvailable !== false,
    lockReleased: 0,
    properties: Object.assign({}, opts.properties || {}),
    email: opts.email === undefined ? 'approver@example.com' : opts.email,
    fetchResponse: opts.fetchResponse || { code: 200, body: '{"ok":true}' },
    fetchError: opts.fetchError || null,
    onFetch: opts.onFetch || null,
  };

  const Button = { YES: 'YES', NO: 'NO', OK: 'OK', CANCEL: 'CANCEL', CLOSE: 'CLOSE' };
  const ButtonSet = { OK: 'OK', YES_NO: 'YES_NO', OK_CANCEL: 'OK_CANCEL', YES_NO_CANCEL: 'YES_NO_CANCEL' };

  function makeMenu(name) {
    const menu = { name, items: [] };
    const api = {
      addItem(caption, fn) { menu.items.push({ caption, fn }); return api; },
      addSeparator() { menu.items.push({ separator: true }); return api; },
      addToUi() { state.menu = menu; },
    };
    return api;
  }

  const ui = {
    Button,
    ButtonSet,
    createMenu: makeMenu,
    alert(title, prompt, buttons) {
      state.alerts.push({ title, prompt, buttons });
      if (buttons === ButtonSet.YES_NO) return state.confirmAnswers.length ? state.confirmAnswers.shift() : 'NO';
      return Button.OK;
    },
  };

  class ValidationBuilder {
    constructor() { this.rule = {}; }
    requireValueInList(values, dropdown) { this.rule.values = values.slice(); this.rule.dropdown = dropdown; return this; }
    setAllowInvalid(v) { this.rule.allowInvalid = v; return this; }
    setHelpText(t) { this.rule.helpText = t; return this; }
    build() { return Object.assign({}, this.rule); }
  }

  const globals = {
    SpreadsheetApp: {
      getActiveSpreadsheet: () => ss,
      getUi: () => ui,
      newDataValidation: () => new ValidationBuilder(),
      ProtectionType: { SHEET: 'SHEET', RANGE: 'RANGE' },
    },
    PropertiesService: {
      getScriptProperties: () => ({
        getProperty: (k) => (k in state.properties ? state.properties[k] : null),
      }),
    },
    Session: { getActiveUser: () => ({ getEmail: () => state.email }) },
    LockService: {
      getDocumentLock: () => ({
        tryLock: () => state.lockAvailable,
        releaseLock: () => { state.lockReleased++; },
      }),
    },
    UrlFetchApp: {
      fetch(url, params) {
        state.fetches.push({ url, params });
        if (state.onFetch) state.onFetch(url, params);
        if (state.fetchError) throw new Error(state.fetchError);
        const r = state.fetchResponse;
        return { getResponseCode: () => r.code, getContentText: () => r.body };
      },
    },
    Utilities: {
      // Enough for CleanTab.js: the patterns it uses, in UTC only.
      formatDate(date, tz, pattern) {
        if (!isDate(date)) throw new Error('formatDate needs a Date');
        const p = (n) => String(n).padStart(2, '0');
        return pattern
          .replace('yyyy', date.getUTCFullYear())
          .replace('MM', p(date.getUTCMonth() + 1))
          .replace('dd', p(date.getUTCDate()))
          .replace('HH', p(date.getUTCHours()))
          .replace('mm', p(date.getUTCMinutes()));
      },
    },
  };

  return { ss, state, globals, ui };
}

module.exports = { createFakeGas, FakeSpreadsheet };
