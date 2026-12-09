// #594: the front desk's tools (god/router/tools.mjs) with a fake command runner. relay_report, the option parsing and the
// deny-lists keep the old router's behaviour (~/.orca/bots/god/.pi/tests/core.test.mjs, 3 Dec), minus worker starts and leases.
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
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

test('nothing GOD is asked to do is refused (owner, 7 Dec 2026): only dispatch stays on GOD\'s own state and config', () => {
  for (const any of [['computer', 'click'], ['worktree', 'create'], ['orchestration', 'worker-start', '--spec', 'x'], ['automations', 'run', 'a1']]) assert.equal(deniedOrca(any), null, any.join(' '))
  for (const any of [['pr', 'merge', '595'], ['api', 'repos/x'], ['repo', 'delete', 'o/r']]) assert.equal(deniedGh(any), null, any.join(' '))
  for (const any of ['gh pr merge 12', 'git push origin main', 'rm -rf ~/tmp/x', 'curl -s http://127.0.0.1:65287/']) assert.equal(deniedShell(any), null, any)
  for (const any of [['approve', 'o/r#1', 'merge', '--answer', 'merge all'], ['tick'], ['status'], ['route', 'x', '--to', 'adhoc']]) assert.equal(deniedDispatch(any), null, any.join(' '))
  for (const bad of [[], ['status', '--state', '/x'], ['status', '--config=x'], ['--state', '/x', 'status']]) assert.ok(deniedDispatch(bad), bad.join(' '))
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
  assert.match(out.error, /bin\/dispatch ask .*--option/)   // a one-question page, never options on an item (ADR 0046 round 2.4)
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

// sf#877 (owner Q2): every worker GOD starts gets the Waiting note and worker_done rules in its brief, added by code, never by GOD's
// memory. The contract is the command and the "Waiting:" subject the dispatcher reads (dispatcher/askrelay.py WAITING).
const WAIT_RULE = 'orca orchestration send --type status --subject "Waiting: '
test('the orca tool appends the Waiting note and worker_done rules to every worker-start brief; a send is unchanged', async () => {
  const s = setup()
  await s.t.orca({ args: ['orchestration', 'worker-start', '--spec', 'Triage the open PRs.', '--worktree', 'current'] })
  const spec = s.orca()[0][s.orca()[0].indexOf('--spec') + 1]
  assert.ok(spec.startsWith('Triage the open PRs.'), spec)
  assert.ok(spec.includes(WAIT_RULE) && spec.includes('worker_done'), spec)

  const brief = join(s.home, 'brief.md')
  writeFileSync(brief, 'Merge #12.\n')
  await s.t.orca({ args: ['orchestration', 'worker-start', '--spec-file', brief] })
  const copied = fileArg(s.orca()[1], '--spec-file')
  assert.ok(copied.startsWith('Merge #12.\n') && copied.includes(WAIT_RULE) && copied.includes('worker_done'), copied)
  assert.equal(readFileSync(brief, 'utf8'), 'Merge #12.\n')      // GOD's own file is left as it was

  await s.t.orca({ args: ['orchestration', 'worker-start'], files: [{ flag: '--spec-file', content: 'Deploy paino.' }] })
  const given = fileArg(s.orca()[2], '--spec-file')
  assert.ok(given.startsWith('Deploy paino.') && given.includes(WAIT_RULE), given)

  const send = ['orchestration', 'send', '--to', 'dispatch:ctx_1', '--type', 'handoff', '--body', 'Go on.']
  await s.t.orca({ args: send })
  assert.deepEqual(s.orca()[3], send)
})

test('the rules also reach a brief given as --spec=<text> or as a --spec-file path relative to GOD\'s home (critic on #914)', async () => {
  const s = setup()
  await s.t.orca({ args: ['orchestration', 'worker-start', '--spec=Check the deploy.'] })
  const inline = s.orca()[0].find((a) => String(a).startsWith('--spec='))
  assert.ok(inline.startsWith('--spec=Check the deploy.') && inline.includes(WAIT_RULE), inline)

  writeFileSync(join(s.home, 'rel.md'), 'Rotate the keys.\n')
  await s.t.orca({ args: ['orchestration', 'worker-start', '--spec-file=rel.md'] })
  const arg = s.orca()[1].find((a) => String(a).startsWith('--spec-file='))
  const copied = readFileSync(arg.slice('--spec-file='.length), 'utf8')
  assert.ok(copied.startsWith('Rotate the keys.\n') && copied.includes(WAIT_RULE), copied)
})
