// The front desk router's decisions, with no Pi and no model (ADR 0006, spec #509). god-router.ts passes each input here.
// run(args, stdin) runs `bin/dispatch <args>` and returns { code, stdout }.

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

// The owner's answers in an Orca items mail, one per answered line (a mail can carry several):
//   - item 45 "title": answered your question e3718 (event e3724):\n<<<\n<answer>\n>>>
export function parseAnswers(text) {
  const out = []
  const re = /item\s+(\d+)\s+"[^\n]*":\s*answered your question\s+\S+\s+\(event\s+(\w+)\):\s*\n<<<\n([\s\S]*?)\n>>>/g
  for (const m of text.matchAll(re)) out.push({ item: m[1], event: m[2], answer: m[3].trim() })
  return out
}

export function isItemsMail(text) {
  const h = parseHeader(text)
  return h !== null && (h.senderKind === 'orca:items' || /^ORCA:ITEMS$/i.test(h.sender))
}

function jsonLines(stdout) {
  return stdout.split('\n').filter(Boolean).map((l) => { try { return JSON.parse(l) } catch { return {} } })
}

// Returns { handled, log } . handled true => the model is skipped for this input.
export function route(text, run, orca = null) {
  if (text.length < 600 && text.includes(NEEDS_YOU_NUDGE)) {     // Orca may wrap an automation's prompt in its own header lines
    const results = orca ? syncNeedsYou(run, orca) : []
    return { handled: true, log: JSON.stringify({ action: 'needs-you-sync', ops: results.length, failed: results.filter((r) => !r.ok).length }) + '\n' }
  }
  if (isItemsMail(text)) {
    const answers = parseAnswers(text)
    if (answers.length === 0) return { handled: false, log: '' }
    let handled = true
    let log = ''
    for (const a of answers) {
      const done = run(['reply', '--item', a.item, '--answer', a.answer, '--event', a.event], '')
      log += done.stdout
      const first = jsonLines(done.stdout)[0]
      if (done.code !== 0 || !first || first.handled === false) handled = false   // free text or no card: GOD's judgement
    }
    return { handled, log }
  }
  if (!isMail(text)) return { handled: false, log: '' }
  const done = run(['event'], text)
  const lines = jsonLines(done.stdout)
  // one line per mail in the delivery (sf#656): any mail the dispatcher could not handle sends the whole delivery to GOD's chat
  const handled = done.code === 0 && lines.length > 0 && lines.every((l) => l.handled !== false)
  return { handled, log: done.stdout }
}

// The waiting list and Orca's Needs you are one list (owner, 6 Dec 2026). Only a bot's own chat writes items, so this runs here, in GOD's
// chat, as code: `dispatch needs-you --plan` says what to open and close, orca does it, `dispatch needs-you --applied` records it.
// run(args, stdin) runs bin/dispatch; orca(args) runs the orca CLI. Returns the results it recorded.
export const NEEDS_YOU_NUDGE = 'nudge: needs-you sync'

export function syncNeedsYou(run, orca) {
  const planned = run(['needs-you', '--plan'], '')
  let ops = []
  try { ops = JSON.parse(planned.stdout || '[]') } catch { return [] }
  const results = []
  for (const op of ops) {
    let item = op.item
    let ok = true
    if (op.op === 'open') {
      if (!item) {
        const added = orca(['bot', 'item', 'add', '--title', (op.title || op.line).slice(0, 120), '--json'])
        try {
          const d = JSON.parse(added.stdout || '{}')
          const r = d.result || d
          item = String(r.number ?? (r.item || {}).number ?? '')
        } catch { item = '' }
        if (added.code !== 0 || !item) ok = false
      }
      if (ok) {
        const set = orca(['bot', 'item', 'set', item, '--status', 'needs-you', '--ask', op.line,
          '--comment', `Open in Chrome: ${op.url}`])
        ok = set.code === 0
      }
    } else if (op.op === 'close') {
      ok = !item || orca(['bot', 'item', 'set', item, '--status', 'in-progress', '--note', 'Answered on the page.']).code === 0
    }
    results.push({ op: op.op, key: op.key, item, task: op.task, item_key: op.item_key, ok })
  }
  if (results.length) run(['needs-you', '--applied'], JSON.stringify(results))
  return results
}
