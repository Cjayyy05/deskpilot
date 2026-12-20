'use strict';
// Each cleaning step on its own, then the whole run on the messy fixture.
const test = require('node:test');
const assert = require('node:assert/strict');
const C = require('../src/Cleaning.js');
const S = require('../src/Schema.js');
const { readFixture, deepFreeze } = require('./helpers');

// --- step 1: whitespace ------------------------------------------------------------

test('cleanText trims, collapses spaces and odd space characters, keeps line breaks', () => {
  assert.equal(C.cleanText('  hello   world  '), 'hello world');
  assert.equal(C.cleanText('a\tb  c​'), 'a b c');
  assert.equal(C.cleanText('line one  \r\n\r\n\r\n\r\n  line two '), 'line one\n\nline two');
  assert.equal(C.cleanText(null), '');
  assert.equal(C.cleanText(42), 42);
});

test('header names are tidied and mapped to standard names', () => {
  assert.equal(C.normaliseHeader('  Customer   E-mail '), 'customer_e_mail');
  assert.deepEqual(C.canonicalHeaders([' Ticket ID ', 'Created', 'Customer  Email', 'Body', 'Priority', '']), [
    'ticket_id',
    'created_at',
    'customer_email',
    'message',
    'priority',
    'column_6',
  ]);
});

test('two raw columns that map to one name both survive', () => {
  assert.deepEqual(C.canonicalHeaders(['Date', 'Created']), ['created_at', 'created']);
});

test('isBlankRow', () => {
  assert.equal(C.isBlankRow(['', '  ', '\t', null]), true);
  assert.equal(C.isBlankRow(['', 0]), false);
});

// --- step 3: dates -----------------------------------------------------------------

test('parseDate reads the common formats', () => {
  const cases = {
    '2026-10-01 09:12': '2026-10-01 09:12',
    '2026/10/02': '2026-10-02',
    '2026.10.02 7:05': '2026-10-02 07:05',
    'Oct 1, 2026': '2026-10-01',
    '1 October 2026 14:05': '2026-10-01 14:05',
    '02-Oct-2026 3:30 PM': '2026-10-02 15:30',
    'Saturday, October 3rd 2026': '2026-10-03',
    'Oct 6 2026 2pm': '2026-10-06 14:00',
    'Oct 6 2026 at 12:15 a.m.': '2026-10-06 00:15',
    '13/10/2026': '2026-10-13',
    '10/13/2026': '2026-10-13',
    '10/2/26': '2026-10-02',
    '17/10/2026 18:00': '2026-10-17 18:00',
    '11/10/2026 4:45 PM': '2026-11-10 16:45',
  };
  for (const [input, want] of Object.entries(cases)) {
    const p = C.parseDate(input);
    assert.equal(p.ok, true, input);
    assert.equal(p.value, want, input);
  }
});

test('parseDate reads spreadsheet serial numbers', () => {
  assert.equal(C.parseDate(46300).value, '2026-10-05');
  assert.equal(C.parseDate('46300').value, '2026-10-05');
  assert.equal(C.parseDate(46300.5).value, '2026-10-05 12:00');
  assert.equal(C.parseDate(123).ok, false);
});

test('parseDate flags dates where month and day could be swapped', () => {
  const us = C.parseDate('07/10/2026');
  assert.equal(us.value, '2026-07-10');
  assert.equal(us.ambiguous, true);
  const eu = C.parseDate('07/10/2026', { dayFirst: true });
  assert.equal(eu.value, '2026-10-07');
  assert.equal(C.parseDate('10/10/2026').ambiguous, false);
  assert.equal(C.parseDate('13/10/2026').ambiguous, false);
});

test('parseDate drops a time zone but says so', () => {
  const p = C.parseDate('2026-10-03T08:15:00Z');
  assert.equal(p.value, '2026-10-03 08:15');
  assert.equal(p.zoneDropped, true);
});

test('parseDate leaves what it cannot read unchanged', () => {
  for (const bad of ['yesterday', 'TBD', '2026-02-30', '31/31/2026', '25:00 Oct 3 2026', 'Octember 3 2026', '13:00 pm']) {
    const p = C.parseDate(bad);
    assert.equal(p.ok, false, bad);
    assert.equal(p.value, bad, bad);
  }
  assert.equal(C.parseDate('').blank, true);
  assert.equal(C.parseDate('2028-02-29').ok, true);
});

test('parseDate is idempotent on its own output', () => {
  for (const v of ['2026-10-01 09:12', '2026-10-02']) {
    const p = C.parseDate(v);
    assert.equal(p.value, v);
    assert.equal(p.changed, false);
  }
});

// --- step 4: labels ----------------------------------------------------------------

test('categories map to the fixed list', () => {
  const cases = {
    'Order Status': 'order_status',
    'order-status': 'order_status',
    'Where is my order': 'order_status',
    TRACKING: 'order_status',
    '  shipping  ': 'shipping',
    Delivery: 'shipping',
    RETURNS: 'returns',
    'Returns and Exchanges': 'returns',
    refund: 'refunds',
    'Refund Request': 'refunds',
    'Cancel order': 'order_change',
    'Shipping Address': 'order_change',
    Product: 'product_question',
    'Pre-Sales': 'product_question',
    'warranty claim': 'warranty',
    Defect: 'warranty',
    Billing: 'payment',
    'Billing & Payments': 'payment',
    Invoice: 'payment',
    privacy: 'account_privacy',
    GDPR: 'account_privacy',
    Account: 'account_privacy',
    complaints: 'complaint',
    Feedback: 'other', // praise as often as complaint
    Misc: 'other',
    other: 'other',
  };
  for (const [label, want] of Object.entries(cases)) {
    const r = C.standardiseCategory(label);
    assert.equal(r.value, want, label);
    assert.equal(r.known, true, label);
    assert.ok(S.ENUMS.category.includes(r.value));
  }
});

test('unknown and blank categories become other and are flagged', () => {
  assert.deepEqual(C.standardiseCategory('sustainability'), { value: 'other', known: false, blank: false, changed: true });
  assert.equal(C.standardiseCategory('').blank, true);
  assert.equal(C.standardiseCategory('order_status').changed, false);
});

test('channels map to web_form, email and chat; unknown ones are kept', () => {
  for (const [label, want] of Object.entries({ 'web form': 'web_form', WEB: 'web_form', webform: 'web_form', 'E-mail': 'email', EMAIL: 'email', 'Live Chat': 'chat' })) {
    assert.equal(C.standardiseChannel(label).value, want, label);
  }
  assert.deepEqual(C.standardiseChannel('Phone'), { value: 'Phone', known: false, changed: false });
});

test('emails are lower-cased and checked', () => {
  assert.equal(C.standardiseEmail(' KWAME.OSEI@EXAMPLE.NET ').value, 'kwame.osei@example.net');
  assert.equal(C.standardiseEmail('mailto:a@example.com').value, 'a@example.com');
  assert.equal(C.standardiseEmail('nobody').valid, false);
});

// --- step 5 and 6: duplicates ---------------------------------------------------------

test('removeDuplicates keeps the first copy and ignores case', () => {
  const items = [
    { row: ['T-1', 'Hello'], source: 2 },
    { row: ['T-2', 'Other'], source: 3 },
    { row: ['t-1', 'HELLO'], source: 4 },
  ];
  const r = C.removeDuplicates(items);
  assert.deepEqual(r.kept.map((i) => i.source), [2, 3]);
  assert.deepEqual(r.removed, [{ source: 4, sameAs: 2 }]);
});

test('findIdConflicts pairs rows that share an id', () => {
  const items = [
    { row: ['T-1', 'a'], source: 2 },
    { row: ['T-1', 'b'], source: 5 },
    { row: ['T-2', 'c'], source: 6 },
  ];
  assert.deepEqual(C.findIdConflicts(items, 0), { 2: [5], 5: [2] });
});

// --- the whole run on the fixture ------------------------------------------------------

test('fixture has about 60 messy rows of invented tickets', () => {
  const raw = readFixture();
  assert.equal(raw.length - 1, 60);
  for (const row of raw.slice(1)) {
    const email = row[2].trim();
    if (email) assert.match(email.toLowerCase(), /@example\.(com|net|org)$/, 'only reserved example domains');
  }
});

test('cleanTable on the fixture: counts', () => {
  const raw = deepFreeze(readFixture());
  const before = JSON.stringify(raw);
  const { header, rows, report } = C.cleanTable(raw);

  assert.equal(JSON.stringify(raw), before, 'raw input must not change');
  assert.deepEqual(header, [
    'ticket_id',
    'created_at',
    'customer_email',
    'channel',
    'category',
    'subject',
    'message',
    'cleaning_notes',
    'source_row',
  ]);
  assert.equal(report.rawRows, 60);
  assert.equal(report.blankRowsRemoved, 2);
  assert.equal(report.duplicatesRemoved, 8); // 5 exact copies + 3 that match once cleaned
  assert.equal(report.rowsOut, 50);
  assert.equal(rows.length, 50);
  assert.equal(report.idConflictRows, 2); // RT-1044 twice, different content: kept and flagged
  assert.equal(report.datesNotUnderstood, 2); // "yesterday", "TBD"
  assert.equal(report.datesAssumed, 10);
  assert.equal(report.zonesDropped, 1);
  assert.equal(report.categoriesUnknown, 2); // "legal", "sustainability"
  assert.equal(report.categoriesBlank, 1);
  assert.equal(report.channelsUnknown, 1); // "Phone"
});

test('cleanTable on the fixture: every row is clean', () => {
  const { header, rows } = C.cleanTable(readFixture());
  const col = (n) => header.indexOf(n);
  const ids = new Set();
  for (const row of rows) {
    for (const v of row) {
      if (typeof v === 'string') {
        assert.equal(v, v.trim());
        assert.ok(!/ {2}|\t| |​/.test(v), JSON.stringify(v));
      }
    }
    assert.ok(S.ENUMS.category.includes(row[col('category')]), row[col('category')]);
    const date = row[col('created_at')];
    const notes = row[col('cleaning_notes')];
    if (!/created_at (not understood|is blank)/.test(notes)) {
      assert.match(date, /^\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?$/, date);
    }
    assert.equal(row[col('customer_email')], row[col('customer_email')].toLowerCase());
    ids.add(row[col('ticket_id')]);
  }
  assert.equal(ids.size, 49); // RT-1001 to RT-1049, RT-1044 twice
});

test('cleanTable on the fixture: specific rows', () => {
  const { header, rows } = C.cleanTable(readFixture());
  const byId = (id) => rows.filter((r) => r[0] === id).map((r) => Object.fromEntries(header.map((h, i) => [h, r[i]])));

  const t5 = byId('RT-1005');
  assert.equal(t5.length, 1);
  assert.equal(t5[0].created_at, '2026-10-02');
  assert.equal(t5[0].channel, 'email');
  assert.match(t5[0].cleaning_notes, /duplicate on raw row 58 removed/);

  const t14 = byId('RT-1014')[0];
  assert.equal(t14.created_at, '2026-10-05');
  assert.equal(t14.category, 'payment');

  const t23 = byId('RT-1023')[0];
  assert.equal(t23.created_at, '2026-07-10');
  assert.match(t23.cleaning_notes, /read as month\/day/);

  const t40 = byId('RT-1040')[0];
  assert.equal(t40.message, 'I only got half of my order.\n\nWhere is the rest?');

  const t43 = byId('RT-1043')[0];
  assert.equal(t43.created_at, 'TBD');
  assert.match(t43.cleaning_notes, /created_at not understood: "TBD"; category was blank/);

  const t44 = byId('RT-1044');
  assert.equal(t44.length, 2);
  assert.match(t44[0].cleaning_notes, /also used on raw row 61/);
  assert.equal(t44[1].category, 'refunds');
});

test('cleanTable with dayFirst reads ambiguous dates the other way', () => {
  const { header, rows } = C.cleanTable(readFixture(), { dayFirst: true });
  const t23 = rows.find((r) => r[0] === 'RT-1023');
  assert.equal(t23[header.indexOf('created_at')], '2026-10-07');
});

test('cleaning the cleaned table changes nothing', () => {
  const once = C.cleanTable(readFixture());
  const twice = C.cleanTable([once.header].concat(once.rows));
  const strip = (t) => t.rows.map((r) => r.slice(0, -2));
  assert.deepEqual(strip(twice), strip(once));
  assert.equal(twice.report.duplicatesRemoved, 0);
});

test('cleanTable handles an empty or header-only table', () => {
  assert.equal(C.cleanTable([]).rows.length, 0);
  assert.equal(C.cleanTable([['Ticket ID', 'Created']]).report.rowsOut, 0);
});

test('describeReport says the raw tab was not changed', () => {
  const text = C.describeReport(C.cleanTable(readFixture()).report);
  assert.match(text, /Rows in Raw import: 60/);
  assert.match(text, /Rows written to Cleaned: 50/);
  assert.match(text, /Raw import was not changed/);
});
