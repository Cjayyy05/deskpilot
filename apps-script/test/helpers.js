'use strict';
/**
 * Test helpers: a small CSV reader, a loader that runs the src files the way
 * Apps Script does (one shared global scope, no require or module), and paths.
 */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.join(__dirname, '..');
const SRC = path.join(ROOT, 'src');
const REPO = path.join(ROOT, '..');
const FIXTURE = path.join(__dirname, 'fixtures', 'raw_tickets.csv');

/** RFC 4180 CSV: quoted fields, doubled quotes, line breaks inside quotes. */
function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = '';
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i++;
        } else {
          quoted = false;
        }
      } else {
        field += c;
      }
    } else if (c === '"') {
      quoted = true;
    } else if (c === ',') {
      row.push(field);
      field = '';
    } else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(field);
      rows.push(row);
      row = [];
      field = '';
    } else {
      field += c;
    }
  }
  if (field !== '' || row.length) {
    row.push(field);
    rows.push(row);
  }
  return rows;
}

function readFixture() {
  return parseCsv(fs.readFileSync(FIXTURE, 'utf8'));
}

/** Freeze an array of arrays all the way down, so any change throws in strict code or is ignored. */
function deepFreeze(table) {
  table.forEach((r) => Object.freeze(r));
  return Object.freeze(table);
}

/**
 * Run Apps Script files in one fresh global scope, like the Apps Script runtime.
 * `files` are names in src/ (or absolute paths); `globals` are fake services.
 * Returns the context object, whose properties are the script's globals.
 */
function loadAppsScript(files, globals) {
  const context = vm.createContext(Object.assign({ console }, globals || {}));
  for (const f of files) {
    const file = path.isAbsolute(f) ? f : path.join(SRC, f);
    vm.runInContext(fs.readFileSync(file, 'utf8'), context, { filename: file });
  }
  return context;
}

const ALL_SRC = ['Schema.js', 'Rules.js', 'Cleaning.js', 'Setup.js', 'Actions.js', 'CleanTab.js'];

module.exports = { ROOT, SRC, REPO, FIXTURE, parseCsv, readFixture, deepFreeze, loadAppsScript, ALL_SRC };
