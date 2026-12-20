/**
 * DeskPilot Sheet schema: tab names, Tickets columns and the fixed value lists.
 *
 * Plain JavaScript that runs in Google Apps Script and under Node.
 * Sources of truth: docs/ARCHITECTURE.md (tabs, columns, statuses) and
 * agent/core/types.py (channel, decision, handoff_reason, category).
 * test/schema.test.js checks this file against both, so they cannot drift.
 */
var DeskPilotSchema = (function () {
  var TABS = {
    TICKETS: 'Tickets',
    APPROVALS: 'Approvals',
    DAILY: 'Daily',
    RAW: 'Raw import',
    CLEANED: 'Cleaned',
  };

  var TAB_ORDER = [TABS.TICKETS, TABS.APPROVALS, TABS.DAILY, TABS.RAW, TABS.CLEANED];

  var TICKET_COLUMNS = [
    'ticket_id',
    'received_at',
    'channel',
    'customer_ref',
    'subject',
    'message',
    'category',
    'decision',
    'handoff_reason',
    'draft_reply',
    'final_reply',
    'status',
    'approver',
    'model',
    'prompt_version',
    'input_tokens',
    'output_tokens',
    'cost_usd',
    'latency_ms',
    'tools_used',
    'trace_id',
    'sent_at',
  ];

  var STATUS = {
    PROCESSING: 'processing',
    AUTO_REPLIED: 'auto_replied',
    AWAITING_APPROVAL: 'awaiting_approval',
    APPROVED_SENT: 'approved_sent',
    EDITED_SENT: 'edited_sent',
    REJECTED: 'rejected',
    FAILED: 'failed',
  };

  // Columns with a fixed list of allowed values. Keys are Tickets column names.
  var ENUMS = {
    channel: ['web_form', 'chat', 'email'],
    decision: ['auto_reply', 'handoff'],
    handoff_reason: [
      'refund_or_money',
      'legal_or_safety',
      'privacy_request',
      'angry_or_abusive',
      'asks_for_human',
      'not_grounded',
      'needs_write_action',
      'tool_error',
      'cannot_identify',
      'injection_suspected',
    ],
    category: [
      'order_status',
      'shipping',
      'returns',
      'refunds',
      'order_change',
      'product_question',
      'warranty',
      'payment',
      'account_privacy',
      'complaint',
      'other',
    ],
    status: [
      STATUS.PROCESSING,
      STATUS.AUTO_REPLIED,
      STATUS.AWAITING_APPROVAL,
      STATUS.APPROVED_SENT,
      STATUS.EDITED_SENT,
      STATUS.REJECTED,
      STATUS.FAILED,
    ],
  };

  // What the Approvals tab shows, in order. All are Tickets columns.
  var APPROVALS_COLUMNS = [
    'ticket_id',
    'received_at',
    'channel',
    'category',
    'handoff_reason',
    'subject',
    'message',
    'draft_reply',
    'final_reply',
    'status',
  ];

  // What the Daily tab holds: one row per day, category and decision.
  var DAILY_COLUMNS = ['date', 'category', 'decision', 'tickets', 'cost_usd'];

  // Names of the Script Properties the menu reads. Values never live in code.
  var SETTINGS = {
    WEBHOOK_URL: 'DESKPILOT_WEBHOOK_URL',
    WEBHOOK_SECRET: 'DESKPILOT_WEBHOOK_SECRET',
  };

  // Header that carries the secret, as agreed in docs/CONTRACT.md.
  var SECRET_HEADER = 'X-DeskPilot-Key';

  /** 1 -> "A", 26 -> "Z", 27 -> "AA". */
  function columnLetter(n) {
    if (typeof n !== 'number' || n < 1 || Math.floor(n) !== n) {
      throw new Error('columnLetter needs a whole number from 1, got ' + n);
    }
    var s = '';
    while (n > 0) {
      var r = (n - 1) % 26;
      s = String.fromCharCode(65 + r) + s;
      n = Math.floor((n - 1) / 26);
    }
    return s;
  }

  /** Map of header name -> 1-based column number. Blank headers are skipped. */
  function headerPositions(headerRow) {
    var map = {};
    for (var i = 0; i < headerRow.length; i++) {
      var name = String(headerRow[i] === null || headerRow[i] === undefined ? '' : headerRow[i]).trim();
      if (name && !(name in map)) map[name] = i + 1;
    }
    return map;
  }

  return {
    TABS: TABS,
    TAB_ORDER: TAB_ORDER,
    TICKET_COLUMNS: TICKET_COLUMNS,
    STATUS: STATUS,
    ENUMS: ENUMS,
    APPROVALS_COLUMNS: APPROVALS_COLUMNS,
    DAILY_COLUMNS: DAILY_COLUMNS,
    SETTINGS: SETTINGS,
    SECRET_HEADER: SECRET_HEADER,
    columnLetter: columnLetter,
    headerPositions: headerPositions,
  };
})();

if (typeof module !== 'undefined' && module.exports) {
  module.exports = DeskPilotSchema;
}
