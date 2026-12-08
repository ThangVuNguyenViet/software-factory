// #594: the front desk's tools (god/router/tools.mjs) with a fake command runner. relay_report, the option parsing and the
// deny-lists keep the old router's behaviour (~/.orca/bots/god/.pi/tests/core.test.mjs, 3 Dec), minus worker starts and leases.
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createTools, askOptions, deniedOrca, deniedGh, deniedDispatch, deniedShell, markRecommended, relayPost, FRONT_DESK_TOOLS } from '../god/router/tools.mjs'

function setup(messages = [], { out = 'ok' } = {}) {
  const home = mkdtempSync(join(tmpdir(), 'godt-'))
  const calls = []
  const run = async (cmd, args) => {
    calls.push({ cmd, args })
    if (args[1] === 'worker-show') return { code: 0, stdout: JSON.stringify({ result: { runId: 'run_1', state: 'succeeded' } }) }
    if (args[1] === 'inbox') return { code: 0, stdout: JSON.stringify({ result: { messages } }) }
    return { code: 0, stdout: out, stderr: '' }
  }
  const t = createTools({ home, sf: '/sf', python: 'py', run, env: {} })
  return { t, home, calls, orca: () => calls.filter((c) => c.cmd === 'orca').map((c) => c.args) }
}
const fileArg = (args, flag) => readFileSync(args[args.indexOf(flag) + 1], 'utf8')
const REPORT = 'Done.\n  - kept   two spaces\n\t- tab, `ticks`, "quotes", ünïcødé ✓\n\n> not my quote\n'

test('seven front desk tools, with a shell for checks (owner, 7 Dec 2026)', () => {
  assert.deepEqual(FRONT_DESK_TOOLS, ['orca', 'gh', 'dispatch', 'shell', 'relay_report', 'wiki', 'router_log'])
})

test('GOD checks and starts quick workers itself; merges and his gates stay his (owner, 7 Dec 2026)', () => {
  // the Home chat, 7 Dec: "PLEASE VERIFY", "spawn a worker to fix this" were answered "I can't from here"
  for (const ok of [['orchestration', 'worker-start', '--spec', 'x'], ['terminal', 'read', '--terminal', 't'], ['agent', 'read', 'x'], ['worktree', 'ps']]) assert.equal(deniedOrca(ok), null, ok.join(' '))
  for (const ok of [['sessions', '--open'], ['route', 'x', '--repo', 'o/r', '--to', 'new', '--why', 'y'], ['file-change', 'x', '--repo', 'o/r'], ['session', 'x'], ['doctor'], ['needs-you']]) assert.equal(deniedDispatch(ok), null, ok.join(' '))
  for (const bad of [['approve', 'o/r#1', 'merge'], ['review-answer'], ['tick'], ['loop']]) assert.ok(deniedDispatch(bad), bad.join(' '))
  for (const ok of ['curl -s http://127.0.0.1:65287/ | head', 'ps aux | grep dispatch', 'tail -50 ~/.orca/bots/god/loop.log']) assert.equal(deniedShell(ok), null, ok)
  for (const bad of ['gh pr merge 12', 'git push origin main', 'bin/ship merge 12 --repo o/r', 'dispatch approve o/r#1 merge', 'rm -rf ~/Workspace']) assert.ok(deniedShell(bad), bad)
})

test('deny-lists: worker starts, shells and gh api are refused; reads and mail pass', () => {
  for (const bad of [['computer', 'click'], ['worktree', 'create']]) assert.ok(deniedOrca(bad))
  for (const ok of [['bot', 'item', 'list'], ['worktree', 'ps'], ['orchestration', 'send'], ['orchestration', 'check']]) assert.equal(deniedOrca(ok), null)
  assert.ok(deniedGh(['api', 'repos/x']))
  assert.equal(deniedGh(['issue', 'create', '--label', 'step:grill']), null)
  // critic, sf#595: agent starts through automations or dispatch, a flag value before the verb, and merges
  for (const bad of [['automations', 'create', '--provider', 'pi'], ['automations', 'run', 'a1']]) assert.ok(deniedOrca(bad), bad.join(' '))
  assert.equal(deniedOrca(['automations', 'list']), null)
  for (const bad of [['pr', 'merge', '595'], ['-R', 'o/r', 'pr', 'merge', '1'], ['repo', 'delete', 'o/r']]) assert.ok(deniedGh(bad), bad.join(' '))
  assert.equal(deniedGh(['pr', 'view', '1']), null)
})

test('deniedDispatch refuses gates, merges and ticks, and --state or --config', () => {
  for (const ok of [['status'], ['adopt', '45'], ['state', 'o/r#1', '--at', 'build', '--decided', 'x', '--done', 'y', '--next', 'z'], ['event']]) assert.equal(deniedDispatch(ok), null, ok.join(' '))
  for (const bad of [[], ['tick'], ['approve', 'o/r#1', 'merge'], ['review-answer'], ['launchd', 'install'], ['status', '--state', '/x'], ['status', '--config=x'], ['--state', '/x', 'status']]) assert.ok(deniedDispatch(bad), bad.join(' '))
})

test('dispatch runs bin/dispatch with the venv python and the bot home as state', async () => {
  const s = setup([], { out: '{"tasks":[]}' })
  const r = await s.t.dispatch({ args: ['status'] })
  assert.equal(r.code, 0)
  assert.deepEqual(s.calls[0], { cmd: 'py', args: ['/sf/bin/dispatch', '--state', s.home, 'status'] })
})

test('dispatch event passes its text on stdin', async () => {
  const seen = []
  const t = createTools({ home: '/h', sf: '/sf', python: 'py', run: async (cmd, args, opts) => { seen.push(opts); return { code: 0, stdout: '' } }, env: {} })
  await t.dispatch({ args: ['event'], stdin: 'From: w (worker_done)' })
  assert.equal(seen[0].stdin, 'From: w (worker_done)')
})

test('the orca tool strips a "(recommended)" label on bot item set before Orca adds its own', async () => {
  const s = setup()
  await s.t.orca({ args: ['bot', 'item', 'set', '9', '--status', 'needs-you', '--ask', 'Go?', '--option', 'Go (recommended)', '--option', 'Wait'] })
  assert.deepEqual(s.orca()[0].slice(-6), ['--option', 'Go', '--option', 'Wait', '--recommended', '1'])
})

test('relay_report posts the worker report byte for byte and picks the latest mail for that dispatch', async () => {
  const s = setup([
    { id: 'msg_old', type: 'worker_done', sequence: 1, body: 'older', payload: '{"dispatchId":"ctx_aaaaaaaaaaaa"}' },
    { id: 'msg_new', type: 'worker_done', sequence: 2, body: REPORT, subject: 'Built it', payload: '{"dispatchId":"ctx_aaaaaaaaaaaa"}' },
    { id: 'msg_x', type: 'worker_done', sequence: 3, body: 'other', payload: '{"dispatchId":"ctx_bbbbbbbbbbbb"}' },
  ])
  const out = await s.t.relay_report({ dispatch: 'ctx_aaaaaaaaaaaa', target: 'item:12' })
  assert.equal(out.status, 'posted')
  const c = s.orca().find((a) => a[1] === 'item' && a[2] === 'comment')
  assert.equal(c[3], '12')
  const [routing, ...rest] = fileArg(c, '--text-file').split('\n\n')
  assert.equal(Buffer.compare(Buffer.from(rest.join('\n\n')), Buffer.from(REPORT)), 0)
  assert.equal(routing, 'Worker ctx_aaaaaaaaaaaa report "Built it", unchanged:')
})

test('relay_report: options written in the question become quick replies, the recommended one first', async () => {
  const q = 'Which evening? Options: (1) Tonight from 20:00 (recommended). (2) Tomorrow from 20:00. (3) Hold.'
  const s = setup([{ id: 'm', type: 'question', sequence: 1, body: q, payload: JSON.stringify({ dispatchId: 'ctx_aaaaaaaaaaaa', question: q, options: [] }) }])
  assert.equal((await s.t.relay_report({ dispatch: 'ctx_aaaaaaaaaaaa', target: 'ask:159' })).status, 'posted')
  const c = s.orca().find((a) => a[2] === 'set')
  assert.equal(c[c.indexOf('--ask') + 1], 'Which evening?')
  assert.deepEqual(c.filter((x, i) => c[i - 1] === '--option'), ['Tonight from 20:00', 'Tomorrow from 20:00', 'Hold'])
  assert.equal(c[c.indexOf('--recommended') + 1], '1')
})

test('relay_report: a question with no options is not posted', async () => {
  const s = setup([{ id: 'm', type: 'question', sequence: 1, body: 'What now?', payload: '{"dispatchId":"ctx_aaaaaaaaaaaa"}' }])
  const out = await s.t.relay_report({ dispatch: 'ctx_aaaaaaaaaaaa', target: 'ask:3' })
  assert.equal(out.status, 'needs_options')
  assert.match(out.error, /--options/)
  assert.doesNotMatch(out.error, /send_to_worker|spawn_worker/)
  assert.equal(s.orca().some((a) => a[0] === 'bot'), false)
})

test('relay_report posts a message once', async () => {
  const s = setup([{ id: 'msg_q', type: 'worker_done', sequence: 1, body: 'x', payload: '{"dispatchId":"ctx_aaaaaaaaaaaa"}' }])
  assert.equal((await s.t.relay_report({ dispatch: 'ctx_aaaaaaaaaaaa', target: 'item:12', message_id: 'msg_q' })).status, 'posted')
  assert.equal((await s.t.relay_report({ dispatch: 'ctx_aaaaaaaaaaaa', target: 'item:12', message_id: 'msg_q' })).status, 'already_posted')
})

test('relay_report: too long for a reply attaches the whole report unchanged', async () => {
  const long = Array.from({ length: 400 }, (_, i) => `line ${i} — ✓ detail`).join('\n')
  const s = setup([{ id: 'm', type: 'worker_done', sequence: 1, body: long, payload: '{"dispatchId":"ctx_aaaaaaaaaaaa"}' }])
  assert.equal((await s.t.relay_report({ dispatch: 'ctx_aaaaaaaaaaaa', target: 'reply' })).attached, true)
  const c = s.orca().find((a) => a[1] === 'reply')
  assert.equal(fileArg(c, '--file'), long)
  assert.ok(Buffer.byteLength(fileArg(c, '--text-file')) <= 3500)
})

test('option helpers keep their behaviour', () => {
  assert.deepEqual(askOptions('Which one?\n- Keep it\n- Remove it (recommended)\n', []), { options: ['Remove it', 'Keep it'], recommended: 1 })
  assert.deepEqual(markRecommended(['bot', 'item', 'comment', '1', '--text', 'x (recommended)']), ['bot', 'item', 'comment', '1', '--text', 'x (recommended)'])
  assert.equal(relayPost('abc', 'R:', 100).inline, 'R:\n\nabc')
})

test('wiki add keeps a claim that starts with "-" as text', async () => {
  const s = setup()
  await s.t.wiki({ action: 'add', page: 'deploys', text: '-1 day of freeze', supersedes: 'e003' })
  assert.deepEqual(s.calls[0].args.slice(1), ['--wiki', join(s.home, 'wiki'), 'add', '--supersedes', 'e003', '--', 'deploys', '-1 day of freeze'])
})
