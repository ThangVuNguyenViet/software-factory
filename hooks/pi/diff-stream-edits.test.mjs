// diff-stream-edits.ts on a stand-in for Pi: top-level and nested (codemode) edit/write calls each leave one exact patch.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const dir = mkdtempSync(join(tmpdir(), 'ds-ext-'))
const OUT = join(dir, 'out', 'edits.jsonl')
process.env.DIFF_STREAM_EDIT_LOG = OUT
const { default: install } = await import('./diff-stream-edits.ts')
const handlers = {}
install({ on: (name, fn) => (handlers[name] = fn) })
const ctx = { cwd: dir, sessionManager: { getSessionId: () => 'sess-1' } }
const lines = () => (existsSync(OUT) ? readFileSync(OUT, 'utf8').trim().split('\n').filter(Boolean).map((l) => JSON.parse(l)) : [])
function call(toolName, input, mutate, extra = {}) {
  const e = { toolName, toolCallId: extra.id ?? 'c' + Math.random(), input, ...extra }
  handlers.tool_call(e, ctx)
  mutate()
  handlers.tool_result({ ...e, isError: extra.isError ?? false }, ctx)
}

test('a top-level edit leaves its exact patch, with session and cwd', () => {
  const f = join(dir, 'a.ts')
  writeFileSync(f, 'one\ntwo\nthree\n')
  call('edit', { path: 'a.ts' }, () => writeFileSync(f, 'one\n2\nthree\n'))
  const [l] = lines()
  assert.equal(l.session, 'sess-1')
  assert.equal(l.cwd, dir)
  assert.equal(l.path, f)
  assert.ok(l.patch.includes('-two\n+2\n'), l.patch)
  assert.equal(l.parent, null)
})

test('an edit and a write made inside codemode (parentToolCallId set) leave their patches too', () => {
  const f = join(dir, 'b.ts')
  writeFileSync(f, 'let v = 1\n')
  call('edit', { path: f }, () => writeFileSync(f, 'let v = 2\n'), { id: 'p/1', parentToolCallId: 'p' })
  call('write', { path: join(dir, 'new.ts') }, () => writeFileSync(join(dir, 'new.ts'), 'x\n'), { id: 'p/2', parentToolCallId: 'p' })
  const [, e, w] = lines()
  assert.ok(e.patch.includes('-let v = 1\n+let v = 2'))
  assert.equal(e.parent, 'p')
  assert.ok(w.patch.startsWith('--- /dev/null\n+++ b/') && w.patch.includes('+x'))
})

test('failed, unchanged, secret and other-tool calls leave nothing', () => {
  const n = lines().length
  const f = join(dir, 'c.ts')
  writeFileSync(f, 'a\n')
  call('edit', { path: f }, () => writeFileSync(f, 'b\n'), { isError: true })
  call('edit', { path: f }, () => {})
  call('bash', { command: 'x' }, () => {})
  const env = join(dir, '.env')
  writeFileSync(env, 'A=1\n')
  call('edit', { path: env }, () => writeFileSync(env, 'A=2\n'))
  assert.equal(lines().length, n)
})
