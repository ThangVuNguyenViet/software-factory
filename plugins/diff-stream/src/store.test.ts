import { test } from 'node:test'
import assert from 'node:assert/strict'
import type { Entry } from './lib.ts'
import { LIMITS, Stream, capPatch, changeKey } from './store.ts'

let n = 0
function entry(at: number, extra: Partial<Entry> = {}): Entry {
  const patch = `--- a/f.ts\n+++ b/f.ts\n@@ -1 +1 @@\n-a${n}\n+b${n}\n`
  return { id: `e${n++}`, at, agent: 'claude', source: 'hook', workspaceId: null, workspacePath: '/w', terminalId: null,
    file: 'f.ts', absFile: '/w/f.ts', kind: 'code', patch, added: 1, removed: 1, key: changeKey('/w/f.ts', patch), ...extra }
}

test('dedupe: the same change by hook and by session file is kept once', () => {
  const s = new Stream(() => 1_000_000)
  const hook = '--- a/f.ts\n+++ b/f.ts\n@@ -3,1 +3,1 @@\n-x\n+y\n'
  const session = '--- /w/f.ts\n+++ /w/f.ts\n@@ -2,3 +2,3 @@\n ctx\n-x\n+y\n ctx\n'
  assert.equal(changeKey('/w/f.ts', hook), changeKey('/w/f.ts', session))
  assert.equal(s.add(entry(999_000, { key: changeKey('/w/f.ts', hook) })), true)
  assert.equal(s.add(entry(999_500, { key: changeKey('/w/f.ts', session), source: 'pi-session' })), false)
  // after the window it counts again (the agent made the same edit twice)
  assert.equal(s.add(entry(999_500 + LIMITS.dedupeWindowMs + 1, { key: changeKey('/w/f.ts', hook) })), true)
  assert.equal(s.entries.length, 2)
})

test('retention: count, age and total size', () => {
  const now = 10 * 24 * 3600_000
  const s = new Stream(() => now)
  for (let i = 0; i < LIMITS.maxEntries + 50; i++) s.add(entry(now - 1000 + i))
  assert.equal(s.entries.length, LIMITS.maxEntries)
  assert.ok(s.entries[0].at > s.entries[1].at, 'newest first')
  s.load([[entry(now - LIMITS.maxAgeMs - 1), entry(now - 5)]])
  assert.equal(s.entries.length, 1)
  const big = 'x'.repeat(LIMITS.maxPatchChars)
  const t = new Stream(() => now)
  for (let i = 0; i < 200; i++) t.add(entry(now - 1000 + i, { patch: big }))
  const total = t.entries.reduce((a, e) => a + JSON.stringify(e).length, 0)
  assert.ok(total <= LIMITS.totalChars && t.entries.length < 200)
})

test('pages fit Orca storage values and reload without duplicates (worker restart)', () => {
  const now = 5_000_000
  const s = new Stream(() => now)
  for (let i = 0; i < 120; i++) s.add(entry(now - 10_000 + i, { patch: 'y'.repeat(9000) }))
  const pages = s.pages()
  assert.ok(pages.length > 1)
  for (const p of pages) assert.ok(JSON.stringify(p).length < 256 * 1024)
  const again = new Stream(() => now)
  again.load([...pages, pages[0]]) // a page written twice must not double entries
  assert.deepEqual(again.entries.map((e) => e.id), s.entries.map((e) => e.id))
})

test('large patches are cut to fit', () => {
  const long = Array.from({ length: 2000 }, (_, i) => `+line ${i}`).join('\n')
  const { patch, truncated } = capPatch(long)
  assert.equal(truncated, true)
  assert.ok(patch.split('\n').length <= LIMITS.maxPatchLines && patch.length <= LIMITS.maxPatchChars)
  assert.equal(capPatch('+a\n').truncated, false)
})
