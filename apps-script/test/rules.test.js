'use strict';
// State rules, selection checks, settings, the webhook request and setup planning.
const test = require('node:test');
const assert = require('node:assert/strict');
const R = require('../src/Rules.js');
const S = require('../src/Schema.js');

const GOOD_SETTINGS = {
  DESKPILOT_WEBHOOK_URL: 'https://n8n.example.net/webhook/deskpilot-approval',
  DESKPILOT_WEBHOOK_SECRET: 'a-long-random-secret-value-1234',
};

function ticket(extra) {
  return Object.assign(
    {
      ticket_id: 'T-000123',
      status: 'awaiting_approval',
      subject: 'Refund for cracked candle',
      draft_reply: 'Sorry about the candle. A teammate will process your refund.',
      final_reply: '',
      approver: '',
      sent_at: '',
    },
    extra
  );
}

// --- state rules ---------------------------------------------------------------

test('approve, edit and reject run only on awaiting_approval', () => {
  for (const action of ['approve', 'reject']) {
    assert.equal(R.checkAction(action, ticket()).ok, true, action);
  }
  assert.equal(R.checkAction('edit', ticket({ final_reply: 'My own words.' })).ok, true);
  for (const status of S.ENUMS.status.filter((s) => s !== 'awaiting_approval').concat(['', 'sent'])) {
    for (const action of ['approve', 'edit', 'reject']) {
      const r = R.checkAction(action, ticket({ status, final_reply: 'x' }));
      assert.equal(r.ok, false, action + ' on ' + status);
      assert.match(r.message, /Nothing was done\.$/);
    }
  }
});

test('the wrong-state messages say what happened in plain words', () => {
  const sent = R.checkAction('approve', ticket({ status: 'approved_sent', sent_at: '2026-11-05 10:12', approver: 'sam@example.com' }));
  assert.match(sent.message, /already sent on 2026-11-05 10:12 by sam@example\.com/);
  assert.match(R.checkAction('approve', ticket({ status: 'edited_sent' })).message, /already sent/);
  assert.match(R.checkAction('reject', ticket({ status: 'rejected' })).message, /already rejected/);
  assert.match(R.checkAction('approve', ticket({ status: 'auto_replied' })).message, /answered automatically/);
  assert.match(R.checkAction('approve', ticket({ status: 'processing' })).message, /still being processed/);
  assert.match(R.checkAction('approve', ticket({ status: 'failed' })).message, /Retry failed ticket/);
  assert.match(R.checkAction('approve', ticket({ status: '' })).message, /no status/);
  assert.match(R.checkAction('approve', ticket({ status: 'Sent!' })).message, /does not recognise/);
});

test('retry runs only on failed', () => {
  assert.equal(R.checkAction('retry', ticket({ status: 'failed' })).ok, true);
  assert.match(R.checkAction('retry', ticket({ status: 'processing' })).message, /already being processed/);
  for (const status of ['awaiting_approval', 'auto_replied', 'approved_sent', 'edited_sent', 'rejected', '']) {
    const r = R.checkAction('retry', ticket({ status }));
    assert.equal(r.ok, false, status);
    assert.match(r.message, /Only failed tickets can be retried/);
  }
});

test('status is compared after trimming spaces', () => {
  assert.equal(R.checkAction('approve', ticket({ status: ' awaiting_approval ' })).ok, true);
});

test('approve needs a draft and an empty final_reply', () => {
  assert.match(R.checkAction('approve', ticket({ draft_reply: '  ' })).message, /no draft reply/);
  const typed = R.checkAction('approve', ticket({ final_reply: 'My edit' }));
  assert.equal(typed.ok, false);
  assert.match(typed.message, /use "Send edited reply"/);
});

test('edit needs a final_reply that differs from the draft', () => {
  assert.match(R.checkAction('edit', ticket()).message, /empty final_reply/);
  const same = ticket();
  same.final_reply = ' ' + same.draft_reply + ' ';
  assert.match(R.checkAction('edit', same).message, /same as the draft/);
});

test('an unknown action or a missing ticket_id is refused', () => {
  assert.equal(R.checkAction('delete', ticket()).ok, false);
  assert.match(R.checkAction('approve', ticket({ ticket_id: '' })).message, /no ticket_id/);
});

// --- selection -----------------------------------------------------------------

test('selection must be one ticket row on Tickets or Approvals', () => {
  const one = { sheetName: 'Tickets', numRanges: 1, startRow: 5, numRows: 1 };
  assert.equal(R.checkSelection(one).ok, true);
  assert.equal(R.checkSelection(Object.assign({}, one, { sheetName: 'Approvals' })).ok, true);
  assert.match(R.checkSelection(Object.assign({}, one, { numRows: 3 })).message, /You selected 3 rows/);
  assert.match(R.checkSelection(Object.assign({}, one, { numRanges: 2 })).message, /2 separate areas/);
  assert.match(R.checkSelection(Object.assign({}, one, { startRow: 1 })).message, /header/);
  assert.match(R.checkSelection(Object.assign({}, one, { sheetName: 'Daily' })).message, /Tickets or Approvals/);
});

// --- finding the row -------------------------------------------------------------

test('findTicketRows returns sheet row numbers and trims ids', () => {
  assert.deepEqual(R.findTicketRows(['T-1', ' T-2 ', 'T-3', 'T-2'], 'T-2'), [3, 5]);
  assert.deepEqual(R.findTicketRows(['T-1'], ''), []);
});

test('checkTicketRows refuses missing and duplicate tickets', () => {
  assert.deepEqual(R.checkTicketRows('T-1', [7]), { ok: true, message: '', row: 7 });
  assert.match(R.checkTicketRows('T-9', []).message, /No ticket with id "T-9"/);
  assert.match(R.checkTicketRows('T-2', [3, 5]).message, /more than once .*rows 3, 5/);
  assert.match(R.checkTicketRows('', []).message, /no ticket_id/);
});

test('rowToTicket maps header names to values', () => {
  assert.deepEqual(R.rowToTicket(['ticket_id', ' status ', ''], ['T-1', 'failed', 'x']), {
    ticket_id: 'T-1',
    status: 'failed',
  });
});

// --- settings --------------------------------------------------------------------

test('settings: missing, blank, not https, short secret, good', () => {
  const none = R.checkSettings({});
  assert.equal(none.ok, false);
  assert.match(none.message, /DESKPILOT_WEBHOOK_URL and DESKPILOT_WEBHOOK_SECRET are missing/);
  assert.match(none.message, /Project Settings/);
  assert.match(R.checkSettings({ DESKPILOT_WEBHOOK_URL: GOOD_SETTINGS.DESKPILOT_WEBHOOK_URL }).message, /DESKPILOT_WEBHOOK_SECRET is missing/);
  assert.match(
    R.checkSettings(Object.assign({}, GOOD_SETTINGS, { DESKPILOT_WEBHOOK_URL: '   ' })).message,
    /DESKPILOT_WEBHOOK_URL is missing/
  );
  assert.match(
    R.checkSettings(Object.assign({}, GOOD_SETTINGS, { DESKPILOT_WEBHOOK_URL: 'http://localhost:5678/webhook/x' })).message,
    /starts with https:\/\//
  );
  assert.match(R.checkSettings(Object.assign({}, GOOD_SETTINGS, { DESKPILOT_WEBHOOK_SECRET: 'short' })).message, /too short/);
  const good = R.checkSettings(GOOD_SETTINGS);
  assert.equal(good.ok, true);
  assert.equal(good.url, GOOD_SETTINGS.DESKPILOT_WEBHOOK_URL);
});

test('no settings message ever shows the secret', () => {
  const secret = 'short-secret';
  const props = Object.assign({}, GOOD_SETTINGS, { DESKPILOT_WEBHOOK_SECRET: secret });
  assert.ok(!R.checkSettings(props).message.includes(secret));
  assert.ok(!R.describeSettings(props).includes(secret));
  assert.ok(!R.describeSettings(GOOD_SETTINGS).includes(GOOD_SETTINGS.DESKPILOT_WEBHOOK_SECRET));
  assert.match(R.describeSettings(GOOD_SETTINGS), /host n8n\.example\.net/);
  assert.match(R.describeSettings({}), /MISSING/);
});

test('approver must be an email', () => {
  assert.equal(R.checkApprover('sam@example.com').email, 'sam@example.com');
  assert.match(R.checkApprover('').message, /could not read the email/);
  assert.equal(R.checkApprover('not an email').ok, false);
});

// --- the request -------------------------------------------------------------------

test('request body matches docs/CONTRACT.md for each action', () => {
  const t = ticket({ final_reply: 'Edited text' });
  assert.deepEqual(R.buildWebhookBody('approve', t, 'sam@example.com'), {
    ticket_id: 'T-000123',
    action: 'approve',
    approver: 'sam@example.com',
  });
  assert.deepEqual(R.buildWebhookBody('edit', t, 'sam@example.com'), {
    ticket_id: 'T-000123',
    action: 'edit',
    approver: 'sam@example.com',
    final_reply: 'Edited text',
  });
  assert.equal(R.buildWebhookBody('reject', t, 'a@b.co').action, 'reject');
  assert.equal(R.buildWebhookBody('retry', t, 'a@b.co').action, 'retry');
  assert.throws(() => R.buildWebhookBody('delete', t, 'a@b.co'));
});

test('request puts the secret in X-DeskPilot-Key and nowhere else', () => {
  const settings = R.checkSettings(GOOD_SETTINGS);
  const req = R.buildWebhookRequest('approve', ticket(), 'sam@example.com', settings);
  assert.equal(req.url, GOOD_SETTINGS.DESKPILOT_WEBHOOK_URL);
  assert.equal(req.params.method, 'post');
  assert.equal(req.params.contentType, 'application/json');
  assert.equal(req.params.muteHttpExceptions, true);
  assert.equal(req.params.followRedirects, false);
  assert.deepEqual(req.params.headers, { 'X-DeskPilot-Key': GOOD_SETTINGS.DESKPILOT_WEBHOOK_SECRET });
  assert.ok(!req.params.payload.includes(GOOD_SETTINGS.DESKPILOT_WEBHOOK_SECRET));
  assert.deepEqual(JSON.parse(req.params.payload), {
    ticket_id: 'T-000123',
    action: 'approve',
    approver: 'sam@example.com',
  });
});

test('confirm prompts show what will be sent', () => {
  const t = ticket({ final_reply: 'Edited text' });
  assert.match(R.confirmPrompt('approve', t).text, /Sorry about the candle/);
  assert.match(R.confirmPrompt('edit', t).text, /Edited text/);
  assert.match(R.confirmPrompt('reject', t).text, /will not send any reply/);
  assert.match(R.confirmPrompt('retry', t).text, /back to the agent/);
  const long = R.confirmPrompt('approve', ticket({ draft_reply: 'x'.repeat(2000) })).text;
  assert.ok(long.length < 700);
});

// --- n8n's answer ------------------------------------------------------------------

test('responses are explained in plain words', () => {
  assert.equal(R.describeResponse(200, '', 'approve', 'T-1').ok, true);
  assert.match(R.describeResponse(200, '{"ok":true}', 'approve', 'T-1').message, /approved_sent/);
  assert.match(R.describeResponse(200, '', 'edit', 'T-1').message, /edited_sent/);
  assert.match(R.describeResponse(204, '', 'reject', 'T-1').message, /"rejected"/);
  assert.match(R.describeResponse(200, '', 'retry', 'T-1').message, /"processing"/);
  assert.match(R.describeResponse(401, '', 'approve', 'T-1').message, /secret did not match/);
  assert.match(R.describeResponse(403, '', 'approve', 'T-1').message, /secret did not match/);
  assert.match(R.describeResponse(404, '', 'approve', 'T-1').message, /could not find the webhook/);
  const conflict = R.describeResponse(409, '{"message":"already sent"}', 'approve', 'T-1');
  assert.equal(conflict.ok, false);
  assert.match(conflict.message, /n8n said: already sent/);
  assert.match(R.describeResponse(422, '', 'edit', 'T-1').message, /incomplete or invalid/);
  assert.match(R.describeResponse(302, '', 'edit', 'T-1').message, /redirects/);
  assert.match(R.describeResponse(500, 'boom', 'approve', 'T-1').message, /may or may not have gone out[\s\S]*n8n said: boom/);
  assert.match(R.describeResponse(418, '', 'approve', 'T-1').message, /unexpected code 418/);
});

test('fetch errors name the host but not the path or secret', () => {
  const msg = R.describeFetchError('Timeout', 'https://n8n.example.net/webhook/secret-path');
  assert.match(msg, /n8n\.example\.net/);
  assert.ok(!msg.includes('secret-path'));
});

// --- setup planning ------------------------------------------------------------------

test('planHeader: empty row is written in full', () => {
  const p = R.planHeader(['', '', ''], S.TICKET_COLUMNS);
  assert.equal(p.action, 'write');
  assert.deepEqual(p.header, S.TICKET_COLUMNS);
});

test('planHeader: complete header, even reordered or with extras, is left alone', () => {
  assert.equal(R.planHeader(S.TICKET_COLUMNS, S.TICKET_COLUMNS).action, 'ok');
  const shuffled = S.TICKET_COLUMNS.slice().reverse().concat(['notes']);
  const p = R.planHeader(shuffled, S.TICKET_COLUMNS);
  assert.equal(p.action, 'ok');
  assert.deepEqual(p.header, shuffled);
  assert.deepEqual(p.extra, ['notes']);
});

test('planHeader: missing columns are appended, nothing moves', () => {
  const existing = S.TICKET_COLUMNS.filter((c) => c !== 'approver' && c !== 'sent_at');
  const p = R.planHeader(existing.concat(['', '']), S.TICKET_COLUMNS);
  assert.equal(p.action, 'append');
  assert.deepEqual(p.missing, ['approver', 'sent_at']);
  assert.deepEqual(p.header, existing.concat(['approver', 'sent_at']));
});

test('planHeader: a repeated expected column stops setup', () => {
  const p = R.planHeader(S.TICKET_COLUMNS.concat(['status']), S.TICKET_COLUMNS);
  assert.equal(p.action, 'conflict');
  assert.deepEqual(p.duplicates, ['status']);
});

// --- formulas ------------------------------------------------------------------------

test('Approvals formula selects the view columns where status is awaiting_approval', () => {
  const f = R.approvalsFormula(S.headerPositions(S.TICKET_COLUMNS));
  assert.equal(
    f,
    "=IFERROR(QUERY('Tickets'!A2:V, \"select A, B, C, G, I, E, F, J, K, L where L = 'awaiting_approval' order by B\", 0), \"Nothing is waiting for approval.\")"
  );
});

test('Approvals formula follows the columns when they are not in the standard order', () => {
  const header = S.TICKET_COLUMNS.slice().reverse();
  const f = R.approvalsFormula(S.headerPositions(header));
  // status is column 11 (K) when reversed, received_at is column 21 (U).
  assert.match(f, /where K = 'awaiting_approval' order by U/);
  assert.match(f, /^=IFERROR\(QUERY\('Tickets'!A2:V,/);
});

test('Daily formula reads the right columns and labels the output', () => {
  const f = R.dailyFormula(S.headerPositions(S.TICKET_COLUMNS));
  assert.match(f, /^=IFERROR\(QUERY\(LET\(keep, ARRAYFORMULA\('Tickets'!A2:A <> ""\)/);
  assert.match(f, /FILTER\('Tickets'!B2:B, keep\)/);
  assert.match(
    f,
    /FILTER\('Tickets'!G2:G, keep\), FILTER\('Tickets'!H2:H, keep\), MAP\(FILTER\('Tickets'!R2:R, keep\), LAMBDA\(c, IF\(ISNUMBER\(c\), c, IFERROR\(VALUE\(c\), 0\)\)\)\)/
  );
  assert.match(f, /REGEXMATCH\(TO_TEXT\(x\), "\^\\d\{4\}-\\d\{2\}-\\d\{2\}"\)/);
  assert.match(f, /label Col1 'date', Col2 'category', Col3 'decision', sum\(Col5\) 'tickets', sum\(Col4\) 'cost_usd'/);
  assert.match(f, /\{"date", "category", "decision", "tickets", "cost_usd"\}\)$/);
  // Brackets balance, so Sheets can at least parse the shape.
  let depth = 0;
  for (const ch of f.replace(/"[^"]*"/g, '""')) {
    if (ch === '(') depth++;
    if (ch === ')') depth--;
    assert.ok(depth >= 0);
  }
  assert.equal(depth, 0);
});

test('formulas refuse a Tickets tab that lacks a needed column', () => {
  const positions = S.headerPositions(S.TICKET_COLUMNS.filter((c) => c !== 'status'));
  assert.throws(() => R.approvalsFormula(positions), /no "status" column/);
  assert.throws(() => R.dailyFormula(S.headerPositions(['ticket_id'])), /no "received_at" column/);
});
