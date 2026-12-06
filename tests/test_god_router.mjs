// #518: fake mail through the router gives "handled" and one bin/dispatch call; what needs judgement continues to the model.
// The items mail is verbatim from GOD's Pi session (Orca 1.4.287), tail elided.
import test from 'node:test'
import assert from 'node:assert/strict'
import { route, parseHeader, parseAnswers } from '../god/router/core.mjs'

const fake = (stdout, code = 0) => { const calls = []; return { calls, run: (args, stdin) => { calls.push({ args, stdin }); return { code, stdout } } } }
const items = (...answers) => `──── From: ORCA:ITEMS (orca:items) (status) ────
Subject: Your owner updated (item 45 "Paino add-song item 3: song request record")
Your owner changed item 45 "Paino add-song item 3: song request record":
${answers.join('\n')}
- item 45 "Paino add-song item 3: song request record": moved it to In progress (event e3725)

Your owner answered your question, and the item is In progress again: carry on with that answer. ...
[Payload: {"botItems":[{"uid":"x","number":45,"eventId":"e3724","kind":"commented"}],"itemOwner":{"botId":"x","name":"GOD"}}]`
const ans = (item, q, ev, text) => `- item ${item} "Paino add-song item 3: song request record": answered your question ${q} (event ${ev}):\n<<<\n${text}\n>>>`

test('worker_done mail is handled with one dispatch event call', () => {
  const f = fake('{"action":"worker-done","handled":true}\n')
  const mail = '──── From: w (worker_done) ────\nctx_abc\nDone'
  assert.equal(route(mail, f.run).handled, true)
  assert.deepEqual(f.calls.map((c) => c.args), [['event']])
  assert.equal(f.calls[0].stdin, mail)
})
test('an ask continues to the model', () => {
  assert.equal(route('──── From: w (ask) ────\nWhich?', fake('{"handled":false}\n').run).handled, false)
})
test('the owner text is not forwarded at all', () => {
  const f = fake('')
  assert.equal(route('file a ticket for the export button', f.run).handled, false)
  assert.equal(f.calls.length, 0)
})
test('a delivery whose second mail is a question goes to the model as a whole (sf#656)', () => {
  const delivery = '──── From: a (worker_done) ────\nctx_aaa\nDone\n──── From: b (ask) ────\nctx_bbb\nWhich port?\n'
  const f = fake('{"task":"x#1","action":"worker-done","handled":true}\n{"action":"event","type":"ask","handled":false}\n')
  assert.equal(route(delivery, f.run).handled, false)
  assert.equal(f.calls.length, 1)
})
test('a failing dispatch is not handled', () => {
  assert.equal(route('Orca nudge', fake('', 2).run).handled, false)
})
test('the header reads sender, sender kind and type apart', () => {
  assert.deepEqual(parseHeader(items(ans(45, 'e3718', 'e3724', 'x'))), { sender: 'ORCA:ITEMS', senderKind: 'orca:items', type: 'status' })
  assert.deepEqual(parseHeader('──── From: w (worker_done) ────\n'), { sender: 'w', senderKind: null, type: 'worker_done' })
})
test('an items mail is never sent to dispatch event', () => {
  const f = fake('{"action":"approve","handled":true}\n')
  route(items(ans(45, 'e3718', 'e3724', 'Merge (recommended)')), f.run)
  assert.deepEqual(f.calls.map((c) => c.args[0]), ['reply'])
})
test('an answer becomes dispatch reply with item, answer and event id', () => {
  const f = fake('{"action":"approve","handled":true}\n')
  const r = route(items(ans(45, 'e3718', 'e3724', 'Merge (recommended)')), f.run)
  assert.equal(r.handled, true)
  assert.deepEqual(f.calls[0].args, ['reply', '--item', '45', '--answer', 'Merge (recommended)', '--event', 'e3724'])
})
test('a mail with two items makes two replies', () => {
  const text = items(ans(45, 'e1', 'e2', 'Go'), ans(46, 'e3', 'e4', 'Hold'))
  assert.equal(parseAnswers(text).length, 2)
  const f = fake('{"handled":true}\n')
  assert.equal(route(text, f.run).handled, true)
  assert.deepEqual(f.calls.map((c) => c.args[2]), ['45', '46'])
})
test('a repeated mail sends the same event id again, so dispatch can ignore it', () => {
  const text = items(ans(45, 'e1', 'e2', 'Go'))
  const f = fake('{"action":"reply-repeat","handled":true}\n')
  route(text, f.run); route(text, f.run)
  assert.deepEqual(f.calls.map((c) => c.args[c.args.indexOf('--event') + 1]), ['e2', 'e2'])
})
test('free text, the real answer, continues to the model', () => {
  const f = fake('{"action":"reply","handled":false,"why":"free text"}\n')
  const r = route(items(ans(45, 'e3718', 'e3724', 'Yes, fix the launch and start it')), f.run)
  assert.equal(r.handled, false)
  assert.equal(parseAnswers(items(ans(45, 'e3718', 'e3724', 'Yes, fix the launch and start it')))[0].answer, 'Yes, fix the launch and start it')
})
test('one free-text answer among two keeps the mail for the model', () => {
  let n = 0
  const run = () => ({ code: 0, stdout: n++ === 0 ? '{"handled":true}\n' : '{"handled":false}\n' })
  assert.equal(route(items(ans(45, 'a', 'b', 'Go'), ans(46, 'c', 'd', 'maybe')), run).handled, false)
})
test('an items mail with no answer (a status move only) continues', () => {
  const f = fake('')
  assert.equal(route(items(), f.run).handled, false)
  assert.equal(f.calls.length, 0)
})

test('the needs-you nudge runs the plan with orca as code and records the results', async () => {
  const { syncNeedsYou, NEEDS_YOU_NUDGE } = await import('../god/router/core.mjs')
  const calls = []
  const plan = [{ op: 'open', key: 'grill:a/b#7', task: 'a/b#7', item_key: 'a/b#7', title: 'Add export', line: 'Waiting on you: the design session.', url: 'http://x/', item: null },
                { op: 'close', key: 'merge:a/b#3', item: '12', task: 'a/b#3' }]
  const run = (args, stdin) => { calls.push(['dispatch', ...args, stdin]); return { code: 0, stdout: args.includes('--plan') ? JSON.stringify(plan) : '{}' } }
  const orca = (args) => { calls.push(['orca', ...args]); return { code: 0, stdout: args[2] === 'add' ? '{"ok":true,"result":{"number":44}}' : '{}' } }
  const got = route(NEEDS_YOU_NUDGE, run, orca)
  assert.equal(got.handled, true)                                  // no model turn
  assert.deepEqual(calls.filter((c) => c[0] === 'orca').map((c) => c.slice(1, 5)),
    [['bot', 'item', 'add', '--title'], ['bot', 'item', 'set', '44'], ['bot', 'item', 'set', '12']])
  const setOpen = calls.find((c) => c[0] === 'orca' && c[4] === '44')
  assert.ok(setOpen.includes('needs-you') && setOpen.includes('Open in Chrome: http://x/'))
  const recorded = JSON.parse(calls.find((c) => c[0] === 'dispatch' && c.includes('--applied')).at(-1))
  assert.deepEqual(recorded.map((r) => [r.op, r.item, r.ok]), [['open', '44', true], ['close', '12', true]])
  assert.equal(syncNeedsYou(() => ({ code: 0, stdout: '[]' }), orca).length, 0)
})
