import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { filterPrompt, parseBlock } from './reports.mjs';
import { ReportFilter } from './report-filter.mjs';
import { createAoRoleTools } from './role-tools.ts';

const OLD = '494080138f2356b02c1961aab6c2d402e63b1598';
const link = (id) => `[Kit PRs](ao://sessions/software-factory/${id})`;
// The shape AO's coordinator renders (backend/internal/service/report/coordinator.go Render).
const batch = (...entries) => `Reports since your previous turn:${entries.map(([state, id, note]) => `\n\n[${state}] ${link(id)}\n${note}`).join('')}`;
const NOTE = `Kit stack ready for the orchestrator to merge in order 81, 86. #81 head ${OLD}.`;

test('AO block parses into one entry per report', () => {
  const entries = parseBlock(batch(['checkpoint', 'sf-56', NOTE], ['done', 'sf-43', 'PR 102 merged.']));
  assert.deepEqual(entries.map((e) => [e.state, e.session, e.body.join('\n')]), [['checkpoint', 'sf-56', NOTE], ['done', 'sf-43', 'PR 102 merged.']]);
});

test('the same report (session, head and text) twice in one batch is shown once, counted', () => {
  const seen = new Set();
  const { text } = filterPrompt(batch(['checkpoint', 'sf-56', NOTE], ['checkpoint', 'sf-56', NOTE]), { seen });
  assert.equal(text.split(NOTE).length - 1, 1);
  assert.match(text, /\(repeated 2 times\)/u);
});

test('a report shown in an earlier turn is not shown again; a new report from the same session is', () => {
  const seen = new Set();
  filterPrompt(batch(['checkpoint', 'sf-56', NOTE]), { seen });
  const again = filterPrompt(batch(['checkpoint', 'sf-56', NOTE], ['done', 'sf-56', 'All four merged.']), { seen }).text;
  assert.equal(again.includes(NOTE), false);
  assert.match(again, /shown before; not repeated/u);
  assert.match(again, /All four merged\./u);
});

test('the same text sent by ao send after it was reported is shown once', () => {
  const seen = new Set();
  filterPrompt('[from sf-57] #105 is merged.', { seen });
  assert.match(filterPrompt('[from sf-57] #105 is merged.', { seen }).text, /shown before; not repeated/u);
  assert.equal(filterPrompt('[from sf-58] #105 is merged.', { seen }).text, '[from sf-58] #105 is merged.');
});

test('the filter remembers shown reports across a restart, in its file', () => {
  const dir = mkdtempSync(join(tmpdir(), 'reports-'));
  new ReportFilter({ sessionId: 'sf-5', dir }).filter(batch(['checkpoint', 'sf-56', NOTE]));
  assert.match(new ReportFilter({ sessionId: 'sf-5', dir }).filter(batch(['checkpoint', 'sf-56', NOTE])), /shown before/u);
});

test('the orchestrator extension runs every prompt through the filter; a worker is untouched', async () => {
  const saved = { id: process.env.AO_SESSION_ID, dir: process.env.SHIP_LEDGER_DIR };
  process.env.SHIP_LEDGER_DIR = mkdtempSync(join(tmpdir(), 'reports-ext-'));
  try {
    for (const kind of ['orchestrator', 'worker']) {
      process.env.AO_SESSION_ID = `sf-${kind}`;
      const handlers = {};
      const api = {
        on: (name, handler) => { (handlers[name] ??= []).push(handler); },
        exec: async () => ({ code: 0, stdout: JSON.stringify({ session: { kind } }) }),
        getActiveTools: () => [], getAllTools: () => [{ name: 'codemode' }], setActiveTools: () => {},
      };
      createAoRoleTools(() => {})(api);
      await handlers.session_start[0]({}, { ui: { notify: () => {} } });
      // Pi chains input transforms: each hook gets the text the one before it returned (the digest runs after the filter).
      const input = (text) => {
        let out;
        for (const h of handlers.input) {
          const result = h({ text: out?.text ?? text });
          if (result) out = result;
        }
        return out;
      };
      const first = input(batch(['checkpoint', 'sf-56', NOTE]));
      const second = input(batch(['checkpoint', 'sf-56', NOTE]));
      if (kind === 'orchestrator') {
        assert.doesNotMatch(first?.text ?? '', /shown before/u);
        assert.match(second.text, /shown before/u);
      } else {
        assert.equal(first, undefined);
        assert.equal(second, undefined);
      }
    }
  } finally {
    if (saved.id === undefined) delete process.env.AO_SESSION_ID; else process.env.AO_SESSION_ID = saved.id;
    if (saved.dir === undefined) delete process.env.SHIP_LEDGER_DIR; else process.env.SHIP_LEDGER_DIR = saved.dir;
  }
});
