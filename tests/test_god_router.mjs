// #518: fake mail through the router gives "handled" and one bin/dispatch call; what needs judgement continues to the model.
// The items mail is verbatim from GOD's Pi session (Orca 1.4.287), tail elided.
import test from 'node:test'
import assert from 'node:assert/strict'
import { route, parseHeader } from '../god/router/core.mjs'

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
test('an items mail is never sent to dispatch: the answer reaches the model as free text, only the page records a decision (#646)', () => {
  for (const answer of ['Merge (recommended)', 'Go', 'Yes, fix the launch and start it']) {
    const f = fake('{"handled":true}\n')
    assert.equal(route(items(ans(45, 'e3718', 'e3724', answer)), f.run).handled, false)
    assert.equal(f.calls.length, 0)
  }
})
