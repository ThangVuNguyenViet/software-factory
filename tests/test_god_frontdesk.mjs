// #594: the front desk as GOD's Pi loads it. libexec/god-install puts it into a temp bot home; the installed extension is then
// imported from <home>/.pi/extensions the way Pi does (a .ts file run with type stripping, a default export given the pi API)
// and driven through a fake pi object that records registerTool, on and setActiveTools.
import test from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const REPO = new URL('..', import.meta.url).pathname
process.env.GOD_NO_WATCH = '1'      // the Needs-you watch is tested in test_god_watch.mjs; here it would sync a temp home
const OLD_TOOLS = ['spawn_worker', 'list_warm_workers', 'send_to_worker', 'god_bin']

// A fake software-factory whose bin/dispatch records its argv and stdin and answers like the real one.
function fakeFactory(answer = '{"action":"worker-done","handled":true}') {
  const sf = mkdtempSync(join(tmpdir(), 'sf-'))
  mkdirSync(join(sf, 'bin'))
  const calls = join(sf, 'calls.jsonl')
  writeFileSync(join(sf, 'bin', 'dispatch'), `import json, sys
open(${JSON.stringify(calls)}, 'a').write(json.dumps({'argv': sys.argv[1:], 'stdin': '' if sys.stdin.isatty() else sys.stdin.read()}) + '\\n')
print(${JSON.stringify(answer)})
`)
  chmodSync(join(sf, 'bin', 'dispatch'), 0o755)
  const read = () => (existsSync(calls) ? readFileSync(calls, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)) : [])
  return { sf, read }
}

function install() {
  const home = mkdtempSync(join(tmpdir(), 'god-'))
  const done = spawnSync('python3', [join(REPO, 'libexec/god-install'), '--dest', home], { encoding: 'utf8' })
  assert.equal(done.status, 0, done.stderr + done.stdout)
  return home
}

function fakePi() {
  const pi = { tools: new Map(), handlers: {}, active: null, execs: [] }
  pi.registerTool = (t) => { assert.ok(!pi.tools.has(t.name), `${t.name} registered twice`); pi.tools.set(t.name, t) }
  pi.on = (ev, fn) => { (pi.handlers[ev] ??= []).push(fn) }
  pi.setActiveTools = (names) => { pi.active = names }
  pi.exec = async (cmd, args, opts) => {
    pi.execs.push({ cmd, args, opts })
    const r = spawnSync(cmd, args, { encoding: 'utf8', cwd: opts?.cwd })
    return { code: r.status ?? 1, stdout: r.stdout ?? '', stderr: r.stderr ?? '' }
  }
  return pi
}

fakeOrca({})      // no test talks to this machine's real Orca
let n = 0
async function load(home, env = {}) {
  Object.assign(process.env, env)
  // a fresh module instance per test: the extension reads its environment when it loads
  const mod = await import(pathToFileURL(join(home, '.pi/extensions/god-router.ts')).href + `?t=${n++}`)
  const pi = fakePi()
  await mod.default(pi)
  return pi
}

async function input(pi, text) {
  for (const fn of pi.handlers.input ?? []) {
    const r = await fn({ text, source: 'rpc' }, {})
    if (r?.action === 'handled') return 'handled'
  }
  return 'continue'
}

// What Pi is given (ADR 0046): its own read and bash, GOD's wiki and start_work. The old front-desk tools (orca, gh, dispatch, shell, relay_report,
// router_log) stay in tools.mjs, tested in test_god_tools.mjs, but are not registered.
const ACTIVE = ['read', 'bash', 'wiki', 'start_work']

test('the front desk registers wiki and start_work, pins the active tools, and no old router tool is back', async () => {
  const home = install()
  const settings = JSON.parse(readFileSync(join(home, '.pi/settings.json'), 'utf8'))
  const pi = await load(home, { DISPATCH_STATE: home })
  assert.deepEqual([...pi.tools.keys()].sort(), ['start_work', 'wiki'])
  for (const t of pi.tools.values()) {
    assert.equal(t.parameters.type, 'object', `${t.name} parameters are a JSON Schema object`)
    assert.ok(t.description.length > 20)
    assert.equal(typeof t.execute, 'function')
  }
  assert.deepEqual(pi.tools.get('start_work').parameters.required, ['words'])
  for (const old of OLD_TOOLS) assert.ok(!pi.tools.has(old), `${old} must be gone`)
  assert.equal(settings.defaultModel, 'claude-haiku-5-5')
  assert.equal(settings.defaultThinkingLevel, 'medium')   // owner, 7 Dec 2026: Haiku at medium
  for (const fn of pi.handlers.session_start ?? []) await fn({}, {})
  assert.deepEqual(pi.active, ACTIVE)
})

test('a worker_done mail is handled by bin/dispatch event with no model turn', async () => {
  const home = install()
  const f = fakeFactory()
  const pi = await load(home, { SOFTWARE_FACTORY: f.sf, DISPATCH_STATE: home, DISPATCH_PYTHON: 'python3' })
  const mail = '──── From: w (worker_done) ────\nctx_abcdef123456\nDone'
  assert.equal(await input(pi, mail), 'handled')
  const calls = f.read()
  assert.equal(calls.length, 1)
  assert.deepEqual(calls[0].argv, ['--state', home, 'event'])
  assert.equal(calls[0].stdin, mail)
  assert.match(readFileSync(join(home, 'router.log'), 'utf8'), /worker-done/)
})

test('a delivery with one question hands the model only that question (sf#655)', async () => {
  const home = install()
  const rest = '──── From: b (ask) ────\nWhich port?\n'
  const f = fakeFactory(JSON.stringify({ action: 'event-block', mails: 2, handled: 1, rest }))
  const pi = await load(home, { SOFTWARE_FACTORY: f.sf, DISPATCH_STATE: home, DISPATCH_PYTHON: 'python3' })
  const mail = '──── From: a (worker_done) ────\nctx_aaa\nDone\n' + rest
  const got = await pi.handlers.input[0]({ text: mail, source: 'rpc' }, {})
  assert.deepEqual(got, { action: 'transform', text: rest })
  assert.equal(f.read()[0].stdin, mail)
})

test("the owner's own words reach the model and run nothing", async () => {
  const home = install()
  const f = fakeFactory()
  const pi = await load(home, { SOFTWARE_FACTORY: f.sf, DISPATCH_STATE: home, DISPATCH_PYTHON: 'python3' })
  assert.equal(await input(pi, 'file a ticket for the export button'), 'continue')
  assert.equal(f.read().length, 0)
})

test('the wiki tool reads index.md and pages inside the wiki only', async () => {
  const home = install()
  mkdirSync(join(home, 'wiki'))
  writeFileSync(join(home, 'wiki/index.md'), '# Index\n- [deploys](deploys.md)\n')
  writeFileSync(join(home, 'wiki/deploys.md'), '# Deploys\n- [e001] 2026-12-04: ship merge\n')
  const pi = await load(home, { DISPATCH_STATE: home })
  const call = (p) => pi.tools.get('wiki').execute('id', p).then((r) => JSON.parse(r.content[0].text))
  assert.match((await call({ action: 'read' })).text, /# Index/)
  assert.match((await call({ action: 'read', page: 'deploys' })).text, /ship merge/)
  assert.equal((await call({ action: 'read', page: '../MEMORY' })).status, 'denied')
})

// ADR 0046 group 1, through the installed extension: a fake `orca` on PATH answers like Orca and logs its argv; the real code runs the rest.
function fakeOrca(items = {}) {
  const bin = mkdtempSync(join(tmpdir(), 'bin-'))
  const log = join(bin, 'orca.log')
  writeFileSync(join(bin, 'orca'), `#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
open(${JSON.stringify(log)}, 'a').write(json.dumps(a) + '\\n')
items = ${JSON.stringify(items)}
if a[:3] == ['bot', 'item', 'list']:
    print(json.dumps({'result': {'items': items.get(a[a.index('--link') + 1], [])}}))
else:
    print('{}')
`)
  chmodSync(join(bin, 'orca'), 0o755)
  Object.assign(process.env, { PATH: `${bin}:${process.env.PATH}` })
  return { calls: () => (existsSync(log) ? readFileSync(log, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)) : []) }
}
const RULE = '─'.repeat(60)
const NOTICE = "[Orca: Item 498 is In progress but nothing is running for it: start the work, set Waiting with what wakes you, or set Needs you. If an agent already running in a terminal is doing it, hand it over with `worker-start --terminal <handle> --item 498 --spec '...'` so it counts.]"
const DONE = `──── From: STRUCTWORKER_C825 (structworker_c825) (worker_done) ────\nSubject: probe done\nRan it.\n[Payload: {"taskId":"task_1","dispatchId":"ctx_c9","outcome":"succeeded"}]\n${RULE}\n\n[Agent mail. Status never wakes: x]`

async function run(pi, text) {
  for (const fn of pi.handlers.input ?? []) {
    const r = await fn({ text, source: 'rpc' }, {})
    if (r) return r
  }
  return { action: 'continue' }
}

test('an input of Orca notices only is handled: no dispatcher call, no model turn', async () => {
  const home = install()
  const f = fakeFactory()
  const pi = await load(home, { SOFTWARE_FACTORY: f.sf, DISPATCH_STATE: home, DISPATCH_PYTHON: 'python3' })
  assert.deepEqual(await run(pi, NOTICE), { action: 'handled' })
  assert.equal(f.read().length, 0)
  assert.match(readFileSync(join(home, 'router.log'), 'utf8'), /notices-stripped.*in-progress-nothing-running/)
})

test("the owner's words reach the model without the notice in front of them", async () => {
  const home = install()
  const pi = await load(home, { DISPATCH_STATE: home })
  assert.deepEqual(await run(pi, `${NOTICE}\n\nmerge #12`), { action: 'transform', text: 'merge #12' })
  assert.deepEqual(await run(pi, 'merge #12'), { action: 'continue' })
})

test('a successful worker_done of a worker linked to an In-progress item closes the item and never reaches the dispatcher or the model', async () => {
  const home = install()
  const o = fakeOrca({ 'dispatch:ctx_c9': [{ number: 493, status: 'in_progress' }] })
  const f = fakeFactory()
  const pi = await load(home, { SOFTWARE_FACTORY: f.sf, DISPATCH_STATE: home, DISPATCH_PYTHON: 'python3' })
  assert.deepEqual(await run(pi, DONE), { action: 'handled' })
  assert.deepEqual(o.calls().map((c) => c.slice(0, 3).join(' ')).slice(0, 2), ['bot item list', 'bot item done'])
  assert.deepEqual(o.calls()[1].slice(0, 4), ['bot', 'item', 'done', '493'])
  assert.equal(f.read().length, 0, 'bin/dispatch event was not run')
  assert.match(readFileSync(join(home, 'router.log'), 'utf8'), /item-done-on-worker-done.*493.*"ok":true/)
})

test('a worker_done that is not linked to an item of GOD\'s still goes the old way, to bin/dispatch event', async () => {
  const home = install()
  fakeOrca({})
  const f = fakeFactory()
  const pi = await load(home, { SOFTWARE_FACTORY: f.sf, DISPATCH_STATE: home, DISPATCH_PYTHON: 'python3' })
  assert.deepEqual(await run(pi, DONE), { action: 'handled' })     // handled by the dispatcher's event, as before
  assert.deepEqual(f.read().map((c) => c.argv.at(-1)), ['event'])
})

test('a worker started by the dispatcher is not taken over: its worker_done reaches the dispatcher even with an item linked', async () => {
  const home = install()
  writeFileSync(join(home, 'task-links.json'), JSON.stringify({ 'o/r#1': ['dispatch:ctx_c9'] }))
  const o = fakeOrca({ 'dispatch:ctx_c9': [{ number: 493, status: 'in_progress' }] })
  const f = fakeFactory()
  const pi = await load(home, { SOFTWARE_FACTORY: f.sf, DISPATCH_STATE: home, DISPATCH_PYTHON: 'python3' })
  await run(pi, DONE)
  assert.equal(o.calls().filter((c) => c[2] === 'done').length, 0)
  assert.deepEqual(f.read().map((c) => c.argv.at(-1)), ['event'])
})

test('the work guard refuses god work and god sweep and points at start_work, and still allows god idea and status', async () => {
  const home = install()
  const pi = await load(home, { DISPATCH_STATE: home })
  await run(pi, 'hello')
  const call = async (command) => { for (const fn of pi.handlers.tool_call ?? []) { const r = await fn({ toolName: 'bash', input: { command } }, {}); if (r?.block) return r } return null }
  for (const c of ['~/.orca/bots/god/bin/god work "fix it"', 'god sweep "all"']) assert.match((await call(c)).reason, /start_work/)
  for (const c of ['~/.orca/bots/god/bin/god idea "x" --repo a/b', 'god status']) assert.equal(await call(c), null)
})

// The same check through Pi itself, when its SDK is installed (the Mac): Pi reads <home>/.pi/settings.json and loads
// <home>/.pi/extensions; the active tools are the front desk's, and a worker_done mail ends with no message in the session.
function piSdk() {
  if (process.env.PI_SDK) return process.env.PI_SDK
  const root = spawnSync('npm', ['root', '-g'], { encoding: 'utf8' }).stdout?.trim()
  const f = root && join(root, '@earendil-works/pi-coding-agent/dist/index.js')
  return f && existsSync(f) ? f : null
}
test('real Pi loads the installed front desk and handles worker_done with no model turn', { skip: !piSdk() && 'Pi SDK not installed' }, async () => {
  const home = install()
  const f = fakeFactory()
  // an empty agent dir: no global extensions, settings or auth from this machine's Pi
  Object.assign(process.env, { SOFTWARE_FACTORY: f.sf, DISPATCH_STATE: home, DISPATCH_PYTHON: 'python3', PI_CODING_AGENT_DIR: mkdtempSync(join(tmpdir(), 'pi-agent-')) })
  const { createAgentSession, SessionManager } = await import(pathToFileURL(piSdk()).href)
  const { session } = await createAgentSession({ cwd: home, sessionManager: SessionManager.inMemory() })
  try {
    await session.bindExtensions({})   // session_start, as the CLI fires it
    const settings = JSON.parse(readFileSync(join(home, '.pi/settings.json'), 'utf8'))
    assert.deepEqual(session.getActiveToolNames(), ACTIVE)
    await session.prompt('──── From: w (worker_done) ────\nctx_abcdef123456\nDone')
    assert.equal(session.messages.length, 0, 'no user message and no model turn')
    assert.deepEqual(f.read().map((c) => c.argv.at(-1)), ['event'])
  } finally {
    session.dispose()
  }
})
