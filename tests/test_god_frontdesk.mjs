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

test('every tool named in the installed settings.json is registered, and no old router tool is', async () => {
  const home = install()
  const settings = JSON.parse(readFileSync(join(home, '.pi/settings.json'), 'utf8'))
  const pi = await load(home, { DISPATCH_STATE: home })
  for (const name of settings.defaultTools) {
    const t = pi.tools.get(name)
    assert.ok(t, `${name} is in defaultTools but not registered`)
    assert.equal(t.parameters.type, 'object', `${name} parameters are a JSON Schema object`)
    assert.ok(t.description.length > 20)
    assert.equal(typeof t.execute, 'function')
  }
  assert.deepEqual([...pi.tools.keys()].sort(), [...settings.defaultTools].sort())
  for (const old of OLD_TOOLS) {
    assert.ok(!pi.tools.has(old), `${old} must be gone`)
    assert.ok(!settings.defaultTools.includes(old))
  }
  assert.equal(settings.defaultModel, 'claude-haiku-5-5')
  assert.equal(settings.defaultThinkingLevel, 'medium')   // owner, 7 Dec 2026: Haiku at medium
  for (const fn of pi.handlers.session_start ?? []) await fn({}, {})
  assert.deepEqual(pi.active, settings.defaultTools)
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

test('the dispatch tool runs only the front-desk verbs, with the bot home as state', async () => {
  const home = install()
  const f = fakeFactory('{"tasks": []}')
  const pi = await load(home, { SOFTWARE_FACTORY: f.sf, DISPATCH_STATE: home, DISPATCH_PYTHON: 'python3' })
  const run = (params) => pi.tools.get('dispatch').execute('id', params).then((r) => JSON.parse(r.content[0].text))
  const ok = await run({ args: ['status'] })
  assert.equal(ok.code, 0)
  assert.match(ok.stdout, /tasks/)
  assert.deepEqual(f.read()[0].argv, ['--state', home, 'status'])
  for (const bad of [['tick'], ['approve', 'o/r#1', 'merge', '--answer', 'x'], ['review-answer', 'o/r#1'], ['status', '--state', '/tmp'], ['--config', 'x', 'status'], []]) {
    const r = await run({ args: bad })
    assert.equal(r.status, 'denied', `${bad.join(' ')} must be denied`)
  }
  assert.equal(f.read().length, 1)
  const ev = await run({ args: ['event'], stdin: 'From: w (worker_done)' })
  assert.equal(ev.code, 0)
  assert.equal(f.read()[1].stdin, 'From: w (worker_done)')
})

test('the orca and gh tools keep their deny-lists: GUI control, bare worktrees and gh api', async () => {
  const home = install()
  const pi = await load(home, { DISPATCH_STATE: home })
  const call = (name, args) => pi.tools.get(name).execute('id', { args }).then((r) => JSON.parse(r.content[0].text))
  for (const bad of [['computer', 'click'], ['worktree', 'create']]) {
    const r = await call('orca', bad)
    assert.equal(r.status, 'denied')
  }
  assert.equal((await call('gh', ['api', 'repos/x'])).status, 'denied')
  assert.equal(pi.execs.length, 0)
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

test('router_log shows the last lines the router wrote', async () => {
  const home = install()
  writeFileSync(join(home, 'router.log'), Array.from({ length: 50 }, (_, i) => `line ${i}`).join('\n') + '\n')
  const pi = await load(home, { DISPATCH_STATE: home })
  const r = JSON.parse((await pi.tools.get('router_log').execute('id', { lines: 3 })).content[0].text)
  assert.deepEqual(r.text.trim().split('\n'), ['line 47', 'line 48', 'line 49'])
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
    assert.deepEqual(session.getActiveToolNames(), settings.defaultTools)
    await session.prompt('──── From: w (worker_done) ────\nctx_abcdef123456\nDone')
    assert.equal(session.messages.length, 0, 'no user message and no model turn')
    assert.deepEqual(f.read().map((c) => c.argv.at(-1)), ['event'])
  } finally {
    session.dispose()
  }
})
