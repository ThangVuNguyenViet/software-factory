// ADR 0046 group 1: GOD's start_work tool (god/router/start-work.mjs) replaces `god work`. orca and ssh are faked; every call is recorded.
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileStore } from '../god/router/code-first.mjs'
import { createStartWork } from '../god/router/start-work.mjs'
import { createTools } from '../god/router/tools.mjs'

const SETUPS = {
  'brother-vm': 'ff34af86-05cf-41f7-b40d-4faeb68db147  project:github:thangvunguyenviet/sf-matt-smoke  host:local  ready  /home/azuraith/Workspace/sf-matt-smoke\n857b3989  project:github:thangvunguyenviet/software-factory  host:local  ready  /home/azuraith/Workspace/software-factory\n',
  'my-pc': 'cac6138a-5326-42b5-9435-9f32695bc464  project:github:thangvunguyenviet/software-factory  host:local  ready  \\\\wsl.localhost\\Ubuntu-24.04\\home\\thang\\Workspace\\software-factory\n',
}

function world({ loads = { 'brother-vm': '0.40\n8', 'my-pc': '1.00\n4' }, notInstalled = 0, failStart = false } = {}) {
  const calls = []
  let pcRefusals = notInstalled
  const exec = async (cmd, argv, o = {}) => {
    calls.push({ cmd, argv, stdin: o.stdin })
    const a = argv.join(' ')
    if (cmd === 'ssh') return loads[argv[4]] ? { code: 0, stdout: loads[argv[4]], stderr: '' } : { code: 255, stdout: '', stderr: 'no route' }
    if (a.startsWith('bot item add')) return { code: 0, stdout: JSON.stringify({ result: { item: { uid: 'u', number: 501 } } }), stderr: '' }
    if (a.startsWith('project setups')) return { code: 0, stdout: SETUPS[argv[3]] ?? '', stderr: '' }
    if (a.startsWith('orchestration worker-start')) {
      const on = argv.includes('--on') ? argv[argv.indexOf('--on') + 1] : null
      if (failStart) return { code: 1, stdout: JSON.stringify({ ok: false, error: { code: 'runtime_error', message: 'Claude isn\'t here' } }), stderr: '' }
      if (on === 'my-pc' && pcRefusals-- > 0) return { code: 1, stdout: JSON.stringify({ ok: false, error: { code: 'runtime_error', message: "Pi isn't installed on this computer, so no worker was started there." } }), stderr: '' }
      return { code: 0, stdout: JSON.stringify({ ok: true, result: { dispatchId: 'ctx_w1', taskId: 'task_w1', agent: 'pi', model: 'anthropic/claude-sonnet-5-5', effort: 'high', workspace: `rid::/ws/${on ?? 'mac'}` } }), stderr: '' }
    }
    return { code: 0, stdout: '{}', stderr: '' }
  }
  return { calls, exec, orca: (prefix) => calls.filter((c) => c.cmd === 'orca' && c.argv.join(' ').startsWith(prefix)) }
}

function tool(opts = {}, extra = {}) {
  const w = world(opts)
  const dir = mkdtempSync(join(tmpdir(), 'sw-'))
  const store = fileStore(join(dir, 'code-state.json'))
  const specs = []
  const sleeps = []
  const { start_work } = createStartWork({
    exec: (cmd, argv, o) => w.exec(cmd === 'orca' ? 'orca' : cmd, argv, o), store, writeSpec: (t) => { specs.push(t); return `/tmp/spec-${specs.length}.md` },
    workerRules: 'WORKER RULES', config: async () => ({ agent: 'pi', model: 'anthropic/claude-sonnet-5-5', effort: 'high' }),
    localLoad: () => 3.0, sleep: async (ms) => { sleeps.push(ms) }, now: () => 1000, ...extra,
  })
  return { ...w, store, specs, sleeps, start_work }
}
// ssh argv here is ['-o','BatchMode=yes','-o','ConnectTimeout=5', machine, script]
const idx = (m) => m

test('a request starts one worker on the least-loaded machine with its own item, on a remote machine through --on and a link', async () => {
  const t = tool()
  const r = await t.start_work({ words: 'merge the stale PRs of carehub and paino', repo: 'ThangVuNguyenViet/software-factory' })
  assert.equal(r.status, 'started')
  assert.equal(r.machine, 'brother-vm')       // 0.40/8 = 0.05 per core; the Mac is 3.0/cores + 0.5; my-pc 0.25
  assert.equal(r.item, 501)
  const add = t.orca('bot item add')[0]
  assert.equal(add.stdin, 'merge the stale PRs of carehub and paino')
  assert.ok(add.argv.includes('--done-means'))
  const start = t.orca('orchestration worker-start')[0].argv
  assert.deepEqual(start.slice(0, 3), ['orchestration', 'worker-start', '--on'])
  assert.equal(start[3], 'brother-vm')
  assert.ok(!start.includes('--item'), 'Orca refuses --item with --on')
  for (const [flag, value] of [['--agent', 'pi'], ['--model', 'anthropic/claude-sonnet-5-5'], ['--effort', 'high'], ['--worktree', 'new-top-level'], ['--repo', 'id:857b3989']]) assert.equal(start[start.indexOf(flag) + 1], value, flag)
  assert.deepEqual(t.orca('bot item link')[0].argv, ['bot', 'item', 'link', '501', 'dispatch:ctx_w1'])
  assert.deepEqual(t.store.get().workers.ctx_w1, {
    task: 'task_w1', title: 'merge the stale PRs of carehub and paino', items: [501], agent: 'pi', model: 'anthropic/claude-sonnet-5-5', effort: 'high',
    on: 'brother-vm', mode: 'new-top-level', repo: 'ThangVuNguyenViet/software-factory', workspace: 'rid::/ws/brother-vm', startedAt: 1000,
  })
  assert.match(t.specs[0], /^The owner asked, in his words: "merge the stale PRs of carehub and paino"/)
  assert.match(t.specs[0], /do every one of them/)
  assert.ok(t.specs[0].endsWith('WORKER RULES'))
})

test('on this Mac the worker starts with --item and a child workspace, with no link call', async () => {
  const t = tool()
  const r = await t.start_work({ words: 'show me my page', repo: 'Braise-Lab/carehub', machine: 'local' })
  assert.equal(r.machine, 'local')
  const start = t.orca('orchestration worker-start')[0].argv
  assert.ok(!start.includes('--on'))
  assert.equal(start[start.indexOf('--item') + 1], '501')
  assert.equal(start[start.indexOf('--worktree') + 1], 'new-child')
  assert.equal(start[start.indexOf('--repo') + 1], 'name:carehub')
  assert.equal(t.orca('bot item link').length, 0)
  assert.equal(t.orca('project setups').length, 0)
  assert.equal(t.ssh?.length ?? 0, 0)
  assert.equal(t.store.get().workers.ctx_w1.mode, 'new-child')
  assert.equal(t.store.get().workers.ctx_w1.on, undefined)
})

test('placement: the Mac counts +0.5, so it is picked only when the other machines are busier or down', async () => {
  const idle = tool({ loads: { 'brother-vm': '7.0\n8', 'my-pc': '3.9\n4' } }, { localLoad: () => 0.2 })
  assert.equal((await idle.start_work({ words: 'x' })).machine, 'local')
  const down = tool({ loads: {} }, { localLoad: () => 9 })
  assert.equal((await down.start_work({ words: 'x' })).machine, 'local')
  const pc = tool({ loads: { 'brother-vm': '6\n4', 'my-pc': '0.1\n4' } })
  assert.equal((await pc.start_work({ words: 'x' })).machine, 'my-pc')
  assert.equal(pc.orca('project setups')[0].argv.at(-1), 'my-pc')
})

test('a machine the repo is not set up on: the Mac when none was named, an error when one was', async () => {
  const none = tool()
  const r = await none.start_work({ words: 'x', repo: 'Braise-Lab/paino' })     // brother-vm is least loaded but has no paino setup
  assert.equal(r.machine, 'local')
  assert.equal(none.orca('orchestration worker-start')[0].argv.includes('--on'), false)
  const named = tool()
  const e = await named.start_work({ words: 'x', repo: 'Braise-Lab/paino', machine: 'brother-vm' })
  assert.equal(e.status, 'error')
  assert.match(e.error, /not set up on brother-vm/)
  assert.equal(named.orca('orchestration worker-start').length, 0)
  assert.equal(named.orca('bot item add').length, 0)
})

test('my-pc answering "Pi isn\'t installed" gets one retry', async () => {
  const once = tool({ loads: { 'my-pc': '0.1\n4' }, notInstalled: 1 })
  const r = await once.start_work({ words: 'x' })
  assert.equal(r.status, 'started')
  assert.equal(r.machine, 'my-pc')
  assert.equal(once.orca('orchestration worker-start').length, 2)
  assert.equal(once.sleeps.length, 1)
  const twice = tool({ loads: { 'my-pc': '0.1\n4' }, notInstalled: 2 })
  const e = await twice.start_work({ words: 'x' })
  assert.equal(e.status, 'error')
  assert.match(e.error, /isn't installed/)
  assert.equal(twice.orca('orchestration worker-start').length, 2, 'one retry, not more')
  assert.match(twice.orca('bot item cancel')[0].argv.at(-1), /did not start/, 'the item of a worker that never started is closed')
})

test('another start error is not retried', async () => {
  const t = tool({ failStart: true }, { localLoad: () => 0 })
  const e = await t.start_work({ words: 'x', machine: 'local' })
  assert.equal(e.status, 'error')
  assert.equal(t.orca('orchestration worker-start').length, 1)
})

test('bad input is refused before anything runs', async () => {
  const t = tool()
  for (const bad of [{ words: '  ' }, { words: 'x', repo: 'not a repo' }, { words: 'x', machine: 'mac-mini' }]) {
    assert.equal((await t.start_work(bad)).status, 'error')
  }
  assert.equal(t.calls.length, 0)
})

test('createTools carries start_work, built on the dispatcher config, and writes the brief with the Waiting rule', async () => {
  const home = mkdtempSync(join(tmpdir(), 'gh-'))
  const calls = []
  const run = async (cmd, argv, o = {}) => {
    calls.push({ cmd, argv, o })
    const a = argv.join(' ')
    if (cmd === 'python3') return { code: 0, stdout: '{"agent": "pi", "model": "anthropic/claude-sonnet-5-5", "effort": "high"}', stderr: '' }
    if (a.startsWith('bot item add')) return { code: 0, stdout: '{"result":{"item":{"number":7}}}', stderr: '' }
    if (a.startsWith('orchestration worker-start')) return { code: 0, stdout: '{"result":{"dispatchId":"ctx_a","taskId":"task_a","workspace":"r::/w"}}', stderr: '' }
    return { code: 0, stdout: '', stderr: '' }
  }
  const tools = createTools({ home, sf: '/sf', python: 'python3', run, env: { ORCA_CLI_COMMAND: 'orca' } })
  const r = await tools.start_work({ words: 'check the disk', machine: 'local' })
  assert.equal(r.status, 'started')
  const start = calls.find((c) => c.argv.includes('worker-start')).argv
  const spec = readFileSync(start[start.indexOf('--spec-file') + 1], 'utf8')
  assert.match(spec, /check the disk/)
  assert.match(spec, /send worker_done once/)
  assert.match(spec, /Before you end a turn to wait/)
  assert.deepEqual(JSON.parse(readFileSync(join(home, 'code-state.json'), 'utf8')).workers.ctx_a.items, [7])
})

test('an owner request that starts with dashes never becomes a flag-looking title', async () => {
  const t = tool()
  await t.start_work({ words: '--force merge #12', repo: 'ThangVuNguyenViet/software-factory' })
  const title = t.orca('bot item add')[0].argv
  assert.ok(!title[title.indexOf('--title') + 1].startsWith('-'))
  const start = t.orca('orchestration worker-start')[0].argv
  assert.ok(!start[start.indexOf('--task-title') + 1].startsWith('-'))
})
