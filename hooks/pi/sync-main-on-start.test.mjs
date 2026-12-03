// The sync-on-start extension: it registers one session_start handler and no tool, never throws, and returns at once (node type-strips the .ts).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

test('registers only a session_start handler and returns without waiting', async () => {
  process.env.SF_MIRROR = join(mkdtempSync(join(tmpdir(), 'sfm-')), 'no-such-mirror');
  const { default: extension } = await import('./sync-main-on-start.ts');
  const seen = [];
  const pi = { on: (name, fn) => seen.push([name, fn]), registerTool: () => assert.fail('registers no tool') };
  extension(pi);
  assert.deepEqual(seen.map(([name]) => name), ['session_start']);
  const began = Date.now();
  const notes = [];
  await seen[0][1]({ reason: 'startup' }, { hasUI: true, ui: { notify: (...a) => notes.push(a) } });
  assert.ok(Date.now() - began < 1000, 'the handler does not wait for the sync');
  await seen[0][1]({ reason: 'resume' }, { hasUI: true, ui: { notify: () => assert.fail('only a startup syncs') } });
});
