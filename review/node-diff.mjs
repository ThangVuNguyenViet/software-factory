// The PR diff as units a graph node can claim, and the count of who claims what: code, no model call, never refuses.
//
//   parseDiff(text)            -> [{ path, oldPath, status, binary, hunks: [{ header, oldStart, oldCount, newStart, newCount, lines, span }] }]
//                                 from `git diff -M -U3` output (status A added, D deleted, M modified, R renamed).
//   unitsOf(files)             -> one unit per hunk, or one per file with no hunk (binary, pure rename, mode change):
//                                 [{ id, path, oldPath, status, kind: 'hunk' | 'file', why?, label, span, oldSpan, header, lines }]
//   parseNodeMap(text)         -> { node: [{ glob, from, to }] } from the lines of a ```nodes block (below)
//   claim(units, maps, isUi)   -> { byNode: { key: [unit id] }, other: [unit id], ui: [unit id], counts }
//   prDiff(gitDir, base, head) -> the `git diff` text of base..head
//
// The node map (system.md, a ```nodes fence right after the ```mermaid fence it names), one line per node:
//
//   ```nodes
//   pin: recsys.json
//   fetch: scripts/recsys.mjs:10-42, orca.yaml:7
//   gone: tenants/kfc/**
//   ```
//
// A path is a repository path or a glob (*, **, {a,b}); `:from-to` or `:line` limits it to the hunks whose changed lines overlap that
// range of the head's file (the base's, for a deleted file); no range claims every hunk of the file. Overlap between nodes is allowed.
// A hunk no node claims goes to "Other changes", so every non-UI hunk is reachable from a node. A UI hunk (ui/references.mjs uiGlob on
// the project's ship.json `ui`) is counted apart and never shown: the owner reviews UI through its screens.

import { execFileSync } from 'node:child_process'

import { globMatch } from '../ui/references.mjs'

const range = (start, count) => [start, start + Math.max(count, 1) - 1]

/** The files and hunks of a `git diff` (any -U), the changed lines' span on each side kept for claiming. */
export function parseDiff(text) {
  const files = []
  let file = null
  let hunk = null
  let oldAt = 0
  let newAt = 0
  for (const line of String(text).split('\n')) {
    let m
    if (line.startsWith('diff --git ')) {
      m = /^diff --git a\/(.*) b\/(.*)$/.exec(line)
      file = { path: m ? m[2] : line.slice(11), oldPath: m ? m[1] : null, status: 'M', binary: false, hunks: [] }
      files.push(file)
      hunk = null
      continue
    }
    if (!file) continue
    if (hunk) {
      const mark = line[0]
      if (mark === '+' || mark === '-' || mark === ' ' || mark === '\\') {
        if (mark === '\\') {
          hunk.lines.push(line)
          continue
        }
        hunk.lines.push(line)
        if (mark === '+') {
          hunk.span.new.push(newAt)
          newAt += 1
        } else if (mark === '-') {
          hunk.span.old.push(oldAt)
          // A deleted line sits before the head's line newAt.
          hunk.span.newAnchor.push(newAt)
          oldAt += 1
        } else {
          oldAt += 1
          newAt += 1
        }
        continue
      }
      hunk = null
    }
    if ((m = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$/.exec(line))) {
      const [oldStart, oldCount, newStart, newCount] = [+m[1], m[2] === undefined ? 1 : +m[2], +m[3], m[4] === undefined ? 1 : +m[4]]
      hunk = { header: line, context: m[5].trim(), oldStart, oldCount, newStart, newCount, lines: [], span: { old: [], new: [], newAnchor: [] } }
      file.hunks.push(hunk)
      oldAt = oldStart
      newAt = newStart
    } else if (line.startsWith('new file mode')) file.status = 'A'
    else if (line.startsWith('deleted file mode')) file.status = 'D'
    else if ((m = /^rename from (.*)$/.exec(line))) {
      file.oldPath = m[1]
      file.status = 'R'
    } else if ((m = /^rename to (.*)$/.exec(line))) file.path = m[1]
    else if (/^Binary files /.test(line) || line === 'GIT binary patch') file.binary = true
    else if ((m = /^--- a\/(.*)$/.exec(line))) file.oldPath = m[1]
    else if ((m = /^\+\+\+ b\/(.*)$/.exec(line))) file.path = m[1]
  }
  for (const f of files) if (f.status === 'D' && f.oldPath) f.path = f.oldPath
  return files
}

const spanOf = (numbers) => (numbers.length ? [Math.min(...numbers), Math.max(...numbers)] : null)

/** One unit per hunk, or one per file with no hunk; the ids are stable in diff order (u0, u1, ...). */
export function unitsOf(files) {
  const units = []
  for (const file of files) {
    const base = { path: file.path, oldPath: file.oldPath && file.oldPath !== file.path ? file.oldPath : null, status: file.status }
    if (!file.hunks.length) {
      const why = file.binary ? 'binary' : file.status === 'R' ? 'pure rename' : 'mode change only'
      units.push({ id: `u${units.length}`, ...base, kind: 'file', why, label: why, span: null, oldSpan: null, header: '', lines: [] })
      continue
    }
    for (const h of file.hunks) {
      const changedNew = spanOf(h.span.new)
      const anchor = spanOf(h.span.newAnchor)
      const span = changedNew && anchor ? [Math.min(changedNew[0], anchor[0]), Math.max(changedNew[1], anchor[1])] : changedNew ?? anchor ?? range(h.newStart, h.newCount)
      const oldSpan = spanOf(h.span.old) ?? range(h.oldStart, h.oldCount)
      const label = file.status === 'D' ? `lines ${oldSpan[0]}-${oldSpan[1]} (deleted)` : `lines ${span[0]}-${span[1]}`
      units.push({ id: `u${units.length}`, ...base, kind: 'hunk', label, span, oldSpan, header: h.header, lines: h.lines })
    }
  }
  return units
}

/** The claims of a ```nodes block: `node: path[:from[-to]], path, ...` per line; `#` starts a comment. */
export function parseNodeMap(text) {
  const map = {}
  for (const raw of String(text).split('\n')) {
    const line = raw.replace(/\s+#.*$/, '').trim()
    const m = /^([A-Za-z0-9_][\w-]*)\s*:\s*(.+)$/.exec(line)
    if (!m) continue
    const claims = (map[m[1]] ??= [])
    for (const part of m[2].split(',').map((p) => p.trim()).filter(Boolean)) {
      const r = /^(.*?):(\d+)(?:-(\d+))?$/.exec(part)
      claims.push(r ? { glob: r[1], from: +r[2], to: +(r[3] ?? r[2]) } : { glob: part, from: null, to: null })
    }
  }
  return map
}

const overlaps = (claim, span) => span && claim.from <= span[1] && span[0] <= claim.to

/** Whether one claim takes one unit: its path (or the old path of a rename) matches, and its range, if any, overlaps the hunk. */
export function claims(claim, unit) {
  const paths = [unit.path, unit.oldPath].filter(Boolean)
  if (!paths.some((p) => p === claim.glob || globMatch(p, claim.glob))) return false
  if (claim.from === null || unit.kind === 'file') return true
  return overlaps(claim, unit.status === 'D' ? unit.oldSpan : unit.span)
}

/**
 * Who claims each unit. `maps` is [{ key, claims }] (key names a node, e.g. `g0:pin`), `isUi(path)` says whether a file is UI.
 * A UI unit is counted apart and claimed by nobody; a non-UI unit nobody claims goes to `other`.
 */
export function claim(units, maps, isUi = () => false) {
  const byNode = Object.fromEntries(maps.map(({ key }) => [key, []]))
  const other = []
  const ui = []
  let claimed = 0
  for (const unit of units) {
    if (isUi(unit.path) || (unit.oldPath && isUi(unit.oldPath))) {
      ui.push(unit.id)
      continue
    }
    const takers = maps.filter(({ claims: list }) => list.some((c) => claims(c, unit)))
    for (const { key } of takers) byNode[key].push(unit.id)
    if (takers.length) claimed += 1
    else other.push(unit.id)
  }
  const nonUi = units.length - ui.length
  return { byNode, other, ui, counts: { total: units.length, nonUi, claimed, other: other.length, ui: ui.length } }
}

/** The diff of base..head in gitDir, renames found, three lines of context (the hunks a reader sees on GitHub). */
export function prDiff(gitDir, base, head) {
  return execFileSync('git', ['-c', 'core.quotepath=false', '-C', gitDir, 'diff', '-M', '-U3', '--no-color', '--no-ext-diff', `${base}..${head}`], { encoding: 'utf8', maxBuffer: 1 << 30 })
}
