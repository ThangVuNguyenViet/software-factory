// #518: fake mail through the router gives "handled" and one bin/dispatch call; what needs judgement continues to the model.
// The items mail is verbatim from GOD's Pi session (Orca 1.4.287), tail elided.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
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
// sf#655: the real delivery from the issue (tests/fixtures/mail/655-block.txt). `dispatch event` ends its mail lines with one event-block
// summary; the tick after it may print more lines, so the router finds the summary by its action, never by position.
const BLOCK_655 = readFileSync(new URL('./fixtures/mail/655-block.txt', import.meta.url), 'utf8')
const FOOTER = BLOCK_655.slice(BLOCK_655.indexOf('[Agent mail.'))
const ASK = '──── From: TERM_B1 (term_b1) (ask) ────\nSubject: Which port should the review server use?\nPort 8080 is taken. 8081 or 9090?\n'
const out = (...lines) => lines.map((l) => JSON.stringify(l)).join('\n') + '\n'
const TICK = { task: 'o/r#3', action: 'wait', why: 'a worker runs' }
test('the 655 delivery, every mail handled: the model gets nothing (sf#655)', () => {
  const f = fake(out({ task: 'o/r#8', action: 'worker-done', handled: true }, { task: 'o/r#9', action: 'worker-done', handled: true },
    { action: 'event', type: 'status', handled: true }, { action: 'event', type: 'status', handled: true },
    { action: 'event', type: 'escalation', handled: true, dropped: true }, { action: 'event-block', mails: 5, handled: 5, rest: '' }, TICK))
  const got = route(BLOCK_655, f.run)
  assert.equal(got.handled, true)
  assert.equal(got.text, undefined)
  assert.deepEqual(f.calls, [{ args: ['event'], stdin: BLOCK_655 }])
})
test('the 655 delivery with a question in it: the model gets only the question and the footer (sf#655)', () => {
  const block = BLOCK_655.replace('[Agent mail.', ASK + '[Agent mail.')
  const f = fake(out({ task: 'o/r#8', action: 'worker-done', handled: true }, { action: 'event', type: 'ask', handled: false },
    { action: 'event-block', mails: 6, handled: 5, rest: ASK + FOOTER }, TICK))
  const got = route(block, f.run)
  assert.equal(got.handled, false)
  assert.equal(got.text, ASK + FOOTER)
  assert.ok(!/worker_done|Waiting:/.test(got.text))
})
test('a single question continues to the model whole, as before (sf#655)', () => {
  const ask = ASK + 'ctx_777777777777\n'
  const got = route(ask, fake(out({ action: 'event', type: 'ask', handled: false }, { action: 'event-block', mails: 1, handled: 0, rest: ask })).run)
  assert.equal(got.handled, false)
  assert.equal(got.text, undefined)
})
test('a failing event with a summary keeps the whole input for the model (sf#655)', () => {
  const got = route(BLOCK_655, fake(out({ action: 'event-block', mails: 5, handled: 4, rest: 'x' }), 1).run)
  assert.equal(got.handled, false)
  assert.equal(got.text, undefined)
})
test('a failing dispatch is not handled', () => {
  assert.equal(route('Orca nudge', fake('', 2).run).handled, false)
})
test('the header reads sender, sender kind and type apart', () => {
  assert.deepEqual(parseHeader(items(ans(45, 'e3718', 'e3724', 'x'))), { sender: 'ORCA:ITEMS', senderKind: 'orca:items', type: 'status' })
  assert.deepEqual(parseHeader('──── From: w (worker_done) ────\n'), { sender: 'w', senderKind: null, type: 'worker_done' })
})
// owner, 7 Dec 2026 (sf#818, option A, replacing #646): each task's item is its thread again. The owner's comment on an item goes to
// `dispatch item-reply`, which sends it to the task's worker by code; no model turn. The text decides nothing: a gate stays a page button.
test('a comment on a task item goes to dispatch item-reply with no model turn, and its reply lines come back for the item (sf#818)', () => {
  const mail = items(ans(45, 'e3718', 'e3724', 'Merge (recommended)'))
  const f = fake('{"handled": true, "replies": [{"item": "45", "text": "No session works on this task now. Its step: build."}]}\n')
  const got = route(mail, f.run)
  assert.equal(got.handled, true)
  assert.deepEqual(f.calls, [{ args: ['item-reply'], stdin: mail }])
  assert.deepEqual(got.replies, [{ item: '45', text: 'No session works on this task now. Its step: build.' }])
})
test('a comment on an item no task owns goes on to GOD whole (sf#818)', () => {
  const got = route(items(ans(45, 'e3718', 'e3724', 'remind me why we need Docker?')), fake('{"handled": false, "replies": []}\n').run)
  assert.equal(got.handled, false)
  assert.equal(got.text, undefined)
})
test('the reply lines are posted on their items as comments (sf#818)', async () => {
  const orcas = []
  const { postReplies } = await import('../god/router/core.mjs')
  await postReplies([{ item: '45', text: 'No session works on this task now. Its step: build.' }], async (args) => { orcas.push(args); return { code: 0, stdout: '' } })
  assert.deepEqual(orcas, [['bot', 'item', 'comment', '45', '--text', 'No session works on this task now. Its step: build.']])
})
test('the sync posts each decision on its item as a comment and records it (sf#818)', async () => {
  const plan = [{ op: 'post', item: '44', task: 'a/b#7', key: 'comment:2', line: 'Sent back: The export button is cut off on a phone.' }]
  const runs = [], orcas = []
  const run = async (args, stdin) => { runs.push({ args, stdin }); return { code: 0, stdout: args[1] === '--plan' ? JSON.stringify(plan) : '{}' } }
  const orca = async (args) => { orcas.push(args); return { code: 0, stdout: '' } }
  const { syncNeedsYou } = await import('../god/router/core.mjs')
  const results = await syncNeedsYou(run, orca)
  assert.deepEqual(orcas, [['bot', 'item', 'comment', '44', '--text', 'Sent back: The export button is cut off on a phone.']])
  assert.deepEqual(results.map((r) => [r.op, r.item, r.key, r.ok]), [['post', '44', 'comment:2', true]])
  assert.deepEqual(JSON.parse(runs[1].stdin).map((r) => r.key), ['comment:2'])
})

test('the sync closes a merged task item with the merge line, and keeps a failed close planned (item 361)', async () => {
  const plan = [{ op: 'done', key: 'a/b#7', item: '44', task: 'a/b#7', line: 'Merged PR #12.' }, { op: 'done', key: 'a/b#8', item: '46', task: 'a/b#8', line: 'Closed.' }]
  const runs = [], orcas = []
  const run = async (args, stdin) => { runs.push({ args, stdin }); return { code: 0, stdout: args[1] === '--plan' ? JSON.stringify(plan) : '{}' } }
  const orca = async (args) => { orcas.push(args); return { code: args[3] === '46' ? 1 : 0, stdout: '' } }
  const { syncNeedsYou } = await import('../god/router/core.mjs')
  const results = await syncNeedsYou(run, orca)
  assert.deepEqual(orcas, [['bot', 'item', 'done', '44', '--note', 'Merged PR #12.'], ['bot', 'item', 'done', '46', '--note', 'Closed.']])
  assert.deepEqual(results.map((r) => [r.op, r.item, r.ok]), [['done', '44', true], ['done', '46', false]])
})

// owner, 6 Dec 2026: the Needs-you sync runs in GOD's process on a file watch; nothing is posted to his chat to trigger it
test('a leftover needs-you nudge is dropped as code: no dispatch call, no orca call', () => {
  const f = fake('[]')
  const got = route('nudge: needs-you sync', f.run)
  assert.equal(got.handled, true)
  assert.equal(f.calls.length, 0)
  assert.match(got.log, /needs-you-nudge-dropped/)
})
test('the sync opens an item for a new waiting page and records what it did', async () => {
  const runs = [], orcas = []
  const run = async (args, stdin) => { runs.push({ args, stdin }); return { code: 0, stdout: args[1] === '--plan' ? JSON.stringify([{ op: 'open', key: 'page:x', title: 'X', line: 'Waiting on you', url: 'http://127.0.0.1:1/', item: null, item_key: 'page:x' }]) : '{}' } }
  const orca = async (args) => { orcas.push(args); return { code: 0, stdout: args[2] === 'add' ? '{"result":{"number":7}}' : '' } }
  const { syncNeedsYou } = await import('../god/router/core.mjs')
  const results = await syncNeedsYou(run, orca)
  assert.deepEqual(results.map((r) => [r.op, r.item, r.ok]), [['open', '7', true]])
  assert.deepEqual(orcas.map((a) => a.slice(0, 3)), [['bot', 'item', 'add'], ['bot', 'item', 'set']])
  assert.deepEqual(runs.map((r) => r.args), [['needs-you', '--plan'], ['needs-you', '--applied']])
})
// owner, 7 Dec 2026: an item shows its task's session thread and PR like default Orca, not only GOD's Home Chat (sf#786)
test('the sync links the item to the task session and PR, and relinks a replaced worker', async () => {
  const plan = [
    { op: 'open', key: 'merge:a/b#7', title: 'X', line: 'Waiting on you', url: 'u', item: '9', item_key: 'a/b#7', links: ['dispatch:ctx_b', 'pr:a/b#12'] },
    { op: 'link', item: '5', item_key: 'a/b#3', links: ['dispatch:ctx_fresh'] },
  ]
  const runs = [], orcas = []
  const run = async (args, stdin) => { runs.push({ args, stdin }); return { code: 0, stdout: args[1] === '--plan' ? JSON.stringify(plan) : '{}' } }
  const orca = async (args) => { orcas.push(args); return { code: 0, stdout: '' } }
  const { syncNeedsYou } = await import('../god/router/core.mjs')
  const results = await syncNeedsYou(run, orca)
  assert.deepEqual(orcas.filter((a) => a[2] === 'link'), [['bot', 'item', 'link', '9', 'dispatch:ctx_b', 'pr:a/b#12'], ['bot', 'item', 'link', '5', 'dispatch:ctx_fresh']])
  assert.deepEqual(results.map((r) => [r.op, r.item, r.ok, r.linked]), [['open', '9', true, ['dispatch:ctx_b', 'pr:a/b#12']], ['link', '5', true, ['dispatch:ctx_fresh']]])
})
// owner, 9 Dec 2026 (items 373 and 374): every Pi chat in GOD's folder runs the watch, so two chats synced the same new page at once and
// each added an item. The sync holds a lock in GOD's state from plan to --applied: a second process finds it held and does nothing.
test('two processes syncing at once open one item for a new page', async () => {
  const { mkdtempSync } = await import('node:fs')
  const { tmpdir } = await import('node:os')
  const { join } = await import('node:path')
  const lock = join(mkdtempSync(join(tmpdir(), 'god-lock-')), 'needs-you.lock')
  let recorded = false
  const adds = []
  const run = async (args) => ({ code: 0, stdout: args[1] === '--plan'
    ? JSON.stringify(recorded ? [] : [{ op: 'open', key: 'page:x', title: 'X', line: 'Waiting on you', url: 'u', item: null, item_key: 'page:x' }])
    : (recorded = true, '{}') })
  const orca = async (args) => {
    if (args[2] === 'add') { adds.push(args); await new Promise((r) => setTimeout(r, 50)); return { code: 0, stdout: `{"result":{"number":${372 + adds.length}}}` } }
    return { code: 0, stdout: '' }
  }
  const { syncNeedsYou } = await import('../god/router/core.mjs')
  const [a, b] = await Promise.all([syncNeedsYou(run, orca, { lock }), syncNeedsYou(run, orca, { lock })])
  assert.equal(adds.length, 1, 'one item, not one per process')
  assert.deepEqual([a, b].map((r) => r === null), [false, true], 'the second process finds the sync busy')
  assert.equal((await syncNeedsYou(run, orca, { lock })).length, 0, 'the lock is released: the next sync runs and finds nothing to do')
})
test('a lock left by a process that died does not stop the sync', async () => {
  const { mkdtempSync, writeFileSync, existsSync } = await import('node:fs')
  const { tmpdir } = await import('node:os')
  const { join } = await import('node:path')
  const lock = join(mkdtempSync(join(tmpdir(), 'god-lock-')), 'needs-you.lock')
  writeFileSync(lock, '999999')        // no such process
  const run = async () => ({ code: 0, stdout: '[]' })
  const { syncNeedsYou } = await import('../god/router/core.mjs')
  assert.deepEqual(await syncNeedsYou(run, async () => ({ code: 0, stdout: '' }), { lock }), [])
  assert.equal(existsSync(lock), false)
})
