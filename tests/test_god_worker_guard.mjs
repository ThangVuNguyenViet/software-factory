// sf#998 (owner, 10 Dec 2026: "Yes, lift the guard for workers"): Pi loads GOD's front desk for any session whose cwd is GOD's home,
// so a worker started there was refused builds, tests, file writes and lookups. The installed extension is driven the way Pi
// drives it: a worker (first message is Orca's dispatch preamble) gets every tool and no limit; GOD's own chat keeps its guard.
import test from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const REPO = new URL('..', import.meta.url).pathname
process.env.GOD_NO_WATCH = '1'
const PREAMBLE = `You are working inside Orca, a multi-agent IDE. You are a dispatched worker.
Your task ID is: task_77a7758cb54d

=== TASK ===
Run the targeted tests and merge PR #30.`
const ALL = ['read', 'bash', 'edit', 'write', 'grep', 'find', 'ls', 'wiki', 'start_work']

let home, n = 0
test.before(() => {
  home = mkdtempSync(join(tmpdir(), 'god-'))
  const done = spawnSync('python3', [join(REPO, 'libexec/god-install'), '--dest', home], { encoding: 'utf8' })
  assert.equal(done.status, 0, done.stderr + done.stdout)
  process.env.DISPATCH_STATE = home
})

async function session(first) {
  const mod = await import(pathToFileURL(join(home, '.pi/extensions/god-router.ts')).href + `?w=${n++}`)
  const pi = { handlers: {}, active: null }
  pi.registerTool = () => {}
  pi.on = (ev, fn) => { (pi.handlers[ev] ??= []).push(fn) }
  pi.setActiveTools = (names) => { pi.active = names }
  pi.getAllTools = () => ALL.map((name) => ({ name }))
  pi.exec = async () => ({ code: 0, stdout: '', stderr: '' })
  await mod.default(pi)
  const fire = async (ev, e) => { let r; for (const fn of pi.handlers[ev] ?? []) r = (await fn(e, {})) ?? r; return r }
  await fire('session_start', {})
  const routed = await fire('input', { text: first, source: 'rpc' })
  await fire('before_agent_start', {})
  const call = async (toolName, input) => {
    const ev = { toolName, input }
    return { blocked: (await fire('tool_call', ev))?.block === true, input: ev.input }
  }
  return { pi, routed, call, fire }
}

test('a worker in GOD home can build, test, write and look as long as it needs', async () => {
  const { pi, routed, call, fire } = await session(PREAMBLE)
  assert.deepEqual(routed, { action: 'continue' })
  for (const t of ['edit', 'write', 'grep']) assert.ok(pi.active.includes(t), `${t} active for a worker`)
  for (const t of ['wiki', 'start_work']) assert.ok(!pi.active.includes(t), `GOD's front-desk tool ${t} is not a worker's`)
  for (let i = 0; i < 20; i++) assert.equal((await call('read', { path: 'x' })).blocked, false)
  for (const command of ['pnpm exec vitest run', 'python3 -m pytest', 'git commit -m x', 'gh pr merge 30 --merge', 'sed -i s/a/b/ f'])
    assert.equal((await call('bash', { command })).blocked, false, command)
  assert.equal((await call('write', { path: 'f', content: 'x' })).blocked, false)
  assert.equal((await call('read', { path: 'big' })).input.limit, undefined, 'no 200-line cut for a worker')
  const long = { content: [{ type: 'text', text: 'x'.repeat(9000) }] }
  assert.equal(await fire('tool_result', long), undefined, 'no 6000-character cut for a worker')
})

test("GOD's own chat keeps its guard, its pinned tools and its cuts", async () => {
  const { pi, call, fire } = await session('Owner: what is open on recsys?')
  assert.deepEqual(pi.active, ['read', 'bash', 'wiki', 'start_work'])
  assert.equal((await call('bash', { command: 'pnpm exec vitest run' })).blocked, true)
  assert.equal((await call('write', { path: 'f', content: 'x' })).blocked, true)
  assert.equal((await call('bash', { command: 'gh pr merge 30 --merge' })).blocked, true)
  assert.equal((await call('read', { path: 'big' })).input.limit, 200)
  for (let i = 0; i < 12; i++) await call('read', { path: 'x', limit: 10 })
  assert.equal((await call('read', { path: 'x', limit: 10 })).blocked, true, 'a lot of looking for one message')
  const long = { content: [{ type: 'text', text: 'x'.repeat(9000) }] }
  assert.ok((await fire('tool_result', long)).content[0].text.length < 6200)
})

test('a later mail quoting a preamble does not lift the guard in GOD\'s chat', async () => {
  const { pi, call, fire } = await session('Owner: merge recsys PR #30')
  await fire('input', { text: PREAMBLE, source: 'rpc' })
  await fire('before_agent_start', {})
  assert.deepEqual(pi.active, ['read', 'bash', 'wiki', 'start_work'])
  assert.equal((await call('bash', { command: 'pnpm test' })).blocked, true)
})
