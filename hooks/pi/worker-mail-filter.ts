// Worker mail that needs no judgement never takes a model turn (owner, 6 Dec 2026: a session that starts its own workers paid a full turn
// for every status and every "stopped without reporting" while the worker had said it was waiting). Linked into every Pi session by
// sf-install (dispatcher/install.py, hooks/pi). GOD's chat has its own router (god/extensions/god-router.ts) and is left alone.
// Facts only: the mail's type, and the worker's own last output. Everything else (a question, a real failure, worker_done, the owner's
// words) reaches the model. Each worker mail is counted in <god home>/state/mail-turns.jsonl for `dispatch stats`.
import { appendFileSync, mkdirSync } from "node:fs"
import { homedir } from "node:os"
import { join } from "node:path"

const GOD_HOME = process.env.DISPATCH_STATE ?? join(homedir(), ".orca/bots/god")

export function header(text: string) {
  const line = /From:\s*(.+?)\s*─*\s*$/m.exec(text)
  if (!line) return null
  const parens = [...line[1].matchAll(/\(([^)]*)\)/g)].map((m) => m[1])
  return { sender: line[1].replace(/\s*\(.*$/, "").trim(), type: parens[parens.length - 1] ?? null }
}

// "drop" when the mail needs no turn, "pass" otherwise, null when it is not worker mail at all
export function classify(text: string): "drop" | "pass" | null {
  const h = header(text)
  if (!h || !h.type) return null
  if (h.type === "status") return "drop"
  if (h.type === "escalation" && /ended its turn without sending worker_done/.test(text)) {
    const last = (/Last output:\s*\n([\s\S]*?)(?:\nFull output:|$)/.exec(text) ?? [])[1] ?? ""
    if (/\b(wait(ing)?|bg_run|suite|running|in the background)\b/i.test(last)) return "drop"
  }
  return "pass"
}

function count(type: string | null, sender: string, verdict: string) {
  try {
    const dir = join(GOD_HOME, "state")
    mkdirSync(dir, { recursive: true })
    appendFileSync(join(dir, "mail-turns.jsonl"), JSON.stringify({ at: Date.now() / 1000, session: process.cwd(), type, sender, turn: verdict === "pass" }) + "\n")
  } catch { /* counting never blocks a session */ }
}

export default function (pi: any) {
  if (process.cwd().startsWith(GOD_HOME)) return       // GOD's chat: its router handles mail
  pi.on("input", async (event: { text: string }) => {
    const text = event.text ?? ""
    const verdict = classify(text)
    if (verdict === null) return { action: "continue" }
    const h = header(text)
    count(h?.type ?? null, h?.sender ?? "", verdict)
    return { action: verdict === "drop" ? "handled" : "continue" }
  })
}
