// Pure parsing: turns what each agent reports about a tool call into stream entries.
// No Orca or Node imports here, so tests run it directly.

export type Kind = 'code' | 'docs' | 'image' | 'other'

export type Entry = {
  id: string
  at: number
  agent: string
  source: 'hook' | 'pi-session' | 'git' | 'watch'
  workspaceId: string | null
  workspacePath: string | null
  terminalId: string | null
  /** Path shown: relative to the workspace when inside it. */
  file: string
  /** Absolute path, for dedupe, images and Open diff. */
  absFile: string
  kind: Kind
  /** Unified diff for this one file (---/+++/@@ lines). Empty for images. */
  patch: string
  added: number
  removed: number
  /** Dedupe key: file plus changed lines. */
  key: string
  /** Machine the change was made on, when not this one (watcher entries from brother-vm). */
  host?: string
  /** Under a scratch folder (~/tmp): behind the panel's Scratch filter. */
  scratch?: boolean
  /** No agent session was working in that folder when the file changed: behind the Unattributed filter. */
  unattributed?: boolean
  /** The Pi session that made an edit the Pi extension recorded. */
  session?: string
  /** Watcher entries: what happened to the file. */
  op?: 'add' | 'edit' | 'delete'
  truncated?: boolean
  redacted?: boolean
  /** An image the agent viewed; its pixels are served by stream.image, its thumbnail stored apart. */
  hasImage?: boolean
  thumb?: boolean
}

const CODE = new Set(
  'ts tsx js jsx mjs cjs mts cts py rb go rs java kt kts swift dart c h cc cpp hpp cs php scala sh bash zsh fish sql vue svelte astro css scss sass less lua ex exs erl hs ml clj r jl zig nim tf proto graphql gql'.split(' ')
)
const DOCS = new Set('md mdx markdown txt rst adoc org tex'.split(' '))
const IMAGES = new Set('png jpg jpeg gif webp svg bmp avif ico'.split(' '))

export function kindOf(file: string): Kind {
  const ext = file.toLowerCase().split('/').pop()?.split('.').pop() ?? ''
  if (CODE.has(ext)) return 'code'
  if (DOCS.has(ext)) return 'docs'
  if (IMAGES.has(ext)) return 'image'
  return 'other'
}

export function countLines(patch: string): { added: number; removed: number } {
  let added = 0
  let removed = 0
  for (const line of patch.split('\n')) {
    if (line.startsWith('+++') || line.startsWith('---')) continue
    if (line.startsWith('+')) added++
    else if (line.startsWith('-')) removed++
  }
  return { added, removed }
}

function header(file: string, isNew = false): string {
  return `${isNew ? '--- /dev/null' : `--- a/${file}`}\n+++ b/${file}\n`
}

/** Line diff of two snippets (LCS), as one hunk starting at `start` (1-based). */
export function snippetPatch(file: string, oldText: string, newText: string, start = 1): string {
  const a = oldText === '' ? [] : oldText.replace(/\n$/, '').split('\n')
  const b = newText === '' ? [] : newText.replace(/\n$/, '').split('\n')
  // LCS table; snippets are small, cap the work for huge ones.
  if (a.length * b.length > 4_000_000) {
    const body = a.map((l) => '-' + l).concat(b.map((l) => '+' + l))
    return header(file, a.length === 0) + `@@ -${a.length ? start : 0},${a.length} +${start},${b.length} @@\n` + body.join('\n') + '\n'
  }
  const dp: number[][] = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1])
  const out: string[] = []
  let i = 0
  let j = 0
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      out.push(' ' + a[i]); i++; j++
    } else if (i < a.length && (j >= b.length || dp[i + 1][j] >= dp[i][j + 1])) {
      out.push('-' + a[i]); i++
    } else {
      out.push('+' + b[j]); j++
    }
  }
  return header(file, a.length === 0) + `@@ -${a.length ? start : 0},${a.length} +${start},${b.length} @@\n` + out.join('\n') + '\n'
}

/** Claude Code's structuredPatch hunks to unified diff text. */
export function structuredToPatch(
  file: string,
  hunks: { oldStart: number; oldLines: number; newStart: number; newLines: number; lines: string[] }[],
  isNew = false
): string {
  return (
    header(file, isNew) +
    hunks.map((h) => `@@ -${h.oldStart},${h.oldLines} +${h.newStart},${h.newLines} @@\n${h.lines.join('\n')}\n`).join('')
  )
}

/** Codex apply_patch text ("*** Begin Patch") to one unified diff per file. */
export function codexPatchFiles(text: string): { file: string; patch: string; isNew: boolean }[] {
  const files: { file: string; patch: string; isNew: boolean }[] = []
  let cur: { file: string; lines: string[]; isNew: boolean; deleted: boolean } | null = null
  const flush = () => {
    if (!cur) return
    const body: string[] = []
    let hunk: string[] = []
    const emit = () => {
      if (!hunk.length) return
      const o = hunk.filter((l) => !l.startsWith('+')).length
      const n = hunk.filter((l) => !l.startsWith('-')).length
      body.push(`@@ -${o ? 1 : 0},${o} +${n ? 1 : 0},${n} @@`, ...hunk)
      hunk = []
    }
    for (const l of cur.lines) {
      if (l.startsWith('@@')) emit()
      else if (l === '*** End of File') continue
      else hunk.push(cur.isNew && !l.startsWith('+') ? '+' + l : l === '' ? ' ' : l)
    }
    emit()
    files.push({ file: cur.file, patch: header(cur.file, cur.isNew) + body.join('\n') + '\n', isNew: cur.isNew })
    cur = null
  }
  for (const line of text.split('\n')) {
    const m = /^\*\*\* (Update|Add|Delete) File: (.+)$/.exec(line)
    if (m) {
      flush()
      cur = { file: m[2].trim(), lines: [], isNew: m[1] === 'Add', deleted: m[1] === 'Delete' }
      continue
    }
    if (line.startsWith('*** Move to:') || line === '*** Begin Patch' || line === '*** End Patch') continue
    cur?.lines.push(line)
  }
  flush()
  return files
}

export type Draft = { file: string; kind: Kind; patch: string; image?: string }

function draft(file: string, patch: string, image?: string): Draft {
  return { file, kind: image ? 'image' : kindOf(file), patch, ...(image ? { image } : {}) }
}

function rec(v: unknown): Record<string, unknown> {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : {}
}
const str = (v: unknown): string => (typeof v === 'string' ? v : '')

/**
 * An `agent.tool.after` hook payload (Claude Code, Codex, Copilot, ...) to drafts.
 * `readFile` gives an image file's data URL when the output did not carry it.
 */
export function draftsFromHook(tool: string, input: unknown, output: unknown): Draft[] {
  const i = rec(input)
  const o = rec(output)
  const t = tool.toLowerCase()
  // Claude Code Edit / MultiEdit / Write: output has structuredPatch.
  if (t === 'edit' || t === 'multiedit' || t === 'write') {
    const file = str(i.file_path) || str(o.filePath)
    if (!file) return []
    const sp = o.structuredPatch
    if (Array.isArray(sp) && sp.length) return [draft(file, structuredToPatch(file, sp as never, o.type === 'create'))]
    if (t === 'write') return [draft(file, snippetPatch(file, str(o.originalFile), str(i.content)))]
    if (t === 'edit') return [draft(file, snippetPatch(file, str(i.old_string), str(i.new_string)))]
    const edits = Array.isArray(i.edits) ? i.edits : []
    return edits.map((e) => draft(file, snippetPatch(file, str(rec(e).old_string), str(rec(e).new_string))))
  }
  // Codex apply_patch: the patch is the input.
  if (t === 'apply_patch') {
    const text = str(i.command) || str(i.patch) || str(i.input) || (typeof input === 'string' ? input : '')
    return codexPatchFiles(text).map((f) => draft(f.file, f.patch))
  }
  // Images the agent viewed.
  if (t === 'read' || t === 'view_image') {
    const file = str(i.file_path) || str(i.path)
    if (kindOf(file) !== 'image') return []
    const fileOut = rec(o.file)
    if (str(fileOut.base64)) return [draft(file, '', `data:${str(fileOut.type) || 'image/png'};base64,${str(fileOut.base64)}`)]
    if (Array.isArray(output)) {
      const url = str(rec(output.find((p) => str(rec(p).image_url).startsWith('data:'))).image_url)
      if (url) return [draft(file, '', url.replace('data:application/octet-stream', `data:${mimeOf(file)}`))]
    }
    return [draft(file, '', 'file:')] // worker fills it from disk
  }
  return []
}

export function mimeOf(file: string): string {
  const ext = file.toLowerCase().split('.').pop() ?? ''
  return ext === 'svg' ? 'image/svg+xml' : ext === 'jpg' ? 'image/jpeg' : `image/${ext}`
}

/** One Pi session JSONL line; keeps calls until their results arrive. */
export class PiSessionReader {
  private calls = new Map<string, { name: string; args: Record<string, unknown> }>()
  cwd: string | null = null
  /** Time (ms) the last line read was written, or null when it carried none. */
  ts: number | null = null

  line(text: string): Draft[] {
    let d: Record<string, unknown>
    try {
      d = JSON.parse(text)
    } catch {
      return []
    }
    const stamp = typeof rec(d.message).timestamp === 'number' ? (rec(d.message).timestamp as number) : Date.parse(str(d.timestamp))
    this.ts = Number.isFinite(stamp) ? stamp : null
    if (d.type === 'session') this.cwd = str(d.cwd) || null
    if (d.type !== 'message') return []
    const m = rec(d.message)
    if (m.role === 'assistant' && Array.isArray(m.content)) {
      for (const c of m.content) {
        const call = rec(c)
        if (call.type === 'toolCall') this.calls.set(str(call.id), { name: str(call.name), args: rec(call.arguments) })
      }
      return []
    }
    if (m.role !== 'toolResult' || m.isError) return []
    const call = this.calls.get(str(m.toolCallId))
    this.calls.delete(str(m.toolCallId))
    const name = str(m.toolName) || call?.name || ''
    const args = call?.args ?? {}
    const file = str(args.path) || str(args.file_path)
    const details = rec(m.details)
    if (name === 'edit' && file) {
      const patch = str(details.patch)
      if (patch) return [draft(file, patch.replace(/^--- (.*)\n\+\+\+ (.*)\n/, `--- a/${file}\n+++ b/${file}\n`))]
      const edits = Array.isArray(args.edits) ? args.edits : [{ oldText: args.oldText, newText: args.newText }]
      return edits.map((e) => draft(file, snippetPatch(file, str(rec(e).oldText), str(rec(e).newText))))
    }
    if (name === 'write' && file) {
      const patch = str(details.patch)
      return [draft(file, patch || snippetPatch(file, '', str(args.content)))]
    }
    if (name === 'read' && file && Array.isArray(m.content)) {
      const img = m.content.map(rec).find((c) => c.type === 'image')
      if (img) return [draft(file, '', `data:${str(img.mimeType) || mimeOf(file)};base64,${str(img.data)}`)]
    }
    return []
  }
}

/** The +/- lines of a unified diff (headers left out), signs kept. */
export function changedLines(patch: string): string[] {
  return patch.split('\n').filter((l) => (l.startsWith('+') || l.startsWith('-')) && !l.startsWith('+++') && !l.startsWith('---'))
}

/** Splits `git diff` output into one patch per file. */
export function splitGitDiff(text: string): { file: string; patch: string }[] {
  const out: { file: string; patch: string }[] = []
  for (const chunk of text.split(/^(?=diff --git )/m)) {
    if (!chunk.startsWith('diff --git ')) continue
    const m = /^\+\+\+ b\/(.+)$/m.exec(chunk) ?? /^diff --git a\/.+ b\/(.+)$/m.exec(chunk)
    if (m) out.push({ file: m[1], patch: chunk })
  }
  return out
}

/** Path part of an Orca worktree id (`<repoId>::<path>`), else null. */
export function workspacePathOf(id: string | null | undefined): string | null {
  if (!id) return null
  const at = id.indexOf('::')
  return at >= 0 ? id.slice(at + 2) : null
}

/** Pi's session folder name for a working directory. */
export function piSessionDirName(cwd: string): string {
  return '--' + cwd.replace(/^\//, '').replace(/[/\\:]/g, '-') + '--'
}

/** Rewrites a single-file patch's ---/+++ lines to name `file`, keeping /dev/null. */
export function retitle(patch: string, file: string): string {
  return patch
    .replace(/^--- (?!\/dev\/null).*$/m, `--- a/${file}`)
    .replace(/^\+\+\+ (?!\/dev\/null).*$/m, `+++ b/${file}`)
}
