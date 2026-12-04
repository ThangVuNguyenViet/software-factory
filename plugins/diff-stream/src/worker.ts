// Diff Stream worker: gathers every agent's file changes and viewed images across workspaces.
// Sources, per agent:
//  - agent.tool.after hook (Claude Code, Codex, Copilot, ...): edit/write/apply_patch/read input+output.
//  - Pi: Orca's Pi extension posts no tool events a plugin hears, so the worker tails the Pi
//    session file of each workspace (named by agent.status.changed, or found at start).
//  - Every agent: `git diff` of the workspace when a turn ends, for what the tools above never see
//    (sed, heredocs, scripts, git apply, codemode); a file already shown for the turn is not shown again.
//  - At start, the last 24 hours of Pi session files are read from the beginning.
// Scope: only a dedicated workspace counts, a git worktree Orca made for a repo (workspace.list kind
// "worktree" whose .git is a file: a linked worktree, not the repo's own checkout). The home folder
// context, bot homes, other folder contexts (so ~/tmp, ~/.orca/bots) and any file whose real path leaves
// its workspace are ignored by every source, the backfill and the git fallback.
// One explicit exception, EXTRA_ROOTS below: GOD's own folder, a plain folder (no git) that workers edit.
// Safety: secret files are never read or shown, secret-looking values are redacted, and the
// worker opens no file outside a local Orca workspace except Pi's own session files.
import type { OrcaWorkerApi } from 'orca/worker'
import { execFile, spawn } from 'node:child_process'
import {
  closeSync,
  existsSync,
  openSync,
  readFileSync,
  readSync,
  readdirSync,
  realpathSync,
  statSync,
  watch,
  type FSWatcher
} from 'node:fs'
import { homedir } from 'node:os'
import { basename, dirname, isAbsolute, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  type Draft,
  type Entry,
  PiSessionReader,
  changedLines,
  countLines,
  draftsFromHook,
  kindOf,
  mimeOf,
  piSessionDirName,
  retitle,
  snippetPatch,
  splitGitDiff,
  workspacePathOf
} from './lib.ts'
import { isSecretPath, redactText } from './secrets.ts'
import { LIMITS, Stream, capPatch, changeKey, hashText } from './store.ts'
import { type PiEdit, tailEditLog } from './edit-log.ts'
import { type WatchChange, type WatchRoot, defaultRoots, startWatcher } from './watch.ts'

const ORCA_BIN = process.env.ORCA_CLI_BIN_DIR
  ? join(process.env.ORCA_CLI_BIN_DIR, 'orca')
  : '/Applications/Orca.app/Contents/Resources/bin/orca'
/** Tests point this at a temporary folder. */
const PI_SESSIONS = process.env.DIFF_STREAM_PI_SESSIONS ?? join(homedir(), '.pi', 'agent', 'sessions')
/**
 * The only places outside dedicated worktrees that show: plain folders named here (real path checked, so a
 * symlink out is ignored). Tests point DIFF_STREAM_EXTRA_ROOTS (":"-separated) at temporary folders.
 */
const EXTRA_ROOTS = (process.env.DIFF_STREAM_EXTRA_ROOTS ?? join(homedir(), '.orca', 'bots', 'god')).split(':').filter(Boolean)
/** Inside an extra root these are never shown: runtime state, specs, dated backups, dependencies, logs. */
const EXTRA_SKIP = [/^(state|\.router-state|specs|node_modules)(\/|$)/, /(^|\/)node_modules(\/|$)/, /(^|\/)[^/]*\.pre-[^/]*-2026[^/]*$/, /\.log$/]
/**
 * The file watcher (see watch.ts): on this machine, and on each remote machine over ssh. DIFF_STREAM_WATCH=0
 * turns it off; tests point the other variables at temporary folders and a stand-in for ssh.
 */
const WATCH_ON = process.env.DIFF_STREAM_WATCH !== '0'
const WATCH_ROOTS: WatchRoot[] = process.env.DIFF_STREAM_WATCH_ROOTS
  ? process.env.DIFF_STREAM_WATCH_ROOTS.split(':').filter(Boolean).map((path) => ({ path, scratch: basename(path) === 'tmp' }))
  : defaultRoots(homedir())
const WATCH_STATE = process.env.DIFF_STREAM_STATE_DIR ?? join(homedir(), '.diff-stream', 'state')
const REMOTES = (process.env.DIFF_STREAM_REMOTES ?? 'brother-vm').split(',').map((h) => h.trim()).filter(Boolean)
const SSH = process.env.DIFF_STREAM_SSH ?? 'ssh'
/** A file change waits this long for the tool hook or Pi session entry that explains it, which wins over the watcher. */
const WATCH_HOLD_MS = Number(process.env.DIFF_STREAM_WATCH_HOLD_MS ?? 4000)
/** An agent that just finished its turn still owns the changes its last commands made. */
const ATTRIBUTION_GRACE_MS = 15_000
const REMOTE_FILES = ['watch.ts', 'watch-cli.ts', 'edit-log.ts', 'secrets.ts', 'lib.ts']
/** Written by the Pi extension hooks/pi/diff-stream-edits.ts on each machine. */
const EDIT_LOG = process.env.DIFF_STREAM_EDIT_LOG ?? join(homedir(), '.pi', 'agent', 'diff-stream', 'edits.jsonl')
const MAX_TAILS = 64
const TAIL_IDLE_MS = 30 * 60 * 1000
const STARTUP_SCAN_MS = 6 * 60 * 60 * 1000
/** Pi sessions touched within this are read from their beginning at start. */
const BACKFILL_MS = 24 * 60 * 60 * 1000
const BACKFILL_CHUNK = 8 * 1024 * 1024
/** One stream.list answer, under Orca's 1 MiB limit. */
const LIST_CHARS = 700_000
const RESUME_LOOKBACK = 256 * 1024
const MAX_GIT_FILES = 50
const GIT_EXCLUDES = ['.env', '.env.*', '*.pem', '*.key', '*.p12', '*.pfx', 'id_rsa*', 'id_ed25519*', '*secret*', '.npmrc', '.netrc'].map(
  (g) => `:(exclude,glob)**/${g}`
)

type StatusEvent = {
  workspaceId: string | null
  workspaceListId?: string
  paneKey: string
  terminalId?: string
  title?: string
  state: 'working' | 'blocked' | 'waiting' | 'done'
  sessionId?: string
}
type Tail = {
  file: string
  offset: number
  reader: PiSessionReader
  watcher?: FSWatcher
  wsPath: string | null
  workspaceId: string | null
  terminalId: string | null
  touched: number
  /** Reading this session's history (see backfillFile), when it has not been read yet. */
  backfill?: Promise<void>
}

/** A linked git worktree has a `.git` file; a repo's own checkout has a `.git` folder. */
function isLinkedWorktree(path: string): boolean {
  try {
    return statSync(join(path, '.git')).isFile()
  } catch {
    return false
  }
}

/** The real path of `p` even when it does not exist yet: the nearest existing parent's real path plus the rest. */
function realPath(p: string): string {
  const abs = resolve(p)
  for (let head = abs; ; ) {
    try {
      return join(realpathSync(head), relative(head, abs))
    } catch {
      const up = dirname(head)
      if (up === head) return abs
      head = up
    }
  }
}

function realOrSelf(p: string): string {
  try {
    return realpathSync(p)
  } catch {
    return resolve(p)
  }
}

export default function activate(orca: OrcaWorkerApi): void {
  const log = (m: string) => orca.log(m)
  const run = (cmd: string, args: string[], cwd?: string, maxBuffer = 16 * 1024 * 1024): Promise<string> =>
    new Promise((done) => {
      execFile(cmd, args, { cwd, timeout: 20_000, maxBuffer }, (err, out, errOut) => {
        if (err) log(`${cmd} ${args.slice(0, 3).join(' ')} failed: ${String(errOut || err.message).slice(0, 300)}`)
        done(err ? '' : String(out))
      })
    })

  const stream = new Stream()
  let seq = 0
  let lastReadAt = 0
  let disposed = false
  const timers = new Set<ReturnType<typeof setTimeout> | ReturnType<typeof setInterval>>()
  const images = new Map<string, string>() // entry id -> data URL, newest last (in memory only)
  const thumbs = new Set<string>() // ids with a stored thumbnail

  // ---- workspaces: the only places files are read from ----
  type Scope = { id: string; path: string; real: string; extra?: boolean }
  let workspaces: Scope[] = []
  let workspacesAt = 0
  let workspacesKnown = false // workspace.list answered at least once
  let lastScopeCount = -1
  async function refreshWorkspaces(force = false): Promise<void> {
    if (!force && Date.now() - workspacesAt < 10_000) return
    workspacesAt = Date.now()
    try {
      const res = (await orca.host.call('workspace.list', {})) as { workspaces: { id: string; kind?: string; path: string; hostId: string | null }[] }
      const all = res.workspaces.filter((w) => (w.hostId === 'local' || w.hostId === null) && isAbsolute(w.path) && !w.path.startsWith('\\\\'))
      workspaces = all
        .filter((w) => w.kind === 'worktree' && isLinkedWorktree(w.path))
        .map((w): Scope => ({ id: w.id, path: resolve(w.path), real: realOrSelf(w.path) }))
      for (const root of EXTRA_ROOTS) {
        if (existsSync(root) && !workspaces.some((w) => w.path === resolve(root))) workspaces.push({ id: `root:${root}`, path: resolve(root), real: realOrSelf(root), extra: true })
      }
      workspaces.sort((a, b) => b.path.length - a.path.length)
      workspacesKnown = true
      if (workspaces.length !== lastScopeCount) {
        lastScopeCount = workspaces.length
        log(`scope: ${workspaces.length} dedicated workspaces of ${all.length} local ones (${all.filter((w) => w.kind === 'folder').length} folders ignored)`)
      }
    } catch (err) {
      log(`workspace.list failed: ${(err as Error).message}`)
    }
  }
  /**
   * True when the file's real path (symlinks followed) lies inside the workspace's real path and, in an
   * extra root, is not one of its skipped files.
   */
  function insideReal(abs: string, ws: { real: string; extra?: boolean }): boolean {
    const r = realPath(abs)
    if (r === ws.real) return !ws.extra
    if (!r.startsWith(ws.real + '/')) return false
    return !ws.extra || !EXTRA_SKIP.some((re) => re.test(r.slice(ws.real.length + 1)))
  }
  /** The workspace that holds this absolute path (deepest first), or null. */
  function workspaceOf(abs: string): Scope | null {
    const p = resolve(abs)
    const r = realOrSelf(abs)
    return workspaces.find((w) => p === w.path || p.startsWith(w.path + '/') || r === w.real || r.startsWith(w.real + '/')) ?? null
  }

  // ---- storage: pages of entries, thumbnails apart, offsets and git baselines ----
  const written = new Map<string, string>()
  let saveTimer: ReturnType<typeof setTimeout> | undefined
  let saving: Promise<void> = Promise.resolve()
  async function put(key: string, value: unknown): Promise<void> {
    const json = JSON.stringify(value)
    if (written.get(key) === json) return
    written.set(key, json)
    await orca.storage.set(key, value as never)
  }
  async function drop(key: string): Promise<void> {
    written.delete(key)
    await orca.storage.delete(key)
  }
  async function saveNow(): Promise<void> {
    const pages = stream.pages()
    const keys = new Set(await orca.storage.keys())
    for (let i = 0; i < pages.length; i++) await put(`page:${i}`, pages[i])
    for (const k of keys) {
      if (k.startsWith('page:') && Number(k.slice(5)) >= pages.length) await drop(k)
      if (k.startsWith('thumb:') && !stream.entries.some((e) => e.id === k.slice(6))) {
        await drop(k)
        thumbs.delete(k.slice(6))
      }
    }
    await put('meta', { pages: pages.length, lastReadAt, version: 2, roots: rootsKey, ...(scoped ? { scope: SCOPE_VERSION } : {}) })
    await put('pi:offsets', Object.fromEntries([...offsets].filter(([, v]) => Date.now() - v.at < LIMITS.maxAgeMs)))
    await put('pi:backfilled', Object.fromEntries([...backfilled].filter(([, at]) => Date.now() - at < LIMITS.maxAgeMs)))
  }
  function save(): void {
    clearTimeout(saveTimer)
    if (disposed) return
    saveTimer = setTimeout(() => {
      saving = saving.then(saveNow).catch((err) => log(`save failed: ${(err as Error).message}`))
    }, 300)
    timers.add(saveTimer)
  }

  const SCOPE_VERSION = 1
  /** The extra roots the backfill marker was made for; a different set reads the 24 h history again, once. */
  const rootsKey = EXTRA_ROOTS.map((r) => realOrSelf(r)).sort().join(':')
  let scoped = false
  const offsets = new Map<string, { offset: number; at: number }>()
  const backfilled = new Map<string, number>() // session file -> when its history was read
  const loaded = (async () => {
    const keys = await orca.storage.keys()
    if (keys.includes('entries')) await orca.storage.delete('entries') // the prototype's single key
    const pageKeys = keys.filter((k) => k.startsWith('page:')).sort((a, b) => Number(a.slice(5)) - Number(b.slice(5)))
    const pages: unknown[] = []
    for (const k of pageKeys) {
      const v = await orca.storage.get(k)
      written.set(k, JSON.stringify(v))
      pages.push(v)
    }
    stream.load(pages)
    for (const k of keys) if (k.startsWith('thumb:')) thumbs.add(k.slice(6))
    const meta = (await orca.storage.get('meta')) as { lastReadAt?: number; scope?: number; roots?: string } | null
    lastReadAt = meta?.lastReadAt ?? 0
    scoped = meta?.scope === SCOPE_VERSION
    const off = (await orca.storage.get('pi:offsets')) as Record<string, { offset: number; at: number }> | null
    for (const [f, v] of Object.entries(off ?? {})) if (v && typeof v.offset === 'number') offsets.set(f, v)
    const done = (await orca.storage.get('pi:backfilled')) as Record<string, number> | null
    // A marker made before these roots (or for other ones) does not cover them: read the history again once;
    // the stream's own dedupe (same change, same time) keeps what is already shown from repeating.
    if ((meta?.roots ?? '') === rootsKey) {
      for (const [f, at] of Object.entries(done ?? {})) if (typeof at === 'number') backfilled.set(f, at)
    } else if (done && Object.keys(done).length) {
      log('backfill: roots changed, reading the last 24 h again once')
    }
    await refreshWorkspaces(true)
    // Once: entries stored before the dedicated-workspace rule that do not qualify are dropped.
    if (!scoped && workspacesKnown) {
      const before = stream.entries.length
      stream.entries = stream.entries.filter((e) => {
        if (e.source === 'watch') return !isSecretPath(e.absFile)
        const ws = workspaceOf(e.absFile)
        return !isSecretPath(e.absFile) && ws !== null && insideReal(e.absFile, ws)
      })
      scoped = true
      log(`scope: dropped ${before - stream.entries.length} of ${before} stored entries outside dedicated workspaces`)
      save()
    }
  })().catch((err) => log(`load failed: ${(err as Error).message}`))

  // ---- posting to open panels, batched (Orca allows 200 posts per 10 s, 256 KiB each) ----
  let outbox: Entry[] = []
  let postTimer: ReturnType<typeof setTimeout> | undefined
  function post(e: Entry): void {
    outbox.push(e)
    if (postTimer) return
    postTimer = setTimeout(() => {
      postTimer = undefined
      let batch: Entry[] = []
      let chars = 0
      const flush = () => {
        if (batch.length) orca.panels.post('stream.entries', { entries: batch } as never)
        batch = []
        chars = 0
      }
      for (const x of outbox) {
        const s = JSON.stringify(x).length
        if (chars + s > 200_000) flush()
        batch.push(x)
        chars += s
      }
      flush()
      outbox = []
    }, 250)
    timers.add(postTimer)
  }

  // ---- adding entries ----
  function add(
    base: { agent: string; source: Entry['source']; workspaceId: string | null; terminalId: string | null; at?: number },
    drafts: Draft[],
    cwd?: string | null
  ): number {
    let n = 0
    const { at: when, ...who } = base
    for (const d of drafts) {
      const abs = resolve(isAbsolute(d.file) ? d.file : join(cwd ?? workspacePathOf(base.workspaceId) ?? '/', d.file))
      if (isSecretPath(abs)) continue
      const ws = workspaceOf(abs) ?? (workspacePathOf(base.workspaceId) ? workspaceOf(workspacePathOf(base.workspaceId)!) : null)
      if (!ws || !insideReal(abs, ws)) continue
      const shown = relative(ws.path, abs) || abs
      const isImage = d.image !== undefined
      let patch = ''
      let truncated = false
      let redacted = false
      if (!isImage) {
        const capped = capPatch(retitle(d.patch, shown))
        const clean = redactText(capped.patch)
        patch = clean.text
        truncated = capped.truncated
        redacted = clean.redacted
      }
      const at = when ?? Date.now()
      const entry: Entry = {
        ...who,
        id: `${Date.now().toString(36)}-${(seq++).toString(36)}-${hashText(abs).slice(0, 4)}`,
        at,
        workspacePath: ws.path,
        file: shown,
        absFile: abs,
        kind: isImage ? 'image' : d.kind,
        patch,
        ...countLines(patch),
        key: changeKey(abs, isImage ? '' : redactText(d.patch).text, isImage),
        ...(truncated ? { truncated } : {}),
        ...(redacted ? { redacted } : {}),
        ...(isImage ? { hasImage: true } : {})
      }
      if (!stream.add(entry)) continue
      const replaced = stream.replaced
      if (isImage && d.image && d.image.startsWith('data:') && (d.image.length * 3) / 4 <= LIMITS.imageMaxBytes) {
        images.set(entry.id, d.image)
        while (images.size > 12) images.delete(images.keys().next().value as string)
      }
      post(replaced ? ({ ...entry, replaces: replaced } as Entry) : entry)
      n++
    }
    if (n) save()
    return n
  }

  // ---- 1. hooked agents ----
  orca.hooks.on('agent.tool.after', async (e) => {
    await loaded
    await refreshWorkspaces()
    add(
      { agent: e.agent, source: 'hook', workspaceId: e.workspaceId, terminalId: e.terminalId ?? null },
      draftsFromHook(e.tool, e.input, e.output)
    )
  })

  // ---- 2. Pi session files ----
  const tails = new Map<string, Tail>()
  const sessionsRoot = realOrSelf(PI_SESSIONS)

  function findPiSession(sessionId: string, wsPath: string | null): string | null {
    if (sessionId.endsWith('.jsonl')) {
      const real = realOrSelf(sessionId)
      return real.startsWith(sessionsRoot + '/') && existsSync(real) ? real : null
    }
    if (!/^[0-9a-f-]{20,}$/i.test(sessionId)) return null
    const dirs = wsPath ? [join(PI_SESSIONS, piSessionDirName(wsPath))] : []
    for (const w of workspaces) dirs.push(join(PI_SESSIONS, piSessionDirName(w.path)))
    for (const dir of new Set(dirs)) {
      try {
        const hit = readdirSync(dir).find((f) => f.endsWith(`_${sessionId}.jsonl`))
        if (hit) return realOrSelf(join(dir, hit))
      } catch {}
    }
    return null
  }

  function readChunk(file: string, from: number, to: number): string {
    const fd = openSync(file, 'r')
    try {
      const buf = Buffer.alloc(Math.max(0, to - from))
      readSync(fd, buf, 0, buf.length, from)
      return buf.toString('utf8')
    } finally {
      closeSync(fd)
    }
  }

  function readTail(t: Tail): void {
    let size = 0
    try {
      size = statSync(t.file).size
    } catch {
      return
    }
    if (size < t.offset) t.offset = 0 // file was replaced
    if (size === t.offset) return
    const text = readChunk(t.file, t.offset, Math.min(size, t.offset + 8 * 1024 * 1024))
    const end = text.lastIndexOf('\n')
    if (end < 0) return
    t.offset += Buffer.byteLength(text.slice(0, end + 1))
    t.touched = Date.now()
    offsets.set(t.file, { offset: t.offset, at: Date.now() })
    for (const line of text.slice(0, end).split('\n')) {
      if (!line) continue
      add({ agent: 'pi', source: 'pi-session', workspaceId: t.workspaceId, terminalId: t.terminalId }, t.reader.line(line), t.reader.cwd ?? t.wsPath)
    }
    save()
    if (size > t.offset + 1) setTimeout(() => readTail(t), 0) // more than 8 MiB was waiting
  }

  /** Where the last whole line of a file ends, so a new tail never starts in the middle of one. */
  function lineStart(file: string, size: number): number {
    const from = Math.max(0, size - 64 * 1024)
    const buf = Buffer.from(readChunk(file, from, size), 'utf8')
    const nl = buf.lastIndexOf(10)
    if (nl >= 0) return size - (buf.length - 1 - nl)
    return from === 0 ? 0 : size
  }

  /**
   * Reads a Pi session from its beginning up to `end` (where the live tail starts) and adds what
   * happened in the last 24 hours, each at the time Pi wrote it. Runs once per file (remembered in
   * storage); the same change seen twice is kept once by the stream's own dedupe.
   */
  const backfilling = new Set<string>()
  async function backfillFile(file: string, end: number, wsPath: string | null, workspaceId: string | null, terminalId: string | null): Promise<void> {
    if (backfilled.has(file) || backfilling.has(file) || end <= 0) return
    backfilling.add(file)
    try {
      const reader = new PiSessionReader()
      const since = Date.now() - BACKFILL_MS
      let pos = 0
      let span = BACKFILL_CHUNK
      let n = 0
      while (pos < end && !disposed) {
        const text = readChunk(file, pos, Math.min(end, pos + span))
        const last = text.lastIndexOf('\n')
        if (last < 0) {
          if (pos + span >= end) break
          span *= 2 // one line longer than the chunk
          continue
        }
        span = BACKFILL_CHUNK
        pos += Buffer.byteLength(text.slice(0, last + 1))
        for (const line of text.slice(0, last).split('\n')) {
          if (!line) continue
          const drafts = reader.line(line)
          if (!drafts.length || reader.ts === null || reader.ts < since || reader.ts > Date.now()) continue
          n += add({ agent: 'pi', source: 'pi-session', workspaceId, terminalId, at: reader.ts }, drafts, reader.cwd ?? wsPath)
        }
        await new Promise((r) => setTimeout(r, 0)) // let the worker answer its panels meanwhile
      }
      if (!disposed) {
        backfilled.set(file, Date.now())
        if (n) log(`backfill ${file.split('/').pop()}: ${n} entries`)
        save()
      }
    } catch (err) {
      log(`backfill ${file} failed: ${(err as Error).message}`)
    } finally {
      backfilling.delete(file)
    }
  }

  function openTail(file: string, wsPath: string | null, workspaceId: string | null, terminalId: string | null): Tail {
    let t = tails.get(file)
    if (t) {
      if (terminalId) t.terminalId = terminalId
      if (workspaceId) t.workspaceId = workspaceId
      return t
    }
    if (tails.size >= MAX_TAILS) {
      const oldest = [...tails.values()].sort((a, b) => a.touched - b.touched)[0]
      oldest.watcher?.close()
      tails.delete(oldest.file)
    }
    const size = statSync(file).size
    const known = offsets.get(file)?.offset
    const start = known !== undefined && known <= size ? known : lineStart(file, size) // live tail: from here on
    t = { file, offset: start, reader: new PiSessionReader(), wsPath, workspaceId, terminalId, touched: Date.now() }
    // Learn the calls made before `start` so their results, read after it, keep their arguments.
    const back = readChunk(file, Math.max(0, start - RESUME_LOOKBACK), start)
    for (const line of back.split('\n').slice(start > RESUME_LOOKBACK ? 1 : 0)) if (line) t.reader.line(line)
    offsets.set(file, { offset: start, at: Date.now() })
    const tail = t
    if (!backfilled.has(file)) {
      try {
        if (Date.now() - statSync(file).mtimeMs <= BACKFILL_MS) t.backfill = backfillFile(file, start, wsPath, workspaceId, terminalId)
      } catch {}
    }
    try {
      t.watcher = watch(file, () => readTail(tail))
    } catch {}
    tails.set(file, t)
    return t
  }

  function tailPi(e: StatusEvent): boolean {
    if (!e.sessionId) return false
    const wsPath = workspacePathOf(e.workspaceId)
    const file = findPiSession(e.sessionId, wsPath)
    if (!file) return false
    readTail(openTail(file, wsPath, e.workspaceId, e.terminalId ?? null))
    return true
  }

  /**
   * At start: tail the Pi sessions of local workspaces touched in the last 6 hours, and read the
   * history of every session touched in the last 24 hours (openTail starts that for a tail).
   */
  async function startupScan(): Promise<void> {
    await loaded
    const now = Date.now()
    log(`startup: ${workspaces.length} local workspaces, ${stream.entries.length} stored entries`)
    const work: Promise<void>[] = []
    for (const w of workspaces) {
      const dir = join(PI_SESSIONS, piSessionDirName(w.path))
      let files: string[] = []
      try {
        files = readdirSync(dir).filter((f) => f.endsWith('.jsonl'))
      } catch {
        continue
      }
      for (const f of files) {
        const full = realOrSelf(join(dir, f))
        try {
          const st = statSync(full)
          const age = now - st.mtimeMs
          if (age > BACKFILL_MS) continue
          if (age <= STARTUP_SCAN_MS) {
            const t = openTail(full, w.path, null, null)
            readTail(t)
            if (t.backfill) work.push(t.backfill)
          } else {
            // Too old to follow live: history only; a tail opened later starts where this ends.
            const end = offsets.get(full)?.offset ?? lineStart(full, st.size)
            if (!offsets.has(full)) offsets.set(full, { offset: end, at: Date.now() })
            work.push(backfillFile(full, end, w.path, null, null))
          }
        } catch (err) {
          log(`tail ${f} failed: ${(err as Error).message}`)
        }
      }
    }
    await Promise.all(work)
    log(`startup done: ${stream.entries.length} entries`)
  }
  const scanning = startupScan().catch((err) => log(`startup scan failed: ${(err as Error).message}`))
  // fs.watch can miss appends (seen live on macOS); a 2 s size check per open tail catches them.
  const poll = setInterval(() => {
    for (const t of tails.values()) readTail(t)
  }, 2000)
  timers.add(poll)
  const idle = setInterval(() => {
    for (const t of tails.values()) {
      if (Date.now() - t.touched > TAIL_IDLE_MS) {
        t.watcher?.close()
        tails.delete(t.file)
      }
    }
  }, 60_000)
  timers.add(idle)

  // ---- 3. git, for agents with no per-call source; baselines persist across restarts ----
  let gitRunning = 0
  const gitQueue: (() => Promise<void>)[] = []
  function queueGit(job: () => Promise<void>): Promise<void> {
    return new Promise((done) => {
      gitQueue.push(() => job().finally(done))
      pump()
    })
  }
  function pump(): void {
    while (gitRunning < 2 && gitQueue.length) {
      const job = gitQueue.shift()!
      gitRunning++
      void job().finally(() => {
        gitRunning--
        pump()
      })
    }
  }
  async function gitFiles(ws: string): Promise<{ file: string; patch: string }[]> {
    const diff = await run('git', ['-C', ws, '-c', 'core.quotepath=off', 'diff', 'HEAD', '--no-color', '--no-ext-diff', '--', '.', ...GIT_EXCLUDES], ws)
    const files = splitGitDiff(diff).filter((f) => !isSecretPath(f.file))
    const untracked = (await run('git', ['-C', ws, 'ls-files', '--others', '--exclude-standard', '--', '.', ...GIT_EXCLUDES], ws))
      .split('\n')
      .filter((f) => f && !isSecretPath(f))
      .slice(0, 30)
    for (const f of untracked) {
      const abs = join(ws, f)
      try {
        if (kindOf(f) === 'image') files.push({ file: f, patch: '' })
        else if (statSync(abs).size < 200_000) files.push({ file: f, patch: snippetPatch(f, '', readFileSync(abs, 'utf8')) })
      } catch {}
    }
    return files.slice(0, MAX_GIT_FILES * 2)
  }
  const gitKey = (ws: string) => `git:${hashText(ws)}`
  /** Per workspace: when the turn's baseline was taken, and each file's changed lines then (hashed). */
  const gitSeen = new Map<string, { at: number; lines: Map<string, Set<string>> }>()
  const lineSet = (patch: string) => new Set(changedLines(redactText(patch).text).map(hashText))
  function snapshot(files: { file: string; patch: string }[]): Map<string, Set<string>> {
    return new Map(files.map((f) => [f.file, lineSet(f.patch)]))
  }
  async function gitBaseline(ws: string): Promise<void> {
    const files = await gitFiles(ws)
    gitSeen.set(ws, { at: Date.now(), lines: snapshot(files) })
    await put(gitKey(ws), Object.fromEntries(files.map((f) => [f.file, hashText(f.patch)])))
  }
  /**
   * True when every line this turn added to the file's diff is one a tool entry (hook or Pi session)
   * already showed since the turn began: the change was seen, only `git diff` shows it differently.
   */
  function alreadyShown(abs: string, patch: string, before: Set<string> | undefined, since: number): boolean {
    const seen = stream.entries.filter((x) => x.source !== 'git' && x.absFile === abs && x.at >= since)
    if (!seen.length) return false
    if (seen.some((x) => x.truncated)) return true // its stored diff is cut, so lines cannot be compared
    const shown = new Set<string>()
    for (const x of seen) for (const h of lineSet(x.patch)) shown.add(h)
    const fresh = [...lineSet(patch)].filter((h) => !before?.has(h))
    return fresh.length > 0 && fresh.every((h) => shown.has(h))
  }
  async function gitTurnEnd(ws: string, base: { agent: string; workspaceId: string | null; terminalId: string | null }, since: number): Promise<void> {
    const prev = (await orca.storage.get(gitKey(ws))) as Record<string, string> | null
    const files = await gitFiles(ws)
    const before = gitSeen.get(ws)?.lines
    gitSeen.set(ws, { at: Date.now(), lines: snapshot(files) })
    await put(gitKey(ws), Object.fromEntries(files.map((f) => [f.file, hashText(f.patch)])))
    if (!prev) return // no baseline yet: this look is the baseline
    const changed = files
      .filter((f) => prev[f.file] !== hashText(f.patch))
      .filter((f) => !alreadyShown(resolve(join(ws, f.file)), f.patch, before?.get(f.file), since))
      .slice(0, MAX_GIT_FILES)
    add(
      { ...base, source: 'git' },
      changed.map((f) => ({ file: join(ws, f.file), kind: kindOf(f.file), patch: f.patch, ...(kindOf(f.file) === 'image' ? { image: 'file:' } : {}) })),
      ws
    )
  }

  const agentKind = new Map<string, string>() // terminalId -> agent kind
  async function kindOfTerminal(e: StatusEvent): Promise<string | null> {
    if (!e.terminalId) return null
    if (agentKind.has(e.terminalId)) return agentKind.get(e.terminalId)!
    try {
      const res = (await orca.host.call('agents.list', e.workspaceListId ? { workspaceId: e.workspaceListId } : {})) as {
        agents: { terminalId: string | null; agent: string | null }[]
      }
      for (const a of res.agents) if (a.terminalId && a.agent) agentKind.set(a.terminalId, a.agent)
    } catch {}
    return agentKind.get(e.terminalId) ?? null
  }

  // A turn runs from `working` to `done` or `waiting`; its start is when the git baseline is taken.
  const turns = new Map<string, number>() // paneKey -> turn start
  orca.events.on('agent.status.changed', async (raw) => {
    const e = raw as StatusEvent
    void trackActivity(e)
    await loaded
    await refreshWorkspaces()
    tailPi(e) // Pi: read the session file first, so a turn's tool entries exist before git looks
    const ws = workspacePathOf(e.workspaceId)
    const wsReal = ws ? workspaceOf(ws) : null
    if (!ws || !wsReal || !existsSync(join(ws, '.git'))) return
    const turn = e.paneKey
    if (e.state === 'working') {
      if (turns.has(turn)) return
      turns.set(turn, Date.now())
      await queueGit(() => gitBaseline(ws))
    } else if (e.state === 'done' || e.state === 'waiting') {
      const since = turns.get(turn) ?? Date.now() - 30 * 60 * 1000
      turns.delete(turn)
      const kind = await kindOfTerminal(e)
      await queueGit(() => gitTurnEnd(ws, { agent: kind ?? e.title ?? 'agent', workspaceId: e.workspaceId, terminalId: e.terminalId ?? null }, since))
    }
  })
  orca.events.on('workspace.created', () => void refreshWorkspaces(true))
  orca.events.on('workspace.removed', () => void refreshWorkspaces(true))

  // ---- 4. the file watcher: every add, edit and delete under the watched folders, from any machine ----
  /** Agent turns by pane: where they work and until when their changes are theirs. */
  const activity = new Map<string, { path: string; agent: string; working: boolean; until: number }>()
  async function trackActivity(e: StatusEvent): Promise<void> {
    const path = workspacePathOf(e.workspaceId)
    if (!path) return
    const prev = activity.get(e.paneKey)
    const agent = prev?.agent ?? (await kindOfTerminal(e)) ?? e.title ?? 'agent'
    const working = e.state === 'working'
    activity.set(e.paneKey, { path, agent, working, until: working ? Infinity : Date.now() + ATTRIBUTION_GRACE_MS })
    if (activity.size > 200) for (const [k, v] of activity) if (!v.working && v.until < Date.now()) activity.delete(k)
  }
  /** The agent working in the deepest folder that holds the file right now, or null. */
  function attribute(abs: string): string | null {
    let best: { path: string; agent: string } | null = null
    const now = Date.now()
    for (const a of activity.values()) {
      if (!(a.working || a.until > now)) continue
      if (abs !== a.path && !abs.startsWith(a.path.replace(/\/$/, '') + '/')) continue
      if (!best || a.path.length > best.path.length) best = a
    }
    return best?.agent ?? null
  }
  /** Name shown for the place a watched file lives: a worktree or repo folder rather than the whole watched root. */
  function placeOf(c: WatchChange, host: string | null): string {
    const local = host ? null : workspaceOf(c.file)
    if (local) return local.path
    const rootName = basename(c.root)
    const parts = relative(c.root, c.file).split('/')
    const depth = rootName === 'workspaces' ? 2 : ['Workspace', 'bots', 'skills', 'agent'].includes(rootName) ? 1 : 0
    return depth && parts.length > depth ? join(c.root, ...parts.slice(0, depth)) : c.root.endsWith('.md') ? dirname(c.root) : c.root
  }
  /**
   * True when hook, Pi or git entries for this file, from the minutes before the watcher's change, already show every
   * line it changed: two quick hooked edits make one watcher diff that matches neither hook's key, and a turn-end git
   * diff holds the same lines cumulatively. Only a change nothing else explained is the watcher's to show.
   */
  function coveredByOthers(abs: string, patch: string, at: number): boolean {
    const seen = stream.entries.filter((x) => x.source !== 'watch' && x.absFile === abs && x.at >= at - 120_000 && x.at <= at + 120_000)
    if (!seen.length) return false
    if (seen.some((x) => x.truncated)) return true
    const shown = new Set<string>()
    for (const x of seen) for (const h of lineSet(x.patch)) shown.add(h)
    const mine = lineSet(patch)
    return mine.size > 0 && [...mine].every((h) => shown.has(h))
  }
  /** `from` set: an edit the Pi extension recorded (exact patch, its session is the agent), else a file change the watcher saw. */
  function addWatched(c: WatchChange, host: string | null, from?: { session: string }): void {
    if (disposed || isSecretPath(c.file)) return
    const abs = c.file
    const place = placeOf(c, host)
    const image = c.kind === 'image' && !host && c.op !== 'delete'
    if (c.kind === 'image' && !image) return
    const shown = relative(place, abs) || basename(abs)
    let patch = ''
    let truncated = false
    let redacted = false
    if (!image) {
      const capped = capPatch(retitle(c.patch, shown))
      const clean = redactText(capped.patch)
      patch = clean.text
      truncated = capped.truncated
      redacted = clean.redacted
    }
    if (!from && !image && coveredByOthers(abs, c.patch, c.at)) return
    const agent = from ? 'pi' : attribute(abs)
    const entry: Entry = {
      id: `${Date.now().toString(36)}-${(seq++).toString(36)}-${hashText(abs).slice(0, 4)}`,
      at: c.at,
      agent: agent ?? 'unattributed',
      source: from ? 'pi-session' : 'watch',
      workspaceId: null,
      terminalId: null,
      workspacePath: place,
      file: shown,
      absFile: abs,
      kind: image ? 'image' : c.kind,
      patch,
      ...countLines(patch),
      key: changeKey(abs, image ? '' : redactText(c.patch).text, image),
      op: c.op,
      ...(host ? { host } : {}),
      ...(from ? { session: from.session } : {}),
      ...(c.scratch ? { scratch: true } : {}),
      ...(agent ? {} : { unattributed: true }),
      ...(truncated ? { truncated } : {}),
      ...(redacted ? { redacted } : {}),
      ...(image ? { hasImage: true } : {})
    }
    if (!stream.add(entry)) return
    post(stream.replaced ? ({ ...entry, replaces: stream.replaced } as Entry) : entry)
    save()
  }
  /** An edit from the Pi extension's log: shown at once (no hold; it is the richer source), in any watched folder or workspace. */
  function onPiEdit(e: PiEdit & { root?: string; scratch?: boolean }, host: string | null): void {
    const within = (r: { path: string }) => e.path === r.path || e.path.startsWith(r.path + '/')
    // Here: only a watched folder or a workspace counts. On a remote machine its own watcher (watch-cli) has already applied its roots.
    if (!host && !WATCH_ROOTS.some(within) && !workspaceOf(e.path)) return
    const scratch = host ? e.scratch : WATCH_ROOTS.find((r) => r.scratch && within(r))
    const root = host ? e.root ?? dirname(e.path) : WATCH_ROOTS.find(within)?.path ?? workspaceOf(e.path)?.path ?? dirname(e.path)
    const kind = kindOf(e.path)
    const op = e.patch.startsWith('--- /dev/null') ? 'add' : 'edit'
    void loaded.then(() => addWatched({ root, file: e.path, op, kind, patch: e.patch, at: e.ts, scratch: Boolean(scratch) }, host, { session: e.session }))
  }
  function onWatch(c: WatchChange, host: string | null): void {
    // A change found by the catch-up at start is old news: no hook is racing it.
    const hold = c.catchUp ? 0 : WATCH_HOLD_MS
    const t = setTimeout(() => {
      timers.delete(t)
      void loaded.then(() => addWatched(c, host))
    }, hold)
    timers.add(t)
  }
  const watchRootsReal = WATCH_ROOTS.map((r) => realOrSelf(r.path))
  let localWatch: ReturnType<typeof startWatcher> | null = null
  const stoppers: (() => void)[] = []
  const remotes = new Set<import('node:child_process').ChildProcess>()
  const here = dirname(fileURLToPath(import.meta.url))
  /** One ssh session per remote machine: sends the watcher's files, runs it, reads its JSON lines; reconnects on loss. */
  function connectRemote(host: string, delay = 5000): void {
    if (disposed) return
    const files = REMOTE_FILES.map((f) => `echo ${Buffer.from(readFileSync(join(here, f))).toString('base64')} | base64 -d > "$D/${f}"`)
    const extra =
      (process.env.DIFF_STREAM_REMOTE_ROOTS ? ` --roots ${JSON.stringify(process.env.DIFF_STREAM_REMOTE_ROOTS)}` : '') +
      (process.env.DIFF_STREAM_REMOTE_EDIT_LOG ? ` --edit-log ${JSON.stringify(process.env.DIFF_STREAM_REMOTE_EDIT_LOG)}` : '') +
      (process.env.DIFF_STREAM_REMOTE_STATE ? ` --state ${JSON.stringify(process.env.DIFF_STREAM_REMOTE_STATE)}` : '')
    const cmd = `D="$HOME/.diff-stream/bin"; mkdir -p "$D" && ${files.join(' && ')} && exec node "$D/watch-cli.ts" --host ${JSON.stringify(host)}${extra}`
    const child = spawn(SSH, ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=15', host, cmd], { stdio: ['pipe', 'pipe', 'pipe'] })
    remotes.add(child)
    let next = delay
    let buf = ''
    child.stdout.on('data', (d: Buffer) => {
      buf += d.toString('utf8')
      const nl = buf.lastIndexOf('\n')
      if (nl < 0) return
      const lines = buf.slice(0, nl).split('\n')
      buf = buf.slice(nl + 1)
      for (const line of lines) {
        try {
          const m = JSON.parse(line) as { type: string; message?: string } & Partial<WatchChange>
          if (m.type === 'ready') {
            next = 5000
            log(`watch ${host}: ready`)
          } else if (m.type === 'log') log(`watch ${host}: ${m.message}`)
          else if (m.type === 'edit' && typeof (m as { path?: unknown }).path === 'string') onPiEdit(m as unknown as PiEdit, host)
          else if (m.type === 'change' && typeof m.file === 'string' && typeof m.patch === 'string') onWatch(m as WatchChange, host)
        } catch {}
      }
    })
    child.stderr.on('data', () => {})
    child.on('error', (err) => log(`watch ${host}: ${err.message}`))
    child.on('close', (code) => {
      remotes.delete(child)
      if (disposed) return
      log(`watch ${host}: ended (${code}), reconnecting in ${Math.round(next / 1000)} s`)
      const t = setTimeout(() => {
        timers.delete(t)
        connectRemote(host, Math.min(next * 2, 60_000))
      }, next)
      timers.add(t)
    })
  }
  if (WATCH_ON) {
    const editTail = tailEditLog(EDIT_LOG, (e) => onPiEdit(e, null))
    stoppers.push(editTail.stop)
    localWatch = startWatcher({ roots: WATCH_ROOTS, stateDir: WATCH_STATE, emit: (c) => onWatch(c, null), log: (m) => log(`watch: ${m}`) })
    localWatch.ready.catch((err) => log(`watch failed: ${(err as Error).message}`))
    for (const h of REMOTES) connectRemote(h)
  }

  // ---- panel API ----
  const find = (id: string) => stream.entries.find((x) => x.id === id)

  /**
   * The stream in answers of at most LIST_CHARS of JSON: Orca refuses a panel answer over 1 MiB, and the
   * stream can hold 3 MB. `offset` continues where the last answer stopped; `next` is null at the end.
   */
  orca.panels.handle('stream.list', async (input) => {
    await loaded
    await scanning
    const offset = Math.max(0, Number((input as { offset?: number } | undefined)?.offset) || 0)
    const out: Entry[] = []
    let chars = 0
    let i = offset
    for (; i < stream.entries.length; i++) {
      const size = Buffer.byteLength(JSON.stringify(stream.entries[i])) + 1
      if (out.length && chars + size > LIST_CHARS) break
      out.push(stream.entries[i])
      chars += size
    }
    const next = i < stream.entries.length ? i : null
    log(`stream.list: ${out.length} entries from ${offset}, ${chars} bytes, ${stream.entries.length} in all${next === null ? '' : ', more to come'}`)
    return { entries: out, lastReadAt, total: stream.entries.length, next } as never
  })

  /** Newest entry and the count, so a panel can tell cheaply that it missed something (a restart, a refused post). */
  orca.panels.handle('stream.head', async () => {
    await loaded
    return { id: stream.entries[0]?.id ?? null, total: stream.entries.length } as never
  })

  /** An image's pixels in chunks (a panel answer is at most 1 MiB). */
  orca.panels.handle('stream.image', async (input) => {
    const { id, offset = 0 } = input as { id: string; offset?: number }
    const e = find(id)
    if (!e || !e.hasImage) return { missing: true } as never
    let data = images.get(id)
    if (!data) {
      const ws = workspaceOf(e.absFile)
      const watched = e.source === 'watch' && !e.host && watchRootsReal.some((r) => realPath(e.absFile) === r || realPath(e.absFile).startsWith(r + '/'))
      if (isSecretPath(e.absFile) || !(watched || (ws && insideReal(e.absFile, ws)))) return { missing: true } as never
      try {
        if (statSync(e.absFile).size > LIMITS.imageMaxBytes) return { missing: true, tooLarge: true } as never
        data = `data:${mimeOf(e.absFile)};base64,${readFileSync(e.absFile).toString('base64')}`
      } catch {
        return { missing: true } as never
      }
    }
    return { chunk: data.slice(offset, offset + LIMITS.imageChunkChars), total: data.length } as never
  })

  orca.panels.handle('stream.thumb', async (input) => {
    const { id, data } = input as { id: string; data: string }
    const e = find(id)
    if (!e || typeof data !== 'string' || !/^data:image\/(jpeg|png|webp);base64,/.test(data) || data.length > LIMITS.thumbChars) {
      return { stored: false } as never
    }
    if (thumbs.size >= LIMITS.maxThumbs) {
      const old = stream.entries.filter((x) => x.thumb).slice(LIMITS.maxThumbs - 1)
      for (const x of old) {
        delete x.thumb
        thumbs.delete(x.id)
        await drop(`thumb:${x.id}`)
      }
    }
    await put(`thumb:${id}`, data)
    thumbs.add(id)
    e.thumb = true
    save()
    return { stored: true } as never
  })
  orca.panels.handle('stream.getThumb', async (input) => {
    const { id } = input as { id: string }
    return { data: thumbs.has(id) ? ((await orca.storage.get(`thumb:${id}`)) as string | null) : null } as never
  })

  orca.panels.handle('stream.markRead', async (input) => {
    lastReadAt = Number((input as { at?: number }).at) || Date.now()
    save()
    return { lastReadAt } as never
  })

  orca.panels.handle('stream.clear', async () => {
    await loaded
    stream.clear()
    images.clear()
    for (const k of await orca.storage.keys()) if (k.startsWith('page:') || k.startsWith('thumb:')) await drop(k)
    thumbs.clear()
    save()
    orca.panels.post('stream.cleared', {} as never)
    return { ok: true } as never
  })

  /** Opens Orca's own diff of the file in its workspace; there "Add note for the AI" reaches the agent. */
  orca.panels.handle('stream.openDiff', async (input) => {
    const { id, focus = true } = input as { id: string; focus?: boolean }
    const e = find(id)
    if (!e || !e.workspacePath || !workspaceOf(e.absFile)) return { opened: false } as never
    const out = await run(ORCA_BIN, ['file', 'diff', e.absFile, '--worktree', `path:${e.workspacePath}`, ...(focus ? ['--focus'] : []), '--json'], e.workspacePath, 1024 * 1024)
    try {
      return { opened: Boolean(JSON.parse(out)?.result?.opened) } as never
    } catch {
      return { opened: false } as never
    }
  })

  deactivators.push(deactivateNow)

  /** Close watchers and timers and write what is pending; Orca awaits it before stopping the worker. */
  async function deactivateNow(): Promise<void> {
    if (disposed) return
    disposed = true
    for (const t of timers) clearTimeout(t as ReturnType<typeof setTimeout>)
    clearInterval(idle)
    clearInterval(poll)
    for (const t of tails.values()) t.watcher?.close()
    tails.clear()
    for (const stop of stoppers) stop()
    for (const c of remotes) {
      c.stdin?.end()
      c.kill()
    }
    await localWatch?.stop()
    await loaded
    await saving
    await saveNow().catch((err) => log(`final save failed: ${(err as Error).message}`))
  }
}

const deactivators: (() => Promise<void>)[] = []
/** Orca awaits this before it stops the worker (disable, uninstall, idle stop, reload). */
export async function deactivate(): Promise<void> {
  await Promise.all(deactivators.splice(0).map((d) => d()))
}
