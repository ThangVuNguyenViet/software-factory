// Loads the real panel/app.js in a DOM with a stubbed Orca bridge that answers like the worker, on 11 entries
// copied from a real storage.json (home-folder notes and entries from four dedicated workspaces), and checks
// what the person would see: cards under default and stale saved filters, a line when a filter hides entries,
// the answer to stream.list in pieces, and a failed load that says so instead of showing an empty stream.
// jsdom is not a dependency of the plugin and Orca's own test runner only loads files inside the plugin, so this
// runs with plain node: `node --test test/panel-dom.check.mjs` (it uses the jsdom in ~/tmp/diff-stream/tsc, or DIFF_STREAM_JSDOM).
import { after, test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

const panel = (f) => readFileSync(new URL(`../panel/${f}`, import.meta.url), 'utf8')
const base = JSON.parse(readFileSync(new URL('./fixtures/stored-entries.json', import.meta.url), 'utf8'))
// watcher entries: one attributed, one scratch, one unattributed, one from brother-vm (the filters under test)
const code = base.find((e) => e.kind === 'code')
const watched = (id, extra) => ({ ...code, id, at: code.at + 1000 + id.length, source: 'watch', agent: 'claude', key: id, file: `w-${id}.ts`, ...extra })
const sample = base
const withWatched = [...base, watched('w1', {}), watched('w22', { scratch: true }), watched('w333', { agent: 'unattributed', unattributed: true }), watched('w4444', { host: 'brother-vm' })]
const jsdomPath = process.env.DIFF_STREAM_JSDOM ?? join(homedir(), 'tmp/diff-stream/tsc/node_modules/jsdom/lib/api.js')
if (!existsSync(jsdomPath)) throw new Error(`jsdom not found at ${jsdomPath}; set DIFF_STREAM_JSDOM`)

/** jsdom has no layout: a page as tall as its cards, a scroll position the panel can move and a viewport. */
function layout(w, { innerHeight, cardH }) {
  let y = 0
  w.innerHeight = innerHeight
  w.scrollCalls = []
  const height = () => w.document.getElementById('stream').children.length * cardH + 100
  Object.defineProperty(w.document.documentElement, 'scrollHeight', { get: height })
  Object.defineProperty(w, 'scrollY', { get: () => y })
  w.scrollTo = (_x, to) => {
    y = Math.max(0, Math.min(to, height() - innerHeight))
    w.scrollCalls.push(y)
    w.dispatchEvent(new w.Event('scroll'))
  }
  w.scrollBy = (_x, dy) => w.scrollTo(0, y + dy)
  w.userScroll = (to) => { y = Math.max(0, Math.min(to, height() - innerHeight)); w.dispatchEvent(new w.Event('scroll')) }
}
async function open(opts) {
  const { JSDOM } = await import(jsdomPath)
  const html = panel('index.html').replace(/<script src="[^"]+"><\/script>/g, '')
  const w = new JSDOM(html, { runScripts: 'outside-only', pretendToBeVisual: true, url: 'http://localhost/' }).window
  if (opts.prefs) w.localStorage.setItem('diff-stream:prefs', JSON.stringify(opts.prefs))
  const tries = {}
  const handlers = {}
  const newestFirst = [...(opts.entries ?? sample)].reverse().sort((a, b) => b.at - a.at) // as the worker sends it: newest first
  w.orca = {
    host: { call: async () => null },
    plugin: {
      request: async (name, input) => {
        if (name === 'stream.head') return opts.head ? opts.head() : { id: newestFirst[0].id, total: newestFirst.length }
        if (name !== 'stream.list') return { ok: true }
        const offset = input?.offset ?? 0
        tries[offset] = (tries[offset] ?? 0) + 1
        if (opts.answer) return opts.answer(offset, tries[offset])
        return { entries: newestFirst, lastReadAt: 0, total: newestFirst.length, next: null }
      },
      on: (ev, fn) => { handlers[ev] = fn }
    }
  }
  w.emit = (ev, payload) => handlers[ev](payload)
  w.scrollTo = () => {}
  w.scrollBy = () => {}
  if (opts.layout) layout(w, opts.layout)
  w.CSS = { escape: (s) => s }
  const realSetTimeout = w.setTimeout.bind(w)
  const realSetInterval = w.setInterval.bind(w)
  w.setInterval = (fn, ms) => realSetInterval(fn, ms >= 10000 ? 30 : ms) // the 10 s resync
  w.setTimeout = (fn, ms) => realSetTimeout(fn, ms && ms > 100 ? 5 : ms) // retries wait seconds
  w.eval(panel('vendor/diff2html-ui-slim.min.js'))
  w.eval(panel('app.js'))
  await new Promise((r) => setTimeout(r, 400))
  return w
}
const cards = (w) => w.document.querySelectorAll('article.entry').length
const note = (w) => (w.document.getElementById('hidden').hidden ? '' : (w.document.getElementById('hiddenText').textContent ))
const kinds = (k) => sample.filter((e) => e.kind === k).length

test('the sample holds what the owner described: entries from dedicated workspaces next to home-folder notes', () => {
  assert.ok(sample.length >= 11)
  assert.ok(sample.filter((e) => e.workspacePath.includes('/orca/workspaces/')).length >= 8)
  assert.ok(kinds('code') > 0 && kinds('other') > 0 && kinds('docs') > 0)
})

test('default filter: the workspace changes show as cards, and the ones the filter hides are counted', async () => {
  const w = await open({})
  assert.equal(cards(w), kinds('code'))
  assert.match(note(w), new RegExp(`^${sample.length - kinds('code')} changes hidden by the filter`))
  const options = [...w.document.querySelectorAll('#ws option')].map((o) => o.value).filter(Boolean)
  assert.ok(options.some((o) => o.endsWith('/cabezon')) && options.some((o) => o.endsWith('/danio')))
  w.close()
})

test('a saved workspace filter that matches nothing is dropped, so it cannot hide every entry', async () => {
  const w = await open({ prefs: { kind: 'code', ws: '/Users/vietthangvunguyen/orca/workspaces/gone/old' } })
  assert.equal(cards(w), kinds('code'))
  assert.equal(JSON.parse(w.localStorage.getItem('diff-stream:prefs')).ws, '')
  w.close()
})

test('a saved filter that hides everything says so, and one click shows all', async () => {
  const w = await open({ prefs: { kind: 'image', ws: '' } })
  assert.match(note(w), new RegExp(`^${sample.length - kinds('image')} changes hidden by the filter \\(Images\\)`))
  assert.equal(cards(w), kinds('image'))
  assert.equal(w.document.getElementById('empty').textContent, 'Nothing here matches the filter.')
  w.document.getElementById('showAll').click()
  assert.equal(cards(w), sample.length)
  assert.equal(note(w), '')
  assert.deepEqual(JSON.parse(w.localStorage.getItem('diff-stream:prefs')), { kind: 'all', ws: '', scratch: true, unattr: true })
  w.close()
})

test('a workspace filter on the home folder shows its entries only, and Show all brings the rest', async () => {
  const home = sample.find((e) => !e.workspacePath.includes('/orca/workspaces/')).workspacePath
  const w = await open({ prefs: { kind: 'all', ws: home } })
  assert.equal(cards(w), sample.filter((e) => e.workspacePath === home).length)
  assert.match(note(w), /hidden by the filter/)
  w.document.getElementById('showAll').click()
  assert.equal(cards(w), sample.length)
  w.close()
})

test('a stream sent in pieces is all shown', async () => {
  const sorted = [...sample].sort((a, b) => b.at - a.at)
  const w = await open({
    prefs: { kind: 'all', ws: '' },
    answer: (offset) => ({ entries: sorted.slice(offset, offset + 4), lastReadAt: 0, total: sorted.length, next: offset + 4 < sorted.length ? offset + 4 : null })
  })
  assert.equal(cards(w), sample.length)
  w.close()
})

test('a stream.list that fails is retried, and a failure that stays is said, not shown as an empty stream', async () => {
  const flaky = await open({ answer: (offset, tries) => { if (tries < 3) throw new Error('answered with more than 1 MiB'); return { entries: sample, lastReadAt: 0, total: sample.length, next: null } } })
  await new Promise((r) => setTimeout(r, 200))
  assert.equal(cards(flaky), kinds('code'))
  flaky.close()
  const down = await open({ answer: () => { throw new Error('answered with more than 1 MiB') } })
  await new Promise((r) => setTimeout(r, 300))
  assert.equal(cards(down), 0)
  assert.equal(down.document.getElementById('empty').hidden, false)
  assert.match(down.document.getElementById('empty').textContent, /could not be loaded: answered with more than 1 MiB/)
  down.close()
})

test('a panel that missed entries (opened before a worker restart) catches up by itself', async () => {
  const sorted = [...sample].sort((a, b) => b.at - a.at)
  let calls = 0
  const w = await open({
    prefs: { kind: 'all', ws: '' },
    answer: () => ({ entries: ++calls === 1 ? sorted.slice(3) : sorted, lastReadAt: 0, total: sorted.length, next: null })
  })
  await new Promise((r) => setTimeout(r, 400))
  assert.ok(calls >= 2, 'it asked again')
  assert.equal(cards(w), sample.length)
  w.close()
})

// ---- order and scrolling: oldest first, newest at the bottom ----
const synth = (n, start = 1_800_000_000_000) =>
  Array.from({ length: n }, (_, i) => ({ ...sample.find((e) => e.kind === 'code'), id: `syn-${i}`, at: start + i * 1000, file: `src/f${i}.ts` }))
const ids = (w) => [...w.document.querySelectorAll('article.entry')].map((c) => c.dataset.id)
const L = { innerHeight: 800, cardH: 300 }
const atBottom = (w) => w.scrollY === w.document.documentElement.scrollHeight - w.innerHeight

test('order: oldest first, the newest entry is the last card', async () => {
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L })
  const want = [...sample].sort((a, b) => a.at - b.at).map((e) => e.id)
  assert.deepEqual(ids(w), want)
  w.close()
})

test('the first load opens at the bottom, on the newest entry', async () => {
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L })
  assert.ok(w.document.documentElement.scrollHeight > w.innerHeight * 2, 'the page scrolls')
  assert.ok(atBottom(w))
  w.close()
})

test('a reader at the bottom follows new entries, and no "new" button shows', async () => {
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L })
  const before = ids(w).length
  w.emit('stream.entries', { entries: synth(2, Date.now()) })
  assert.equal(ids(w).length, before + 2)
  assert.deepEqual(ids(w).slice(-2), ['syn-0', 'syn-1'])
  assert.ok(atBottom(w), 'scrolled down to the new entries')
  assert.equal(w.document.getElementById('newer').hidden, true)
  w.close()
})

test('a reader within a screen of the bottom still follows', async () => {
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L })
  w.userScroll(w.scrollY - 500) // less than the 800px viewport from the bottom
  w.emit('stream.entries', { entries: synth(1, Date.now()) })
  assert.ok(atBottom(w))
  w.close()
})

test('a reader scrolled up is not moved; a "N new" button counts what arrived and jumps down', async () => {
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L })
  w.userScroll(0)
  const calls = w.scrollCalls.length
  w.emit('stream.entries', { entries: synth(1, Date.now()) })
  assert.equal(w.scrollY, 0)
  assert.equal(w.scrollCalls.length, calls, 'the view was not touched')
  const btn = w.document.getElementById('newer')
  assert.equal(btn.hidden, false)
  assert.equal(btn.textContent, '1 new')
  w.emit('stream.entries', { entries: synth(2, Date.now() + 5000).map((e, i) => ({ ...e, id: `later-${i}` })) })
  assert.equal(btn.textContent, '3 new')
  assert.equal(w.scrollY, 0)
  btn.click()
  assert.ok(atBottom(w))
  assert.equal(btn.hidden, true)
  assert.equal(ids(w).at(-1), 'later-1')
  w.close()
})

test('scrolling back near the bottom clears the "new" button', async () => {
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L })
  w.userScroll(0)
  w.emit('stream.entries', { entries: synth(1, Date.now()) })
  assert.equal(w.document.getElementById('newer').hidden, false)
  w.userScroll(w.document.documentElement.scrollHeight)
  assert.equal(w.document.getElementById('newer').hidden, true)
  w.close()
})

test('older entries load as the reader scrolls up to the top, and the view stays on what was read', async () => {
  const all = synth(150)
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L, answer: () => ({ entries: [...all].reverse(), lastReadAt: 0, total: 150, next: null }) })
  assert.equal(ids(w).length, 60, 'the newest 60 are drawn')
  assert.equal(ids(w)[0], 'syn-90')
  assert.equal(ids(w).at(-1), 'syn-149')
  assert.equal(w.document.getElementById('more').hidden, false)
  assert.equal(w.document.getElementById('more').textContent, 'Show 60 older')
  const readingAt = 1000
  w.userScroll(readingAt) // scrolling up: nowhere near the top yet
  assert.equal(ids(w).length, 60)
  w.userScroll(0) // the top
  assert.equal(ids(w).length, 120)
  assert.equal(ids(w)[0], 'syn-30')
  assert.equal(ids(w)[60], 'syn-90', 'in order, joined to what was there')
  assert.equal(w.scrollY, 60 * L.cardH, 'the view moved down by the height added above, so the same entry is on screen')
  w.userScroll(0)
  assert.equal(ids(w).length, 150)
  assert.equal(w.document.getElementById('more').hidden, true)
  w.close()
})

test('pause holds new entries and resume adds them in order at the bottom', async () => {
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L })
  const before = ids(w).length
  w.document.getElementById('pause').click()
  w.emit('stream.entries', { entries: synth(1, Date.now()) })
  w.emit('stream.entries', { entries: synth(1, Date.now() + 1000).map((e) => ({ ...e, id: 'second' })) })
  assert.equal(ids(w).length, before)
  w.document.getElementById('pause').click()
  assert.deepEqual(ids(w).slice(-2), ['syn-0', 'second'])
  w.close()
})

test('unread dots follow the order: entries after the last read are marked, and All read clears them', async () => {
  const sorted = [...sample].sort((a, b) => a.at - b.at)
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L, answer: () => ({ entries: [...sorted].reverse(), lastReadAt: sorted[sorted.length - 4].at, total: sorted.length, next: null }) })
  const unread = [...w.document.querySelectorAll('article.unread')].map((c) => c.dataset.id)
  assert.deepEqual(unread, sorted.slice(-3).map((e) => e.id), 'the three newest, at the bottom')
  w.document.getElementById('read').click()
  assert.equal(w.document.querySelectorAll('article.unread').length, 0)
  w.emit('stream.entries', { entries: synth(1, Date.now()) })
  assert.deepEqual([...w.document.querySelectorAll('article.unread')].map((c) => c.dataset.id), ['syn-0'])
  w.close()
})

test('filters and Clear keep working: a filter change redraws in order at the bottom, Clear empties', async () => {
  const w = await open({ prefs: { kind: 'all', ws: '' }, layout: L })
  w.document.querySelector('.chip[data-kind="code"]').click()
  const code = [...sample].filter((e) => e.kind === 'code').sort((a, b) => a.at - b.at).map((e) => e.id)
  assert.deepEqual(ids(w), code)
  assert.ok(atBottom(w))
  w.document.getElementById('clear').click()
  assert.equal(ids(w).length, 0)
  w.close()
})

// the panel's timers keep a jsdom window alive; end the run when the tests are done
after(() => setTimeout(() => process.exit(process.exitCode ?? 0), 100).unref?.())

test('Scratch and Unattributed are off by default; each toggle shows its entries, and the hidden note names them', async () => {
  const w = await open({ entries: withWatched })
  const ids = () => [...w.document.querySelectorAll('article.entry')].map((c) => c.dataset.id)
  assert.ok(ids().includes('w1') && ids().includes('w4444'))
  assert.ok(!ids().includes('w22') && !ids().includes('w333'))
  assert.match(note(w), /scratch hidden/)
  assert.match(note(w), /unattributed hidden/)
  const scratch = w.document.getElementById('scratch')
  scratch.click()
  assert.ok(ids().includes('w22') && !ids().includes('w333'))
  assert.equal(scratch.getAttribute('aria-pressed'), 'true')
  w.document.getElementById('unattr').click()
  assert.ok(ids().includes('w333'))
  assert.equal(JSON.parse(w.localStorage.getItem('diff-stream:prefs')).unattr, true)
  assert.match(w.document.querySelector('[data-id="w4444"] .meta').textContent, /brother-vm/)
  w.close()
})

test('an entry that replaces a watcher card (the tool hook arrived late) takes its place', async () => {
  const w = await open({ entries: withWatched })
  const before = cards(w)
  w.emit('stream.entries', { entries: [{ ...watched('hk', { source: 'hook' }), at: Date.now(), replaces: 'w1' }] })
  assert.equal(w.document.querySelector('[data-id="w1"]'), null)
  assert.ok(w.document.querySelector('[data-id="hk"]'))
  assert.equal(cards(w), before)
  w.close()
})
