// The front desk router's decisions, with no Pi and no model (ADR 0006, spec #509). god-router.ts passes each input here.
// run(args, stdin) runs `bin/dispatch <args>` and returns { code, stdout }.
import { closeSync, openSync, readFileSync, statSync, unlinkSync, writeSync } from 'node:fs'

// "──── From: <sender> (<sender kind>) (<type>) ────" for Orca's own mail, "From: <worker> (<type>)" for a worker's.
export function parseHeader(text) {
  const line = /From:\s*(.+?)\s*─*\s*$/m.exec(text)
  if (!line) return null
  const parens = [...line[1].matchAll(/\(([^)]*)\)/g)].map((m) => m[1])
  const sender = line[1].replace(/\s*\(.*$/, '').trim()
  return { sender, senderKind: parens.length > 1 ? parens[0] : null, type: parens[parens.length - 1] ?? null }
}

export function isMail(text) {
  return parseHeader(text) !== null || /nudge/i.test(text)
}

// An Orca items mail: the owner moved, answered or commented on a Needs-you item. A task's item is its thread (owner, 7 Dec 2026, sf#818):
// `dispatch item-reply` sends his words to the task's worker and records no decision (the gates stay page buttons); a comment on an item
// no task owns reaches GOD's chat. Its header type reads (status), so it must never reach `dispatch event`.
export function isItemsMail(text) {
  const h = parseHeader(text)
  return h !== null && (h.senderKind === 'orca:items' || /^ORCA:ITEMS$/i.test(h.sender))
}

function jsonLines(stdout) {
  return stdout.split('\n').filter(Boolean).map((l) => { try { return JSON.parse(l) } catch { return {} } })
}

// Returns { handled, log, text? }. handled true => the model is skipped for this input. handled false with text => the model gets only
// `text`: the mails of a delivery the dispatcher did not handle, with Orca's note (sf#655). handled false, no text => the input unchanged.
export function route(text, run) {
  if (text.length < 600 && text.includes(NEEDS_YOU_NUDGE)) {     // the retired automation's prompt (owner, 6 Dec 2026): a leftover is dropped
    return { handled: true, log: JSON.stringify({ action: 'needs-you-nudge-dropped', why: 'the sync runs on a file watch now' }) + '\n' }
  }
  if (isItemsMail(text)) {
    const done = run(['item-reply'], text)
    let got = {}
    try { got = JSON.parse(done.stdout || '{}') } catch {}
    const log = JSON.stringify({ action: 'item-reply', ...got }) + '\n'
    return done.code === 0 && got.handled ? { handled: true, log, replies: got.replies || [] } : { handled: false, log, replies: got.replies || [] }
  }
  if (!isMail(text)) return { handled: false, log: '' }
  const done = run(['event'], text)
  const lines = jsonLines(done.stdout)
  // sf#655: event's summary line, found by its action (the tick after it prints lines of its own). A delivery of several mails hands
  // the model only the ones left; a single mail goes on whole, as before.
  const block = lines.find((l) => l.action === 'event-block')
  if (done.code === 0 && block) {
    if (!block.rest) return { handled: true, log: done.stdout }
    return block.mails > 1 ? { handled: false, log: done.stdout, text: block.rest } : { handled: false, log: done.stdout }
  }
  // no summary (an older dispatcher, a crash): one line per mail (sf#656), any mail not handled sends the whole delivery to GOD's chat
  const mails = lines.filter((l) => l.action !== 'event-block')
  const handled = done.code === 0 && mails.length > 0 && mails.every((l) => l.handled !== false)
  return { handled, log: done.stdout }
}

// The waiting list and Orca's Needs you are one list (owner, 6 Dec 2026). Only a bot's own process writes its items, so this runs in GOD's
// Pi process, in the router extension, on a watch of the waiting list (god-router.ts watchNeedsYou), never as a chat message: `dispatch
// needs-you --plan` says what to open and close, orca does it, `dispatch needs-you --applied` records it. run(args, stdin) runs
// bin/dispatch and orca(args) the orca CLI; each may return a promise. Returns the results it recorded.
export const NEEDS_YOU_NUDGE = 'nudge: needs-you sync'

//
// Every Pi chat opened in GOD's folder loads this extension and runs the watch (owner, 9 Dec 2026: items 373 and 374 for one grill page,
// one from GOD's Home chat and one from a test chat; 357-367 the same way). The plan reads what is recorded, so two processes between
// --plan and --applied both open the page. `lock` (a file in GOD's state) makes the whole sync one process at a time; a process that
// finds it held returns null and syncs again later, against the recorded state.
const LOCK_STALE_MS = 10 * 60_000

function alive(pid) {
  if (!pid) return false
  try { process.kill(pid, 0); return true } catch (e) { return e.code === 'EPERM' }
}

export function takeLock(path) {
  for (let tries = 0; tries < 2; tries++) {
    try {
      const fd = openSync(path, 'wx')
      writeSync(fd, String(process.pid))
      closeSync(fd)
      return () => { try { if (readFileSync(path, 'utf8') === String(process.pid)) unlinkSync(path) } catch {} }
    } catch (e) {
      if (e.code !== 'EEXIST') throw e
    }
    let pid = 0, age = 0
    try { pid = Number(readFileSync(path, 'utf8')); age = Date.now() - statSync(path).mtimeMs } catch { continue }     // released meanwhile
    if (alive(pid) && age < LOCK_STALE_MS) return null
    try { unlinkSync(path) } catch {}        // its process died mid-sync: take it over
  }
  return null
}

export async function syncNeedsYou(run, orca, { lock } = {}) {
  const release = lock ? takeLock(lock) : () => {}
  if (!release) return null
  try { return await syncOnce(run, orca) } finally { release() }
}

async function syncOnce(run, orca) {
  const planned = await run(['needs-you', '--plan'], '')
  let ops = []
  try { ops = JSON.parse(planned.stdout || '[]') } catch { return [] }
  const results = []
  for (const op of ops) {
    let item = op.item
    let ok = true
    if (op.op === 'open') {
      if (!item) {
        const added = await orca(['bot', 'item', 'add', '--title', (op.title || op.line).slice(0, 120), '--json'])
        try {
          const d = JSON.parse(added.stdout || '{}')
          const r = d.result || d
          item = String(r.number ?? (r.item || {}).number ?? '')
        } catch { item = '' }
        if (added.code !== 0 || !item) ok = false
      }
      if (ok) {
        const set = await orca(['bot', 'item', 'set', item, '--status', 'needs-you', '--ask', op.line,
          '--comment', `Open in Chrome: ${op.url}`])
        ok = set.code === 0
      }
    } else if (op.op === 'post') {
      // sf#818: a decision made on a page, one line on the task's item; a failed post is planned again
      ok = (await orca(['bot', 'item', 'comment', String(item), '--text', op.line])).code === 0
    } else if (op.op === 'done') {
      // the minute check (dispatcher/minute.py): its PR merged or closed, or its workers finished with nothing open
      ok = (await orca(['bot', 'item', 'done', String(item), '--note', op.note || 'Nothing on it is open.'])).code === 0
    } else if (op.op === 'close') {
      // the owner's Send moves the item to In progress with his answer as its comment (owner, 9 Dec 2026)
      ok = !item || (await orca(['bot', 'item', 'set', item, '--status', 'in-progress', '--note', 'Answered on the page.',
        ...(op.note ? ['--comment', op.note] : [])])).code === 0
    }
    // the item shows its task's session thread and PR like default Orca (owner, 7 Dec 2026, sf#786); a failed link is planned again
    // all refs in one call; when Orca refuses it, one ref per call, so a ref it refuses (a worker it does not know) keeps no other off
    let linked = [], unlinked = []
    if ((op.op === 'open' || op.op === 'link') && ok && item && op.links?.length) {
      if ((await orca(['bot', 'item', 'link', item, ...op.links])).code === 0) linked = [...op.links]
      else if (op.links.length > 1) {
        for (const ref of op.links) ((await orca(['bot', 'item', 'link', item, ref])).code === 0 ? linked : unlinked).push(ref)
      } else unlinked = [...op.links]
      if (op.op === 'link') ok = linked.length > 0
    }
    results.push({ op: op.op, key: op.key, item, task: op.task, item_key: op.item_key, ok, linked, unlinked })
  }
  if (results.length) await run(['needs-you', '--applied'], JSON.stringify(results))
  return results
}

// sf#818: the lines `dispatch item-reply` sends back (a task with no live worker) go on their items as comments, from GOD's process
export async function postReplies(replies, orca) {
  for (const r of replies || []) await orca(['bot', 'item', 'comment', String(r.item), '--text', r.text])
}
