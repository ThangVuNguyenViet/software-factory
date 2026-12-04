// The stream's memory: retention, size caps, dedupe and packing into Orca storage pages.
// Pure, so tests cover restarts without Orca. Orca storage limits: 256 KiB a value, 5 MiB in all.
import type { Entry } from './lib.ts'

export const LIMITS = {
  maxEntries: 400,
  maxAgeMs: 7 * 24 * 60 * 60 * 1000,
  maxPatchChars: 32_000,
  maxPatchLines: 400,
  pageChars: 180_000,
  totalChars: 3_000_000,
  dedupeWindowMs: 10 * 60 * 1000,
  maxThumbs: 60,
  thumbChars: 60_000,
  imageMaxBytes: 5 * 1024 * 1024,
  imageChunkChars: 512 * 1024
}

/** Small stable hash (two FNV-1a passes), enough to tell edits apart. */
export function hashText(s: string): string {
  let a = 0x811c9dc5
  let b = 0x01000193 ^ s.length
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i)
    a = Math.imul(a ^ c, 0x01000193) >>> 0
    b = Math.imul(b ^ c, 0x5bd1e995) >>> 0
  }
  return a.toString(36) + b.toString(36)
}

/** Same edit, whichever source reported it: same file and the same added and removed lines. */
export function changeKey(absFile: string, patch: string, image = false): string {
  const changed = patch
    .split('\n')
    .filter((l) => (l.startsWith('+') || l.startsWith('-')) && !l.startsWith('+++') && !l.startsWith('---'))
    .join('\n')
  return hashText(`${absFile}\n${image ? 'image' : changed}`)
}

export function capPatch(patch: string): { patch: string; truncated: boolean } {
  const lines = patch.split('\n')
  let out = lines.length > LIMITS.maxPatchLines ? lines.slice(0, LIMITS.maxPatchLines).join('\n') : patch
  if (out.length > LIMITS.maxPatchChars) out = out.slice(0, out.lastIndexOf('\n', LIMITS.maxPatchChars) + 1 || LIMITS.maxPatchChars)
  return { patch: out, truncated: out.length < patch.length }
}

const size = (e: Entry) => JSON.stringify(e).length

/** A richer source wins when two report the same change: the tool that made it knows who and why; the watcher only saw the file. */
const RANK: Record<Entry['source'], number> = { watch: 0, git: 1, 'pi-session': 2, hook: 2 }

export class Stream {
  entries: Entry[] = [] // newest first
  /** Id of the entry the last add() took the place of (a richer source reported a change the watcher had shown), else null. */
  replaced: string | null = null
  constructor(private now: () => number = Date.now) {}

  /** Loads stored pages; drops bad rows, duplicates and anything past retention. */
  load(pages: unknown[]): void {
    const seen = new Set<string>()
    const rows: Entry[] = []
    for (const page of pages) {
      if (!Array.isArray(page)) continue
      for (const e of page as Entry[]) {
        if (!e || typeof e.id !== 'string' || typeof e.at !== 'number' || seen.has(e.id)) continue
        seen.add(e.id)
        rows.push(e)
      }
    }
    this.entries = rows.reverse().sort((x, y) => y.at - x.at) // pages are oldest first; ties keep arrival order
    this.prune()
  }

  /** Adds an entry unless the same change is already there within the dedupe window (either side of its time). */
  add(e: Entry): boolean {
    this.replaced = null
    const since = e.at - LIMITS.dedupeWindowMs
    const until = e.at + LIMITS.dedupeWindowMs
    for (const x of this.entries) {
      if (x.at > until) continue
      if (x.at < since) break
      if (x.key !== e.key) continue
      if (RANK[e.source] <= RANK[x.source]) return false
      this.replaced = x.id
      this.entries.splice(this.entries.indexOf(x), 1)
      break
    }
    // Newest first; an entry read back from history lands at its own time, not on top.
    let i = 0
    while (i < this.entries.length && this.entries[i].at > e.at) i++
    this.entries.splice(i, 0, e)
    this.prune()
    return this.entries.includes(e)
  }

  /** Keeps the newest entries within count, age and total size. Returns the ids it dropped. */
  prune(): string[] {
    const cutoff = this.now() - LIMITS.maxAgeMs
    const keep: Entry[] = []
    const dropped: string[] = []
    let total = 0
    for (const e of this.entries) {
      const s = size(e)
      if (keep.length < LIMITS.maxEntries && e.at >= cutoff && total + s <= LIMITS.totalChars) {
        keep.push(e)
        total += s
      } else dropped.push(e.id)
    }
    this.entries = keep
    return dropped
  }

  /** Storage pages, oldest page first, so new entries change only the last page or two. */
  pages(): Entry[][] {
    const pages: Entry[][] = []
    let cur: Entry[] = []
    let chars = 2
    for (const e of [...this.entries].reverse()) {
      const s = size(e) + 1
      if (cur.length && chars + s > LIMITS.pageChars) {
        pages.push(cur)
        cur = []
        chars = 2
      }
      cur.push(e)
      chars += s
    }
    if (cur.length) pages.push(cur)
    return pages
  }

  clear(): void {
    this.entries = []
  }
}
