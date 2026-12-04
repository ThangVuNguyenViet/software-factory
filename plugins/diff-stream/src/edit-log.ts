// Tails the edit log written by hooks/pi/diff-stream-edits.ts (the Pi extension): one JSON line per edit or write,
// including those made inside codemode. Starts at the end of the file (what happened while nothing listened is
// caught up by the file watcher), polls the size, and survives the file being absent, replaced or truncated.
// Plain code (no parameter properties), because brother-vm runs it type-stripped through watch-cli.ts.
import { closeSync, openSync, readSync, statSync } from 'node:fs'

export type PiEdit = { session: string; cwd: string; path: string; patch: string; ts: number; tool: string; parent: string | null }

export function parseEdit(line: string): PiEdit | null {
  try {
    const e = JSON.parse(line) as Partial<PiEdit>
    if (typeof e.path === 'string' && typeof e.patch === 'string' && typeof e.ts === 'number' && typeof e.session === 'string') {
      return { session: e.session, cwd: String(e.cwd ?? ''), path: e.path, patch: e.patch, ts: e.ts, tool: String(e.tool ?? 'edit'), parent: e.parent ?? null }
    }
  } catch {}
  return null
}

export function tailEditLog(file: string, onEdit: (e: PiEdit) => void, pollMs = 500): { stop: () => void } {
  let offset = 0
  let rest = ''
  function size(): number {
    try {
      return statSync(file).size
    } catch {
      return -1
    }
  }
  const poll = () => {
    const now = size()
    if (now < 0) {
      offset = 0
      rest = ''
      return
    }
    if (now < offset) {
      offset = 0 // truncated or replaced
      rest = ''
    }
    if (now === offset) return
    const fd = openSync(file, 'r')
    try {
      const buf = Buffer.alloc(Math.min(now - offset, 8 * 1024 * 1024))
      const n = readSync(fd, buf, 0, buf.length, offset)
      offset += n
      rest += buf.toString('utf8', 0, n)
    } finally {
      closeSync(fd)
    }
    const nl = rest.lastIndexOf('\n')
    if (nl < 0) return
    const lines = rest.slice(0, nl).split('\n')
    rest = rest.slice(nl + 1)
    for (const l of lines) {
      const e = l ? parseEdit(l) : null
      if (e) onEdit(e)
    }
  }
  offset = Math.max(size(), 0)
  const timer = setInterval(poll, pollMs)
  return { stop: () => clearInterval(timer) }
}
