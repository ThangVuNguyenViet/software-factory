// #518: a fake mail through the router gives "handled" and exactly one bin/dispatch event call; an ask continues to the model.
import test from 'node:test'
import assert from 'node:assert/strict'
import { route, parseReply } from '../god/router/core.mjs'

const fake = (stdout, code = 0) => { const calls = []; return { calls, run: (args, stdin) => { calls.push({ args, stdin }); return { code, stdout } } } }

test('worker_done mail is handled with one dispatch event call', () => {
  const f = fake('{"action":"worker-done","handled":true}\n')
  const mail = '──── From: w (worker_done) ────\nctx_abc\nDone'
  assert.equal(route(mail, f.run).handled, true)
  assert.deepEqual(f.calls.map((c) => c.args), [['event']])
  assert.equal(f.calls[0].stdin, mail)
})
test('an ask continues to the model', () => {
  const f = fake('{"action":"event","type":"ask","handled":false}\n')
  assert.equal(route('──── From: w (ask) ────\nWhich?', f.run).handled, false)
})
test('the owner text is not forwarded at all', () => {
  const f = fake('')
  assert.equal(route('file a ticket for the export button', f.run).handled, false)
  assert.equal(f.calls.length, 0)
})
test('a failing dispatch is not handled', () => {
  assert.equal(route('Orca nudge', fake('', 2).run).handled, false)
})
test('a quick reply becomes dispatch reply', () => {
  assert.deepEqual(parseReply('item 3 answered: Go'), { item: '3', label: 'Go' })
  const f = fake('{"action":"approve"}\n')
  assert.equal(route('item 3 answered: Go', f.run).handled, true)
  assert.deepEqual(f.calls[0].args, ['reply', '--item', '3', '--label', 'Go'])
})
