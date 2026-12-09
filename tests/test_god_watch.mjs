// owner, 6 Dec 2026: the extension syncs Needs you when the waiting list changes, from its own process, with no chat message.
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

test('a write to waiting.json syncs within seconds, once per burst', async () => {
  const home = mkdtempSync(join(tmpdir(), 'god-watch-'))
  process.env.DISPATCH_STATE = home
  const { watchNeedsYou } = await import(`../god/extensions/god-router.ts?${Date.now()}`)
  let syncs = 0
  const lines = []
  const keep = setInterval(() => {}, 1000)      // the watch is unref'd: hold the test process open
  const stop = watchNeedsYou((l) => lines.push(l), async () => { syncs += 1; return [{ op: 'open', ok: true }] })
  await new Promise((r) => setTimeout(r, 2500))      // the first sync at start
  const first = syncs
  for (let i = 0; i < 5; i++) writeFileSync(join(home, 'waiting.json'), JSON.stringify({ items: [i] }))
  await new Promise((r) => setTimeout(r, 2500))
  stop()
  clearInterval(keep)
  assert.equal(first, 1)
  assert.equal(syncs, 2, 'five writes in a burst give one sync')
  assert.match(lines.join(''), /"via":"watch"/)
})

test('a sync another process holds is tried again, not dropped (items 373 and 374)', async () => {
  process.env.DISPATCH_STATE = mkdtempSync(join(tmpdir(), 'god-watch-'))
  const { watchNeedsYou } = await import(`../god/extensions/god-router.ts?busy${Date.now()}`)
  const got = []
  const keep = setInterval(() => {}, 1000)
  const stop = watchNeedsYou(() => {}, async () => { got.push(got.length ? 'ran' : 'busy'); return got.length === 1 ? null : [] })
  await new Promise((r) => setTimeout(r, 4000))
  stop()
  clearInterval(keep)
  assert.deepEqual(got, ['busy', 'ran'])
})
