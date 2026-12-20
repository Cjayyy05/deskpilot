'use strict';
// The Sheet schema must match the architecture document and the Python types.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { REPO } = require('./helpers');
const S = require('../src/Schema.js');

const architecture = fs.readFileSync(path.join(REPO, 'docs', 'ARCHITECTURE.md'), 'utf8');
const types = fs.readFileSync(path.join(REPO, 'agent', 'core', 'types.py'), 'utf8');

function pythonEnum(name) {
  const block = new RegExp('class ' + name + '\\(StrEnum\\):([\\s\\S]*?)(?:\\n\\n\\n|\\nclass )').exec(types);
  assert.ok(block, 'enum ' + name + ' not found in types.py');
  return [...block[1].matchAll(/^\s+[A-Z_]+ = "([a-z_]+)"/gm)].map((m) => m[1]);
}

test('Tickets columns match docs/ARCHITECTURE.md exactly, in order', () => {
  const line = /`Tickets` columns: (.+)\./.exec(architecture);
  assert.ok(line, 'Tickets columns line not found');
  const documented = [...line[1].matchAll(/`([a-z_]+)`/g)].map((m) => m[1]);
  assert.equal(documented.length, 22);
  assert.deepEqual(S.TICKET_COLUMNS, documented);
});

test('tab names match docs/ARCHITECTURE.md', () => {
  const section = architecture.split('## Google Sheet')[1].split('Tickets` columns')[0];
  const documented = [...section.matchAll(/^\| `([^`]+)` \|/gm)].map((m) => m[1]);
  assert.deepEqual(S.TAB_ORDER, documented);
});

test('statuses match the state diagram in docs/ARCHITECTURE.md', () => {
  const diagram = /stateDiagram-v2([\s\S]*?)```/.exec(architecture)[1];
  const states = new Set();
  for (const m of diagram.matchAll(/([a-z_]+|\[\*\]) --> ([a-z_]+)/g)) {
    if (m[1] !== '[*]') states.add(m[1]);
    states.add(m[2]);
  }
  assert.deepEqual([...states].sort(), S.ENUMS.status.slice().sort());
});

test('fixed-value lists match the enums in agent/core/types.py', () => {
  assert.deepEqual(S.ENUMS.channel, pythonEnum('Channel'));
  assert.deepEqual(S.ENUMS.decision, pythonEnum('Decision'));
  assert.deepEqual(S.ENUMS.handoff_reason, pythonEnum('HandoffReason'));
  assert.deepEqual(S.ENUMS.category, pythonEnum('Category'));
});

test('every fixed-value list and view column is a Tickets column', () => {
  for (const c of Object.keys(S.ENUMS)) assert.ok(S.TICKET_COLUMNS.includes(c), c);
  for (const c of S.APPROVALS_COLUMNS) assert.ok(S.TICKET_COLUMNS.includes(c), c);
});

test('the secret header matches docs/CONTRACT.md', () => {
  const contract = fs.readFileSync(path.join(REPO, 'docs', 'CONTRACT.md'), 'utf8');
  const sheetSection = contract.split('## The Sheet and n8n')[1].split('\n## ')[0];
  assert.ok(sheetSection.includes('`' + S.SECRET_HEADER + '`'));
});

test('columnLetter', () => {
  assert.equal(S.columnLetter(1), 'A');
  assert.equal(S.columnLetter(22), 'V');
  assert.equal(S.columnLetter(26), 'Z');
  assert.equal(S.columnLetter(27), 'AA');
  assert.equal(S.columnLetter(52), 'AZ');
  assert.equal(S.columnLetter(703), 'AAA');
  assert.throws(() => S.columnLetter(0));
});

test('headerPositions trims names, skips blanks and keeps the first of a repeat', () => {
  assert.deepEqual(S.headerPositions([' ticket_id ', '', 'status', 'status']), { ticket_id: 1, status: 3 });
});
