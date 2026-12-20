'use strict';
/**
 * The Apps Script-only files (Setup.js, Actions.js, CleanTab.js), run in one
 * shared global scope the way Apps Script runs them, against in-memory fakes
 * of the Google services (test/fake-gas.js).
 *
 * These prove the control flow: which checks run, what is written, and that
 * the webhook is called once and only when every check passes. They do not
 * prove that Google's services behave like the fakes.
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { loadAppsScript, ALL_SRC, ROOT, readFixture } = require('./helpers');
const { createFakeGas, FakeSpreadsheet } = require('./fake-gas');
const S = require('../src/Schema.js');
const build = require('../build.js');

const SETTINGS = {
  DESKPILOT_WEBHOOK_URL: 'https://n8n.example.net/webhook/deskpilot-approval',
  DESKPILOT_WEBHOOK_SECRET: 'a-long-random-secret-value-1234',
};

function setUp(options) {
  const fake = createFakeGas(Object.assign({ properties: SETTINGS }, options));
  const gs = loadAppsScript(ALL_SRC, fake.globals);
  return Object.assign(fake, { gs });
}

function ticketRow(values) {
  return S.TICKET_COLUMNS.map((c) => (c in values ? values[c] : ''));
}

/** A set-up Sheet with some tickets in it. */
function withTickets(options, tickets) {
  const f = setUp(options);
  f.gs.deskpilotSetupSpreadsheet_(f.ss);
  const sheet = f.ss.getSheetByName('Tickets');
  tickets.forEach((t, i) => sheet.getRange(i + 2, 1, 1, S.TICKET_COLUMNS.length).setValues([ticketRow(t)]));
  f.state.alerts.length = 0;
  return f;
}

const REFUND = {
  ticket_id: 'T-000123',
  received_at: '2026-11-05 10:12',
  channel: 'web_form',
  subject: 'Cracked candle',
  category: 'refunds',
  decision: 'handoff',
  handoff_reason: 'refund_or_money',
  draft_reply: 'Sorry about the candle. A teammate will process your refund.',
  status: 'awaiting_approval',
};

// --- loading ---------------------------------------------------------------------

test('files load in any order in one global scope, with no require or module', () => {
  const fake = createFakeGas();
  const gs = loadAppsScript(ALL_SRC.slice().reverse(), fake.globals);
  assert.equal(typeof gs.onOpen, 'function');
  assert.equal(typeof gs.DeskPilotRules.checkAction, 'function');
  assert.equal(gs.DeskPilotRules.checkSettings({}).ok, false); // reaches DeskPilotSchema lazily
  assert.equal(typeof gs.module, 'undefined');
  assert.equal(typeof gs.require, 'undefined');
});

test('dist/DeskPilot.gs is up to date with src/ and works on its own', () => {
  const dist = fs.readFileSync(build.OUT, 'utf8');
  assert.equal(dist, build.bundle(), 'run: node build.js');
  const fake = createFakeGas({ properties: SETTINGS });
  const gs = loadAppsScript([build.OUT], fake.globals);
  const result = gs.deskpilotSetupSpreadsheet_(fake.ss);
  assert.equal(result.ok, true);
});

test('build order lists every source file', () => {
  const src = fs.readdirSync(path.join(ROOT, 'src')).filter((f) => f.endsWith('.js')).sort();
  assert.deepEqual(build.SRC_ORDER.slice().sort(), src);
});

// --- menu --------------------------------------------------------------------------

test('onOpen adds the DeskPilot menu, and every item names a global function', () => {
  const f = setUp();
  f.gs.onOpen({});
  assert.equal(f.state.menu.name, 'DeskPilot');
  const items = f.state.menu.items.filter((i) => !i.separator);
  assert.deepEqual(
    items.map((i) => i.caption),
    [
      'Approve and send',
      'Send edited reply',
      'Reject',
      'Retry failed ticket',
      'Clean Raw import into Cleaned',
      'Set up or repair this Sheet',
      'Check settings',
    ]
  );
  for (const item of items) assert.equal(typeof f.gs[item.fn], 'function', item.fn);
});

// --- setup ---------------------------------------------------------------------------

test('setup turns an empty spreadsheet into the DeskPilot Sheet', () => {
  const f = setUp();
  const result = f.gs.deskpilotSetupSpreadsheet_(f.ss);
  assert.equal(result.ok, true);
  assert.deepEqual(
    f.ss.getSheets().map((s) => s.getName()),
    ['Tickets', 'Approvals', 'Daily', 'Raw import', 'Cleaned']
  );
  const tickets = f.ss.getSheetByName('Tickets');
  assert.deepEqual(tickets.dump()[0], S.TICKET_COLUMNS);
  assert.equal(tickets.frozenRows, 1);
  for (const column of Object.keys(S.ENUMS)) {
    const v = tickets.validations[S.TICKET_COLUMNS.indexOf(column) + 1];
    assert.ok(v, 'validation on ' + column);
    assert.deepEqual(Array.from(v.rule.values), S.ENUMS[column]); // the list comes from the script realm
    assert.equal(v.rule.allowInvalid, true);
    assert.equal(v.row, 2);
    assert.equal(v.numRows, tickets.getMaxRows() - 1);
  }
  const approvals = f.ss.getSheetByName('Approvals');
  assert.deepEqual(approvals.dump()[0], S.APPROVALS_COLUMNS);
  assert.match(approvals.getRange(2, 1).getFormula(), /^=IFERROR\(QUERY\('Tickets'!A2:V/);
  assert.match(f.ss.getSheetByName('Daily').getRange(1, 1).getFormula(), /^=IFERROR\(QUERY\(LET\(/);
  assert.equal(approvals.getProtections().length, 1);
  assert.equal(approvals.getProtections()[0].warningOnly, true);
  assert.match(result.lines.join('\n'), /Settings look complete/);
});

test('setup reports missing settings', () => {
  const f = setUp({ properties: {} });
  const text = f.gs.deskpilotSetupSpreadsheet_(f.ss).lines.join('\n');
  assert.match(text, /DESKPILOT_WEBHOOK_URL: MISSING/);
});

test('running setup twice changes nothing and keeps ticket data', () => {
  const f = withTickets({}, [REFUND, Object.assign({}, REFUND, { ticket_id: 'T-000124', status: 'failed' })]);
  const raw = f.ss.getSheetByName('Raw import');
  raw.load([['Ticket ID', 'Created'], ['RT-1', 'Oct 1, 2026']]);
  const snapshot = () =>
    JSON.stringify(f.ss.getSheets().map((s) => [s.getName(), s.dump(), s.getMaxRows(), s.getProtections().length]));
  const before = snapshot();
  f.gs.deskpilotSetupSpreadsheet_(f.ss);
  assert.equal(snapshot(), before);
  f.gs.deskpilotSetupSpreadsheet_(f.ss);
  assert.equal(snapshot(), before);
  assert.equal(f.ss.getSheetByName('Tickets').dump()[1][0], 'T-000123');
});

test('setup never renames a first tab that has content', () => {
  const ss = new FakeSpreadsheet('My notes');
  ss.getSheets()[0].load([['keep me']]);
  const f = setUp({ spreadsheet: ss });
  f.gs.deskpilotSetupSpreadsheet_(ss);
  assert.equal(ss.getSheetByName('My notes').dump()[0][0], 'keep me');
  assert.ok(ss.getSheetByName('Tickets'));
});

test('setup adds missing Tickets columns at the end and moves nothing', () => {
  const ss = new FakeSpreadsheet('Tickets');
  const partial = S.TICKET_COLUMNS.filter((c) => c !== 'approver');
  ss.getSheets()[0].load([partial, partial.map((c) => (c === 'ticket_id' ? 'T-1' : ''))]);
  const f = setUp({ spreadsheet: ss });
  const result = f.gs.deskpilotSetupSpreadsheet_(ss);
  assert.match(result.lines.join('\n'), /Added missing Tickets columns at the end: approver/);
  const header = ss.getSheetByName('Tickets').dump()[0];
  assert.deepEqual(header, partial.concat(['approver']));
  assert.equal(ss.getSheetByName('Tickets').dump()[1][0], 'T-1');
});

test('setup stops, and touches no views, when a Tickets column appears twice', () => {
  const ss = new FakeSpreadsheet('Tickets');
  ss.getSheets()[0].load([S.TICKET_COLUMNS.concat(['status'])]);
  const f = setUp({ spreadsheet: ss });
  const result = f.gs.deskpilotSetupSpreadsheet_(ss);
  assert.equal(result.ok, false);
  assert.match(result.lines.join('\n'), /STOPPED/);
  assert.equal(ss.getSheetByName('Approvals').dump().length, 0);
});

// --- actions -------------------------------------------------------------------------

test('approve: happy path calls the webhook once with the contract body', () => {
  const f = withTickets({}, [REFUND]);
  f.ss.select('Tickets', [2, 3]);
  f.gs.deskpilotApprove();
  assert.equal(f.state.fetches.length, 1);
  const { url, params } = f.state.fetches[0];
  assert.equal(url, SETTINGS.DESKPILOT_WEBHOOK_URL);
  assert.equal(params.headers['X-DeskPilot-Key'], SETTINGS.DESKPILOT_WEBHOOK_SECRET);
  assert.deepEqual(JSON.parse(params.payload), {
    ticket_id: 'T-000123',
    action: 'approve',
    approver: 'approver@example.com',
  });
  assert.equal(f.state.alerts.length, 2); // the question, then the result
  assert.equal(f.state.alerts[0].buttons, 'YES_NO');
  assert.match(f.state.alerts[1].prompt, /n8n accepted the approval of ticket T-000123/);
  assert.equal(f.state.lockReleased, 1);
});

test('the script never writes to the Tickets tab during an action', () => {
  const f = withTickets({}, [REFUND]);
  f.ss.log.length = 0;
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotApprove();
  assert.equal(f.ss.log.filter((l) => l[1] === 'Tickets').length, 0);
});

test('approve from the Approvals tab finds the ticket on Tickets', () => {
  const other = Object.assign({}, REFUND, { ticket_id: 'T-000100', status: 'auto_replied' });
  const f = withTickets({}, [other, REFUND]);
  // Stand in for the QUERY result: the Approvals row holds the ticket's id.
  f.ss.getSheetByName('Approvals').getRange(2, 1).setValue('T-000123');
  f.ss.select('Approvals', [2, 4]);
  f.gs.deskpilotApprove();
  assert.equal(f.state.fetches.length, 1);
  assert.equal(JSON.parse(f.state.fetches[0].params.payload).ticket_id, 'T-000123');
});

test('edit sends final_reply', () => {
  const f = withTickets({}, [Object.assign({}, REFUND, { final_reply: 'Our own words.' })]);
  f.ss.select('Tickets', [2, 11]);
  f.gs.deskpilotSendEdited();
  assert.equal(JSON.parse(f.state.fetches[0].params.payload).final_reply, 'Our own words.');
});

test('reject and retry send their action names', () => {
  const f = withTickets({ confirmAnswers: ['YES', 'YES'] }, [REFUND, Object.assign({}, REFUND, { ticket_id: 'T-9', status: 'failed' })]);
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotReject();
  f.ss.select('Tickets', [3, 1]);
  f.gs.deskpilotRetry();
  assert.deepEqual(
    f.state.fetches.map((x) => JSON.parse(x.params.payload).action),
    ['reject', 'retry']
  );
});

function refusedWithoutFetch(f, pattern) {
  assert.equal(f.state.fetches.length, 0, 'webhook must not be called');
  const last = f.state.alerts[f.state.alerts.length - 1];
  assert.match(last.prompt, pattern);
}

test('refuses when settings are missing', () => {
  const f = withTickets({ properties: {} }, [REFUND]);
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /not set up yet/);
});

test('refuses when more than one row or area is selected', () => {
  const f = withTickets({}, [REFUND, REFUND]);
  f.ss.select('Tickets', [2, 1, 2, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /You selected 2 rows/);
  f.ss.select('Tickets', [2, 1], [3, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /2 separate areas/);
});

test('refuses when nothing is selected, or on the header, or on another tab', () => {
  const f = withTickets({}, [REFUND]);
  f.ss.active = { sheet: f.ss.getSheetByName('Tickets'), ranges: [] };
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /Click a cell/);
  f.ss.select('Tickets', [1, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /header/);
  f.ss.select('Daily', [2, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /Tickets or Approvals/);
});

test('refuses a ticket that was already sent', () => {
  const f = withTickets({}, [Object.assign({}, REFUND, { status: 'approved_sent', approver: 'sam@example.com' })]);
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /already sent by sam@example\.com/);
});

test('refuses when the ticket id appears twice on Tickets', () => {
  const f = withTickets({}, [REFUND, REFUND]);
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /more than once/);
});

test('refuses when the approver email cannot be read', () => {
  const f = withTickets({ email: '' }, [REFUND]);
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /could not read the email/);
});

test('does nothing when the user answers No', () => {
  const f = withTickets({ confirmAnswers: ['NO'] }, [REFUND]);
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /Cancelled\. Nothing was sent\./);
});

test('does nothing when another person holds the lock', () => {
  const f = withTickets({ lockAvailable: false }, [REFUND]);
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /Someone else is acting/);
});

test('re-checks the row after the question: a ticket sent meanwhile is not sent again', () => {
  const f = withTickets({}, [REFUND]);
  const tickets = f.ss.getSheetByName('Tickets');
  const statusCol = S.TICKET_COLUMNS.indexOf('status') + 1;
  // Someone else approves while this user's question is open.
  const realAlert = f.ui.alert;
  f.ui.alert = (title, prompt, buttons) => {
    const answer = realAlert(title, prompt, buttons);
    if (buttons === 'YES_NO') tickets.getRange(2, statusCol).setValue('approved_sent');
    return answer;
  };
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /already sent/);
  assert.equal(f.state.lockReleased, 1);
});

test('explains a wrong secret and a network failure', () => {
  const f = withTickets({ fetchResponse: { code: 401, body: '' } }, [REFUND]);
  f.ss.select('Tickets', [2, 1]);
  f.gs.deskpilotApprove();
  assert.match(f.state.alerts[1].prompt, /secret did not match/);

  const g = withTickets({ fetchError: 'Address unavailable' }, [REFUND]);
  g.ss.select('Tickets', [2, 1]);
  g.gs.deskpilotApprove();
  assert.match(g.state.alerts[1].prompt, /could not get an answer from n8n at n8n\.example\.net/);
  assert.equal(g.state.lockReleased, 1);
});

test('an unexpected error still ends with a message', () => {
  const f = withTickets({}, [REFUND]);
  f.ss.select('Tickets', [2, 1]);
  f.globals.Session.getActiveUser = () => {
    throw new Error('boom');
  };
  f.gs.deskpilotApprove();
  refusedWithoutFetch(f, /Something went wrong before DeskPilot could finish: boom/);
});

test('Check settings shows the host but never the secret', () => {
  const f = setUp();
  f.gs.deskpilotCheckSettings();
  const text = f.state.alerts[0].prompt;
  assert.match(text, /n8n\.example\.net/);
  assert.ok(!text.includes(SETTINGS.DESKPILOT_WEBHOOK_SECRET));
});

// --- cleaning tab ----------------------------------------------------------------------

test('Clean Raw import writes Cleaned and leaves Raw import unchanged', () => {
  const f = setUp();
  f.gs.deskpilotSetupSpreadsheet_(f.ss);
  const raw = f.ss.getSheetByName('Raw import');
  const fixture = readFixture();
  fixture[2][1] = new Date(Date.UTC(2026, 9, 1, 10, 40)); // a real date cell, as getValues returns it
  raw.load(fixture);
  const before = JSON.stringify(raw.dump());

  f.gs.deskpilotCleanRawImport();

  assert.equal(JSON.stringify(raw.dump()), before, 'Raw import must not change');
  const cleaned = f.ss.getSheetByName('Cleaned').dump();
  assert.equal(cleaned.length, 51); // header + 50 rows
  assert.equal(cleaned[0][0], 'ticket_id');
  assert.equal(cleaned[2][1], '2026-10-01 10:40');
  assert.ok(cleaned.every((r) => r.every((v) => typeof v === 'string')));
  assert.match(f.state.alerts[0].prompt, /Rows written to Cleaned: 50/);
});

test('Clean Raw import refuses an empty raw tab', () => {
  const f = setUp();
  f.gs.deskpilotSetupSpreadsheet_(f.ss);
  f.state.alerts.length = 0;
  f.gs.deskpilotCleanRawImport();
  assert.match(f.state.alerts[0].prompt, /has no data rows/);
});
