// The front desk router's decisions, with no Pi and no model (ADR 0006, spec #509). god-router.ts passes each input here.
// run(args, stdin) runs `bin/dispatch <args>` and returns { code, stdout }.

const HEADER = /From:\s*.+?\s*\(([a-z_]+)\)/
const REPLY = /item\s*#?(\d+)[\s\S]*?(?:answered|replied|chose|picked|reply)[:\s]+"?([^"\n]+?)"?\s*$/i

export function isMail(text) {
  return HEADER.test(text) || /nudge/i.test(text)
}

// A card's quick reply: "item 3 ... answered: Go". Returns { item, label } or null.
export function parseReply(text) {
  const m = REPLY.exec(text.trim())
  return m ? { item: m[1], label: m[2].trim() } : null
}

// Returns { handled, log } . handled true => the model is skipped for this input.
export function route(text, run) {
  const reply = parseReply(text)
  if (reply) {
    const done = run(['reply', '--item', reply.item, '--label', reply.label], '')
    return { handled: done.code === 0, log: done.stdout }
  }
  if (!isMail(text)) return { handled: false, log: '' }
  const done = run(['event'], text)
  const lines = done.stdout.split('\n').filter(Boolean).map((l) => { try { return JSON.parse(l) } catch { return {} } })
  const handled = done.code === 0 && lines.length > 0 && lines[0].handled !== false
  return { handled, log: done.stdout }
}
