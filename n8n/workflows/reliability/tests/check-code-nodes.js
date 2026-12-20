// Offline checks for the Code steps in the reliability workflows.
// The code is read straight from the workflow JSON files, so these checks test exactly what n8n imports.
// n8n's globals ($, $input, $workflow, $getWorkflowStaticData) are faked. No n8n, no network.
// Run from the project folder:  node n8n/workflows/reliability/tests/check-code-nodes.js
const fs = require('fs');
const path = require('path');
const assert = require('assert');

const DIR = path.join(__dirname, '..');
const SOURCES = {
  'watchdog-evaluate.js': ['watchdog.json', 'Evaluate checks'],
  'error-build.js': ['error-handler.json', 'Build alert'],
  'send-format.js': ['send-alert.json', 'Format alert'],
  'weekly-build.js': ['weekly-report.json', 'Build report'],
};
function codeOf(key) {
  const [file, nodeName] = SOURCES[key];
  const wf = JSON.parse(fs.readFileSync(path.join(DIR, file), 'utf8'));
  const node = wf.nodes.find((n) => n.name === nodeName);
  if (!node) throw new Error(`${file} has no step named "${nodeName}"`);
  return node.parameters.jsCode;
}

function runCode(key, { nodes = {}, input = [], staticData = {}, workflowId = 'dpRelWatchdog001', now }) {
  const body = codeOf(key);
  const $ = (name) => {
    if (!(name in nodes)) throw new Error(`node "${name}" has no output`);
    const items = nodes[name].map((json) => ({ json }));
    return { all: () => items, first: () => items[0] };
  };
  const $input = { all: () => input.map((json) => ({ json })) };
  const RealDate = Date;
  if (now) {
    const fixed = new RealDate(now).getTime();
    global.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [fixed])); } static now() { return fixed; } };
  }
  try {
    const fn = new Function('$', '$input', '$workflow', '$getWorkflowStaticData', body);
    return fn($, $input, { id: workflowId }, () => staticData);
  } finally {
    global.Date = RealDate;
  }
}

const baseSettings = {
  N8N_EDITOR_URL: 'http://localhost:5678', AGENT_HEALTH_URL: 'http://agent:8000/health',
  HEARTBEAT_URL: 'https://hc.example/ping/abc', SHEET_ID: 'sheet123', TICKETS_TAB: 'Tickets',
  ERROR_HANDLER_NAME: 'DeskPilot - Error handler', SEND_ALERT_NAME: 'DeskPilot - Send alert',
  EXPECTED_RUNS: '{"DeskPilot - Weekly report": 10140}', WATCH_OUTPUTS: '{"DeskPilot - Process ticket": "*"}',
  EXEMPT_FROM_ERROR_HANDLER: [], STUCK_MINUTES: 10, LONG_RUNNING_MINUTES: 15, EXECUTIONS_PER_WORKFLOW: 20, INCIDENT_HISTORY_DAYS: 35,
};
const EH = 'dpRelErrHandler1';
const wf = (id, name, extra = {}) => ({ id, name, activeVersionId: 'v1', isArchived: false, settings: { errorWorkflow: EH }, nodes: [], updatedAt: '2026-12-01T00:00:00Z', ...extra });
const healthyWorkflows = () => [
  wf(EH, 'DeskPilot - Error handler', { settings: {}, nodes: [{ type: 'n8n-nodes-base.errorTrigger' }] }),
  wf('dpRelSendAlert01', 'DeskPilot - Send alert'),
  wf('dpRelWatchdog001', 'DeskPilot - Watchdog'),
  wf('dpRelWeeklyRpt01', 'DeskPilot - Weekly report'),
  wf('proc1', 'DeskPilot - Process ticket'),
];
const runData = (lastNode, items) => ({ resultData: { lastNodeExecuted: lastNode, runData: { [lastNode]: [{ data: { main: [Array.from({ length: items }, () => ({ json: {} }))] } }] } } });
const healthyExecs = (t) => [
  { id: '50', workflowId: 'dpRelWeeklyRpt01', mode: 'trigger', status: 'success', startedAt: '2026-12-14T08:00:00Z' },
  { id: '51', workflowId: 'proc1', mode: 'integrated', status: 'success', startedAt: t, data: runData('Update row', 1) },
];
const scenario = (over = {}) => ({
  Settings: [baseSettings],
  'Get all workflows': healthyWorkflows(),
  'Get recent executions': healthyExecs('2026-12-20T09:58:00Z'),
  'Check agent service': [{ statusCode: 200, body: { status: 'ok' }, headers: {} }],
  'Read tickets in processing': [{}],
  ...over,
});
const evalAt = (now, nodes, sd) => runCode('watchdog-evaluate.js', { nodes, staticData: sd, now })[0].json;

let passed = 0;
const t = (name, f) => { f(); passed++; console.log(`ok - ${name}`); };

// ---- Watchdog ----
t('healthy system: no alert, heartbeat sent, lastRunAt stored', () => {
  const sd = {};
  const r = evalAt('2026-12-20T10:00:00Z', scenario(), sd);
  assert.strictEqual(r.sendAlert, false, r.alertMessage);
  assert.strictEqual(r.sendHeartbeat, true);
  assert.deepStrictEqual(r.openProblems, []);
  assert.strictEqual(sd.lastRunAt, '2026-12-20T10:00:00.000Z');
});

t('agent down: alert once when it starts, silent while it lasts, alert when it clears', () => {
  const sd = { lastRunAt: '2026-12-20T09:55:00Z' };
  const down = { 'Check agent service': [{ error: { message: 'connect ECONNREFUSED 172.18.0.3:8000' } }] };
  const r1 = evalAt('2026-12-20T10:00:00Z', scenario(down), sd);
  assert.strictEqual(r1.sendAlert, true);
  assert.deepStrictEqual(r1.newProblems, ['agent_down']);
  assert.match(r1.alertMessage, /Agent service is down/);
  assert.match(r1.alertMessage, /ECONNREFUSED/);
  sd.undelivered = null; // the "Mark alert delivered" step ran
  const r2 = evalAt('2026-12-20T10:05:00Z', scenario(down), sd);
  assert.strictEqual(r2.sendAlert, false, 'must not repeat the same alert');
  assert.deepStrictEqual(r2.openProblems, ['agent_down']);
  const r3 = evalAt('2026-12-20T10:10:00Z', scenario(), sd);
  assert.strictEqual(r3.sendAlert, true);
  assert.deepStrictEqual(r3.clearedProblems, ['agent_down']);
  assert.strictEqual(r3.alertSeverity, 'resolved');
  assert.ok(sd.incidents.some((i) => i.key === 'agent_down' && i.clearedAt));
});

t('agent answers 503 / wrong body: still down', () => {
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Check agent service': [{ statusCode: 503, body: { detail: 'x' } }] }), {});
  assert.ok(r.newProblems.includes('agent_down'));
});

t('error handler unpublished, and a workflow without it attached', () => {
  const wfs = healthyWorkflows();
  wfs[0].activeVersionId = null;
  wfs[4].settings = {};
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get all workflows': wfs }), {});
  assert.ok(r.newProblems.includes('eh_unpublished'));
  assert.ok(r.newProblems.includes('eh_not_attached:proc1'));
});

t('error handler missing entirely', () => {
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get all workflows': healthyWorkflows().slice(1) }), {});
  assert.ok(r.newProblems.includes('eh_missing'));
});

t('Send alert unpublished: heartbeat withheld', () => {
  const wfs = healthyWorkflows(); wfs[1].activeVersionId = null;
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get all workflows': wfs }), {});
  assert.ok(r.newProblems.includes('send_alert_unpublished'));
  assert.strictEqual(r.sendHeartbeat, false);
});

t('successful run with zero items is a problem', () => {
  const execs = healthyExecs('2026-12-20T09:58:00Z');
  execs[1].data = runData('Update row', 0);
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get recent executions': execs }), { lastRunAt: '2026-12-20T09:55:00Z' });
  assert.ok(r.newProblems.includes('empty_success:proc1'), JSON.stringify(r.newProblems));
  assert.match(r.alertMessage, /produced nothing/);
});

t('missed run: weekly report silent for 8 days', () => {
  const execs = healthyExecs('2026-12-20T09:58:00Z');
  execs[0].startedAt = '2026-12-12T08:00:00Z';
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get recent executions': execs }), {});
  assert.ok(r.newProblems.includes('missed_run:dpRelWeeklyRpt01'));
});

t('expected workflow unpublished', () => {
  const wfs = healthyWorkflows(); wfs[3].activeVersionId = null;
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get all workflows': wfs }), {});
  assert.ok(r.newProblems.includes('not_published:dpRelWeeklyRpt01'));
});

t('crashed run is reported even when error handler is attached; attached error is not double-reported', () => {
  const execs = healthyExecs('2026-12-20T09:58:00Z');
  execs.push({ id: '52', workflowId: 'proc1', mode: 'integrated', status: 'crashed', startedAt: '2026-12-20T09:57:00Z' });
  execs.push({ id: '53', workflowId: 'proc1', mode: 'integrated', status: 'error', startedAt: '2026-12-20T09:56:00Z' });
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get recent executions': execs }), { lastRunAt: '2026-12-20T09:55:00Z' });
  assert.ok(r.newProblems.includes('failed_runs:proc1'));
  assert.match(r.alertMessage, /1 failed or crashed/);
});

t('hung run', () => {
  const execs = healthyExecs('2026-12-20T09:58:00Z');
  execs.push({ id: '54', workflowId: 'proc1', mode: 'integrated', status: 'running', startedAt: '2026-12-20T09:30:00Z' });
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get recent executions': execs }), {});
  assert.ok(r.newProblems.includes('long_running:proc1'));
});

t('stuck ticket: alerted only after STUCK_MINUTES of being seen in processing, cleared after', () => {
  const sd = {};
  const rows = { 'Read tickets in processing': [{ ticket_id: 'T-000123', status: 'processing', received_at: '2026-12-20T09:59:00Z' }] };
  const r1 = evalAt('2026-12-20T10:00:00Z', scenario(rows), sd);
  assert.ok(!r1.newProblems.some((k) => k.startsWith('stuck:')));
  const r2 = evalAt('2026-12-20T10:05:00Z', scenario(rows), sd);
  assert.ok(!r2.newProblems.some((k) => k.startsWith('stuck:')));
  const r3 = evalAt('2026-12-20T10:10:00Z', scenario(rows), sd);
  assert.deepStrictEqual(r3.newProblems, ['stuck:T-000123']);
  const r4 = evalAt('2026-12-20T10:15:00Z', scenario(), sd);
  assert.deepStrictEqual(r4.clearedProblems, ['stuck:T-000123']);
});

t('n8n API unreadable: one alert, earlier error-handler problems kept, not falsely cleared', () => {
  const sd = { open: { 'eh_not_attached:proc1': { severity: 'warning', title: 'x', since: '2026-12-20T09:00:00Z' } }, lastRunAt: '2026-12-20T09:55:00Z' };
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get all workflows': [{ error: { message: '401 unauthorized' } }], 'Get recent executions': [{ error: 'x' }] }), sd);
  assert.deepStrictEqual(r.newProblems, ['n8n_api']);
  assert.deepStrictEqual(r.clearedProblems, []);
  assert.ok(r.openProblems.includes('eh_not_attached:proc1'));
});

t('placeholders: coverage gaps reported once, no heartbeat', () => {
  const sd = {};
  const s = { ...baseSettings, SHEET_ID: 'REPLACE_ME_SHEET_ID', HEARTBEAT_URL: 'REPLACE_ME_HEARTBEAT_URL' };
  const r1 = evalAt('2026-12-20T10:00:00Z', scenario({ Settings: [s], 'Read tickets in processing': [{ error: { message: 'bad id' } }] }), sd);
  assert.ok(r1.newProblems.includes('gap_stuck_check') && r1.newProblems.includes('gap_heartbeat'));
  assert.strictEqual(r1.sendHeartbeat, false);
  sd.undelivered = null;
  const r2 = evalAt('2026-12-20T10:05:00Z', scenario({ Settings: [s], 'Read tickets in processing': [{ error: { message: 'bad id' } }] }), sd);
  assert.strictEqual(r2.sendAlert, false);
});

t('undelivered alert is repeated next run', () => {
  const sd = {};
  const down = { 'Check agent service': [{ error: { message: 'refused' } }] };
  evalAt('2026-12-20T10:00:00Z', scenario(down), sd); // Send alert failed: undelivered stays set
  const r2 = evalAt('2026-12-20T10:05:00Z', scenario(down), sd);
  assert.strictEqual(r2.sendAlert, true);
  assert.match(r2.alertMessage, /could not be delivered/);
});

// ---- Error handler ----
const ehSettings = { N8N_EDITOR_URL: 'http://localhost:5678', REPEAT_WINDOW_MINUTES: 10 };
const failed = { execution: { id: '231', url: 'http://localhost:5678/workflow/proc1/executions/231', error: { message: 'Request failed with status code 503', description: 'pipeline unavailable' }, lastNodeExecuted: 'Call agent', mode: 'webhook' }, workflow: { id: 'proc1', name: 'DeskPilot - Process ticket' } };
t('error handler: one alert with workflow, node, error, link', () => {
  const sd = {};
  const r = runCode('error-build.js', { nodes: { Settings: [ehSettings], 'Error Trigger': [failed] }, staticData: sd, now: '2026-12-20T10:00:00Z' });
  assert.strictEqual(r.length, 1);
  const a = r[0].json;
  assert.match(a.message, /Workflow: DeskPilot - Process ticket/);
  assert.match(a.message, /Failed node: Call agent/);
  assert.match(a.message, /503/);
  assert.strictEqual(a.link, failed.execution.url);
});
t('error handler: identical failure within window counted, then mentioned after', () => {
  const sd = {};
  const go = (now) => runCode('error-build.js', { nodes: { Settings: [ehSettings], 'Error Trigger': [failed] }, staticData: sd, now });
  assert.strictEqual(go('2026-12-20T10:00:00Z').length, 1);
  assert.strictEqual(go('2026-12-20T10:01:00Z').length, 0);
  assert.strictEqual(go('2026-12-20T10:02:00Z').length, 0);
  const later = go('2026-12-20T10:20:00Z');
  assert.strictEqual(later.length, 1);
  assert.match(later[0].json.message, /2 more time/);
});
t('error handler: trigger failure shape', () => {
  const r = runCode('error-build.js', { nodes: { Settings: [ehSettings], 'Error Trigger': [{ trigger: { error: { message: 'IMAP login failed', node: { name: 'Mailbox' } }, mode: 'trigger' }, workflow: { id: 'mail1', name: 'DeskPilot - Intake email' } }] }, staticData: {} });
  assert.match(r[0].json.title, /Trigger failed/);
  assert.match(r[0].json.message, /Failed node: Mailbox/);
  assert.strictEqual(r[0].json.link, 'http://localhost:5678/workflow/mail1');
});

// ---- Send alert ----
const alertIn = [{ title: 'Run failed: X', message: 'Error: a < b & c', severity: 'critical', source: 'test', link: 'http://l' }];
t('send alert: placeholder channel routes to the stop-with-error step', () => {
  const r = runCode('send-format.js', { nodes: { Settings: [{ ALERT_CHANNEL: 'REPLACE_ME_ALERT_CHANNEL' }], 'When called by another workflow': alertIn } });
  assert.strictEqual(r[0].json.route, 4);
});
t('send alert: telegram set, HTML escaped', () => {
  const r = runCode('send-format.js', { nodes: { Settings: [{ ALERT_CHANNEL: 'telegram', TELEGRAM_CHAT_ID: '123' }], 'When called by another workflow': alertIn } });
  assert.strictEqual(r[0].json.route, 0);
  assert.match(r[0].json.html, /a &lt; b &amp; c/);
});
t('send alert: email chosen but address missing', () => {
  const r = runCode('send-format.js', { nodes: { Settings: [{ ALERT_CHANNEL: 'email', ALERT_EMAIL_TO: 'REPLACE_ME_ALERT_EMAIL_TO', ALERT_EMAIL_FROM: 'a@b' }], 'When called by another workflow': alertIn } });
  assert.strictEqual(r[0].json.route, 4);
  assert.match(r[0].json.problem, /ALERT_EMAIL_TO/);
});

// ---- Weekly report ----
const rows = [
  { ticket_id: 'T-1', received_at: '2026-12-15T10:00:00Z', channel: 'email', decision: 'auto_reply', status: 'auto_replied', cost_usd: 0.002, latency_ms: 2000 },
  { ticket_id: 'T-2', received_at: '2026-12-16T10:00:00Z', channel: 'web_form', decision: 'handoff', handoff_reason: 'refund_or_money', status: 'approved_sent', cost_usd: 0.003, latency_ms: 3000 },
  { ticket_id: 'T-3', received_at: '2026-12-17T10:00:00Z', channel: 'chat', decision: 'auto_reply', status: 'auto_replied', cost_usd: 0.001, latency_ms: 1000 },
  { ticket_id: 'T-0', received_at: '2026-12-10T10:00:00Z', channel: 'chat', decision: 'auto_reply', status: 'auto_replied' },
];
const wdWf = { id: 'dpRelWatchdog001', name: 'DeskPilot - Watchdog', staticData: { global: { lastRunAt: '2026-12-21T07:55:00Z', open: {}, incidents: [
  { key: 'agent_down', title: 'Agent service is down', severity: 'critical', startedAt: '2026-12-18T10:00:00.000Z', clearedAt: null },
  { key: 'agent_down', title: 'Agent service is down', severity: 'critical', startedAt: '2026-12-18T10:00:00.000Z', clearedAt: '2026-12-18T10:20:00.000Z' },
] } } };
const wSettings = { N8N_EDITOR_URL: 'http://localhost:5678', SHEET_ID: 's', TICKETS_TAB: 'Tickets', WATCHDOG_NAME: 'DeskPilot - Watchdog', REPORT_DAYS: 7, MINUTES_SAVED_PER_AUTO_REPLY: 'REPLACE_ME_MINUTES_SAVED_PER_AUTO_REPLY', MINUTES_SAVED_PER_APPROVED_DRAFT: 'REPLACE_ME_MINUTES_SAVED_PER_APPROVED_DRAFT' };
t('weekly report: figures, no invented hours until minutes are set', () => {
  const r = runCode('weekly-build.js', { nodes: { Settings: [wSettings], 'Read all tickets': rows, 'Get all workflows': [wdWf], 'Get failed executions': [{ id: '9', workflowId: 'dpRelWatchdog001', startedAt: '2026-12-19T00:00:00Z' }] }, workflowId: 'dpRelWeeklyRpt01', now: '2026-12-21T08:00:00Z' })[0].json;
  assert.match(r.message, /Received: 3 \(previous 7 days: 1\)/);
  assert.match(r.message, /2 of 3 = 67%/);
  assert.match(r.message, /refund_or_money 1/);
  assert.match(r.message, /Not calculated/);
  assert.match(r.message, /Watchdog raised 1 incident/);
  assert.match(r.message, /20 min/);
  assert.match(r.message, /Failed runs in n8n: 1/);
});
t('weekly report: hours shown with the assumption once minutes are set', () => {
  const s = { ...wSettings, MINUTES_SAVED_PER_AUTO_REPLY: '6', MINUTES_SAVED_PER_APPROVED_DRAFT: '3' };
  const r = runCode('weekly-build.js', { nodes: { Settings: [s], 'Read all tickets': rows, 'Get all workflows': [wdWf], 'Get failed executions': [{}] }, now: '2026-12-21T08:00:00Z' })[0].json;
  assert.match(r.message, /About 0\.3 hours/); // 2*6 + 1*3 = 15 min
  assert.match(r.message, /setting chosen by the owner, not measured/);
});

t('failed executions read (input passed through) is reported, and gives no false missed-run alarm', () => {
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get recent executions': [{ id: 'proc1', name: 'DeskPilot - Process ticket' }, { id: 'dpRelWeeklyRpt01', name: 'DeskPilot - Weekly report' }] }), {});
  assert.ok(r.newProblems.includes('n8n_api_executions'), JSON.stringify(r.newProblems));
  assert.ok(!r.newProblems.some((k) => k.startsWith('missed_run')), JSON.stringify(r.newProblems));
});
t('failed workflows read (Settings item passed through) is reported as API unreadable', () => {
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Get all workflows': [baseSettings] }), {});
  assert.deepStrictEqual(r.newProblems, ['n8n_api']);
});
t('weekly report: failed executions read becomes a stated gap', () => {
  const r = runCode('weekly-build.js', { nodes: { Settings: [wSettings], 'Read all tickets': rows, 'Get all workflows': [wSettings], 'Get failed executions': [wSettings] }, now: '2026-12-21T08:00:00Z' })[0].json;
  assert.match(r.message, /Failed-run count is missing/);
  assert.match(r.message, /Incident figures are missing/);
});

t('switched-off Sheet step (previous data passed through) is a stated gap, not a silent pass', () => {
  const r = evalAt('2026-12-20T10:00:00Z', scenario({ 'Read tickets in processing': [{ statusCode: 200, body: { status: 'ok' } }] }), {});
  assert.deepStrictEqual(r.newProblems, ['gap_stuck_check']);
  assert.strictEqual(r.checks.stuck_tickets, 'not running: no ticket rows');
});
t('weekly report: switched-off Sheet step is a stated gap, not "Received: 0"', () => {
  const r = runCode('weekly-build.js', { nodes: { Settings: [wSettings], 'Read all tickets': [wSettings], 'Get all workflows': [wdWf], 'Get failed executions': [{}] }, now: '2026-12-21T08:00:00Z' })[0].json;
  assert.match(r.message, /returned something other than ticket rows/);
  assert.doesNotMatch(r.message, /Received: 0/);
});

console.log(`\n${passed} checks passed`);

