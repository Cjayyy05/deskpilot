#!/usr/bin/env node
/**
 * Runs the cleaning steps under Node on a CSV file and prints before and after.
 *
 *   node tools/demo-clean.js                      uses test/fixtures/raw_tickets.csv
 *   node tools/demo-clean.js path/to/file.csv     any CSV with a header row
 *   node tools/demo-clean.js --day-first          read 03/04/2026 as 3 April
 *
 * This is the same code the Sheet runs (src/Cleaning.js). Nothing is written.
 */
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { parseCsv, FIXTURE } = require('../test/helpers');
const C = require('../src/Cleaning.js');

const args = process.argv.slice(2);
const dayFirst = args.includes('--day-first');
const file = args.find((a) => !a.startsWith('--')) || FIXTURE;

const raw = parseCsv(fs.readFileSync(file, 'utf8'));
const { header, rows, report } = C.cleanTable(raw, { dayFirst });

function show(v) {
  return JSON.stringify(v === undefined ? '' : v);
}

console.log('File: ' + path.relative(process.cwd(), file));
console.log('Before: ' + (raw.length - 1) + ' data rows, header ' + show(raw[0]));
console.log('After:  ' + rows.length + ' data rows, header ' + show(header));
console.log('');
console.log(C.describeReport(report));

// A few rows that show each kind of fix, raw on top, cleaned below.
const sample = ['RT-1006', 'RT-1014', 'RT-1023', 'RT-1043'];
const idCol = header.indexOf('ticket_id');
const srcCol = header.indexOf('source_row');
console.log('\nSample rows (raw, then cleaned):');
for (const id of sample) {
  const out = rows.find((r) => r[idCol] === id);
  if (!out) continue;
  const before = raw[out[srcCol] - 1];
  console.log('\n  raw row ' + out[srcCol] + ': ' + before.slice(0, 5).map(show).join(' | '));
  console.log('  cleaned : ' + out.slice(0, 5).map(show).join(' | '));
  if (out[header.indexOf('cleaning_notes')]) console.log('  notes   : ' + out[header.indexOf('cleaning_notes')]);
}
const dupNotes = rows.filter((r) => /duplicate on raw row/.test(r[header.indexOf('cleaning_notes')]));
console.log('\nRows that had duplicates removed: ' + dupNotes.map((r) => r[idCol]).join(', '));
