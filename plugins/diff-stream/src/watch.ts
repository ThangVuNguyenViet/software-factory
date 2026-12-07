// File watcher: captures every add, edit and delete under the watched folders, whatever made it
// (shell scripts, sed, cp, git, codemode's tools.edit). Per watched folder it keeps a hidden git
// snapshot (own git dir under the state folder, the folder as work tree); after a burst of file events
// it updates the snapshot's index from the changed paths, and the tree difference to the last snapshot
// commit is the diff. Runs in the plugin worker on the Mac and, through watch-cli.ts, on brother-vm.
// Safety: secret files and dependency/build folders are never listed, hashed or stored.
import { execFile } from 'node:child_process'
import { existsSync, lstatSync, readdirSync, realpathSync, watch, type FSWatcher } from 'node:fs'
import { lstat, mkdir, readdir, rm } from 'node:fs/promises'
import { basename, dirname, join, relative, resolve } from 'node:path'
import { kindOf, splitGitDiff, type Kind } from './lib.ts'
import { isSecretPath } from './secrets.ts'

export type WatchRoot = {
  /** A folder, or a single file (~/AGENTS.md). */
  path: string
  /** Paths inside it (relative) that never show. */
  skip?: RegExp[]
  /** Changes here sit under the panel's "scratch" filter. */
  scratch?: boolean
  /** A repo's main checkout: a folder below it that holds its own `.git` (a worktree, a nested repo) is never walked, watched or shown. */
  mainCheckout?: boolean
}

export type WatchChange = {
  root: string
  /** Absolute path. */
  file: string
  op: 'add' | 'edit' | 'delete'
  kind: Kind
  patch: string
  at: number
  scratch: boolean
  /** Found by the catch-up at start (made before the watcher ran). */
  catchUp?: boolean
}

export type WatchOptions = {
  roots: WatchRoot[]
  /** Where the hidden snapshots live; must not be inside a root. */
  stateDir: string
  emit: (c: WatchChange) => void
  log?: (m: string) => void
  /** Quiet time after the last file event before the snapshot is updated. */
  debounceMs?: number
  /** A full rescan this often, in case events were missed. 0 turns it off. */
  rescanMs?: number
  /** Old snapshot objects are pruned this often (default hourly). 0 turns it off. */
  gcMs?: number
  /** Removes snapshots in `stateDir` of folders no longer watched (brother-vm after its roots narrowed). */
  dropOtherSnapshots?: boolean
}

export const SKIP_DIRS = new Set([
  'node_modules', '.git', 'dist', 'build', 'out', '.next', '.nuxt', '.svelte-kit', '.turbo', '.parcel-cache', 'target',
  '__pycache__', '.venv', 'venv', '.cache', '.gradle', '.dart_tool', 'Pods', 'DerivedData', 'coverage', '.pytest_cache',
  '.mypy_cache', '.idea', '.expo', '.diff-stream'
])
const SKIP_FILE = [
  /\.log$/, /(^|\/)\.DS_Store$/, /\.(sqlite3?|db)(-wal|-shm)?$/, /-(wal|shm)$/, /(^|\/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|Cargo\.lock|pubspec\.lock|poetry\.lock)$/,
  /\.(zip|gz|tgz|tar|7z|rar|dmg|iso|exe|dll|so|dylib|o|a|class|jar|wasm|pdf|mp3|mp4|mov|webm|woff2?|ttf|otf|eot|psd|sketch|fig|bin|dump|pyc|png|jpe?g|gif|webp|bmp|avif|ico)$/i, // images are shown when an agent views them (hook), not snapshotted: they would fill the disk
  
  /(^|\/)[^/]*\.pre-[^/]*-2026[^/]*$/
]
const MAX_TEXT_BYTES = 256 * 1024
const MAX_IMAGE_BYTES = 2 * 1024 * 1024
export const MAX_FILES_PER_FLUSH = 60
const MAX_PATCH_CHARS = 200_000

/** Default folders, for a home folder; `~/tmp` is scratch. */
export function defaultRoots(home: string): WatchRoot[] {
  return [
    { path: join(home, 'Workspace') },
    { path: join(home, 'orca', 'workspaces') },
    { path: join(home, '.orca', 'bots'), skip: [/(^|\/)(state|\.router-state|specs)(\/|$)/] },
    { path: join(home, '.pi', 'agent'), skip: [/^(sessions|bin|git)(\/|$)/] },
    { path: join(home, '.agents', 'skills') },
    { path: join(home, 'AGENTS.md') },
    { path: join(home, 'tmp'), scratch: true }
  ]
}

/**
 * The roots on brother-vm (ADR 0035 item 6): each repo's main checkout in `~/Workspace` (its `.git` is a folder),
 * never its worktrees.
 */
export function mainCheckoutRoots(home: string): WatchRoot[] {
  const ws = join(home, 'Workspace')
  let names: string[] = []
  try {
    names = readdirSync(ws).sort()
  } catch {
    return []
  }
  return names
    .filter((n) => {
      try {
        return lstatSync(join(ws, n)).isDirectory() && lstatSync(join(ws, n, '.git')).isDirectory()
      } catch {
        return false
      }
    })
    .map((n) => ({ path: join(ws, n), skip: [/^\.?worktrees(\/|$)/], mainCheckout: true }))
}

/** True when `rel` (a path in a main checkout) lies in a folder below it that has its own `.git`: a worktree or a nested repo. */
function inNestedRepo(workTree: string, rel: string): boolean {
  const parts = rel.split('/')
  for (let i = 1; i <= parts.length; i++) {
    if (existsSync(join(workTree, ...parts.slice(0, i), '.git'))) return true
  }
  return false
}

/** True when a path (relative to its root) never shows: dependency and build folders, secrets, noise, binaries. */
export function skipRel(rel: string, abs: string, root: WatchRoot): boolean {
  if (isSecretPath(abs)) return true
  const parts = rel.split('/')
  for (let i = 0; i < parts.length - 1; i++) if (SKIP_DIRS.has(parts[i])) return true
  if (SKIP_DIRS.has(parts[parts.length - 1])) return true
  if (SKIP_FILE.some((re) => re.test(rel))) return true
  return (root.skip ?? []).some((re) => re.test(rel))
}

type Unit = { root: WatchRoot; real: string; workTree: string; only: string | null; gitDir: string }

const GIT_ENV = {
  GIT_AUTHOR_NAME: 'diff-stream', GIT_AUTHOR_EMAIL: 'diff-stream@localhost',
  GIT_COMMITTER_NAME: 'diff-stream', GIT_COMMITTER_EMAIL: 'diff-stream@localhost',
  GIT_CONFIG_NOSYSTEM: '1', GIT_TERMINAL_PROMPT: '0'
}

function git(args: string[], opts: { cwd?: string; gitDir?: string; workTree?: string; input?: string } = {}): Promise<string> {
  return new Promise((done, fail) => {
    const env: NodeJS.ProcessEnv = { ...process.env, ...GIT_ENV }
    delete env.GIT_DIR
    delete env.GIT_WORK_TREE
    delete env.GIT_INDEX_FILE
    if (opts.gitDir) env.GIT_DIR = opts.gitDir
    if (opts.workTree) env.GIT_WORK_TREE = opts.workTree
    const child = execFile('git', ['-c', 'core.quotepath=off', '-c', 'gc.auto=0', ...args], { cwd: opts.cwd ?? opts.workTree, env, maxBuffer: 256 * 1024 * 1024 }, (err, out, errOut) => {
      if (err) {
        const e = err as Error & { code?: number; stdout?: string }
        e.message = `${e.message}\n${String(errOut).slice(0, 300)}`
        // check-ignore exits 1 for "nothing ignored", ls-files never does
        if (e.code === 1 && args[0] === 'check-ignore') return done(String(out))
        return fail(e)
      }
      done(String(out))
    })
    if (opts.input !== undefined) child.stdin?.end(opts.input)
  })
}

/** Short stable name for a folder's snapshot (FNV-1a). Not imported from store.ts: the remote copy runs type-stripped. */
function hashText(s: string): string {
  let a = 0x811c9dc5
  for (let i = 0; i < s.length; i++) a = Math.imul(a ^ s.charCodeAt(i), 0x01000193) >>> 0
  return a.toString(36)
}

const nul = (xs: string[]) => xs.map((x) => x + '\0').join('')

export function startWatcher(o: WatchOptions): { ready: Promise<void>; gc: () => Promise<void>; flush: () => Promise<void>; stop: () => Promise<void> } {
  const log = o.log ?? (() => {})
  const debounceMs = o.debounceMs ?? 500
  let stopped = false
  const watchers: FSWatcher[] = []
  const timers = new Set<ReturnType<typeof setTimeout> | ReturnType<typeof setInterval>>()
  const units: Unit[] = []
  const dirty = new Map<Unit, Set<string>>()
  let timer: ReturnType<typeof setTimeout> | undefined
  let chain: Promise<void> = Promise.resolve()

  function realOf(p: string): string {
    try {
      return realpathSync(p)
    } catch {
      return resolve(p)
    }
  }
  const unitFor = (root: WatchRoot, real: string): Unit => {
    const isFile = (() => {
      try {
        return lstatSync(real).isFile()
      } catch {
        return false
      }
    })()
    return {
      root,
      real,
      workTree: isFile ? dirname(real) : real,
      only: isFile ? basename(real) : null,
      gitDir: join(o.stateDir, `${basename(real).replace(/[^\w.-]/g, '_')}-${hashText(real)}.git`)
    }
  }

  async function ensureRepo(u: Unit): Promise<boolean> {
    if (existsSync(join(u.gitDir, 'HEAD'))) return true
    await mkdir(o.stateDir, { recursive: true })
    await git(['init', '-q', '--bare', u.gitDir])
    await git(['config', 'core.logAllRefUpdates', 'false'], { gitDir: u.gitDir, cwd: o.stateDir })
    return false
  }

  const absOf = (u: Unit, rel: string) => join(u.workTree, rel)
  /** The path as the unit sees it: relative to its work tree. */
  const eligibleRel = (u: Unit, rel: string): boolean => {
    if (!rel || rel.startsWith('..')) return false
    if (u.only) return rel === u.only && !isSecretPath(absOf(u, rel))
    if (skipRel(rel, absOf(u, rel), u.root)) return false
    return !(u.root.mainCheckout && inNestedRepo(u.workTree, rel))
  }
  /** A folder never walked or watched: a dependency or build folder, a skipped path, or a worktree inside a main checkout. */
  const skipDir = (u: Unit, rel: string): boolean =>
    SKIP_DIRS.has(basename(rel)) || skipRel(rel + '/x', join(u.workTree, rel, 'x'), u.root) || Boolean(u.root.mainCheckout && existsSync(join(u.workTree, rel, '.git')))

  async function isEligibleFile(u: Unit, rel: string): Promise<boolean> {
    if (!eligibleRel(u, rel)) return false
    try {
      const st = await lstat(absOf(u, rel))
      if (!st.isFile()) return false
      return st.size <= (kindOf(rel) === 'image' ? MAX_IMAGE_BYTES : MAX_TEXT_BYTES)
    } catch {
      return false
    }
  }

  /** The folder's repo (a `.git` inside the work tree), nearest to `rel`, or null. */
  const repoCache = new Map<string, string | null>()
  function repoOf(u: Unit, relDir: string): string | null {
    const key = u.real + '\0' + relDir
    if (repoCache.has(key)) return repoCache.get(key)!
    let found: string | null = null
    for (let d = relDir; ; d = dirname(d)) {
      if (existsSync(join(u.workTree, d, '.git'))) {
        found = d
        break
      }
      if (d === '.' || d === '' || d === '/') break
    }
    repoCache.set(key, found)
    return found
  }

  /** Files under a folder (relative to the unit), skipping what never shows and, in repos, what git ignores. */
  async function listFiles(u: Unit, relDir: string, plain = false): Promise<string[]> {
    const out: string[] = []
    const dir = join(u.workTree, relDir)
    const inRepo = plain ? null : repoOf(u, relDir)
    if (inRepo !== null && existsSync(join(u.workTree, inRepo, '.git'))) {
      const repoAbs = join(u.workTree, inRepo)
      try {
        const sub = relative(repoAbs, dir) || '.'
        const text = await git(['ls-files', '-z', '-co', '--exclude-standard', '--', sub], { cwd: repoAbs })
        for (const f of text.split('\0')) {
          if (!f) continue
          const rel = join(inRepo === '.' ? '' : inRepo, f)
          if (eligibleRel(u, rel)) out.push(rel)
        }
        return out
      } catch (err) {
        // a broken worktree (its git dir is gone): walk it as a plain folder, below it too
        plain = true
        log(`ls-files ${relDir}: ${(err as Error).message.split('\n').slice(1, 2).join(' ')}`)
      }
    }
    let entries: import('node:fs').Dirent[] = []
    try {
      entries = await readdir(dir, { withFileTypes: true })
    } catch {
      return out
    }
    for (const e of entries) {
      const rel = relDir === '.' ? e.name : join(relDir, e.name)
      if (SKIP_DIRS.has(e.name) || e.isSymbolicLink()) continue
      if (e.isDirectory()) {
        if (!skipDir(u, rel)) out.push(...(await listFiles(u, rel, plain)))
      } else if (e.isFile() && eligibleRel(u, rel)) out.push(rel)
    }
    return out
  }

  async function dropIgnored(u: Unit, rels: string[]): Promise<string[]> {
    const byRepo = new Map<string, string[]>()
    const keep: string[] = []
    for (const rel of rels) {
      const repo = repoOf(u, dirname(rel))
      if (repo === null) keep.push(rel)
      else byRepo.set(repo, [...(byRepo.get(repo) ?? []), rel])
    }
    for (const [repo, list] of byRepo) {
      const repoAbs = join(u.workTree, repo)
      const local = list.map((r) => relative(join(u.workTree, repo), join(u.workTree, r)))
      try {
        const ignored = new Set((await git(['check-ignore', '-z', '--stdin'], { cwd: repoAbs, input: nul(local) })).split('\0').filter(Boolean))
        list.forEach((r, i) => {
          if (!ignored.has(local[i])) keep.push(r)
        })
      } catch {
        keep.push(...list)
      }
    }
    return keep
  }

  async function indexed(u: Unit, spec: string[]): Promise<string[]> {
    const text = await git(['ls-files', '-z', '--', ...spec], { gitDir: u.gitDir, workTree: u.workTree })
    return text.split('\0').filter(Boolean)
  }

  /**
   * Brings the snapshot up to date for `paths` (relative; null is everything), then returns the changes since
   * the last snapshot commit. With no earlier snapshot the first look is the baseline and shows nothing.
   */
  async function snapshot(u: Unit, paths: Set<string> | null, catchUp: boolean): Promise<WatchChange[]> {
    const hadHead = await ensureRepo(u)
    const g = { gitDir: u.gitDir, workTree: u.workTree }
    const touch = new Set<string>()
    const known = new Set<string>() // indexed paths we re-examine, to remove the ones gone
    if (u.only) {
      touch.add(u.only)
      known.add(u.only)
    } else if (paths === null) {
      for (const f of await listFiles(u, '.')) touch.add(f)
      for (const f of await indexed(u, ['.'])) known.add(f)
    } else {
      for (const p of paths) {
        let st: import('node:fs').Stats | null = null
        try {
          st = await lstat(absOf(u, p))
        } catch {}
        if (st?.isFile()) touch.add(p)
        else if (st?.isDirectory()) {
          if (skipDir(u, p)) continue
          for (const f of await listFiles(u, p)) touch.add(f)
          for (const f of await indexed(u, [p])) known.add(f)
        } else {
          touch.add(p)
          for (const f of await indexed(u, [p])) known.add(f)
        }
      }
    }
    let list = [...touch]
    const exists = await Promise.all(list.map((p) => isEligibleFile(u, p)))
    list = list.filter((_, i) => exists[i])
    list = await dropIgnored(u, list)
    // known paths whose file is gone (or no longer eligible) leave the snapshot
    const stay = new Set(list)
    const gone = [...known].filter((f) => !stay.has(f))
    for (const p of touch) if (!stay.has(p)) gone.push(p)
    if (stopped) return [] // stopped meanwhile: leave the snapshot as it was, the next start catches up
    const removal = [...new Set(gone)]
    if (removal.length) await git(['update-index', '--force-remove', '-z', '--stdin'], { ...g, input: nul(removal) }).catch((e) => log(`remove: ${e.message.split('\n')[0]}`))
    for (let i = 0; i < list.length; i += 2000) {
      const chunk = list.slice(i, i + 2000)
      await git(['update-index', '--add', '-z', '--stdin'], { ...g, input: nul(chunk) }).catch(async () => {
        // a file vanished mid-way: one by one, skipping the missing
        for (const f of chunk) await git(['update-index', '--add', '--', f], g).catch(() => {})
      })
    }
    const tree = (await git(['write-tree'], g)).trim()
    const head = await git(['rev-parse', '-q', '--verify', 'HEAD'], g).then((s) => s.trim(), () => '')
    const headTree = head ? (await git(['rev-parse', `${head}^{tree}`], g)).trim() : ''
    if (tree === headTree) return []
    const changes: WatchChange[] = []
    if (head && hadHead) {
      const diff = await git(['diff-tree', '-r', '-p', '--no-color', '--no-ext-diff', '--no-textconv', '--no-renames', '-U3', headTree, tree], g)
      const now = Date.now()
      const all = splitGitDiff(diff)
      if (all.length > MAX_FILES_PER_FLUSH) log(`${u.root.path}: ${all.length} files changed at once (a branch switch or a generator?), showing the first ${MAX_FILES_PER_FLUSH}`)
      for (const f of all.slice(0, MAX_FILES_PER_FLUSH)) {
        const abs = absOf(u, f.file)
        const op = /^new file mode/m.test(f.patch) ? 'add' : /^deleted file mode/m.test(f.patch) ? 'delete' : 'edit'
        const kind = kindOf(f.file)
        if (/^Binary files /m.test(f.patch) && kind !== 'image') continue
        let at = now
        if (catchUp && op !== 'delete') {
          try {
            at = Math.min(now, (await lstat(abs)).mtimeMs)
          } catch {}
        }
        let patch = kind === 'image' ? '' : f.patch
        if (patch.length > MAX_PATCH_CHARS) patch = patch.slice(0, patch.lastIndexOf('\n', MAX_PATCH_CHARS) + 1)
        changes.push({ root: u.root.path, file: abs, op, kind, patch, at: Math.round(at), scratch: Boolean(u.root.scratch), ...(catchUp ? { catchUp: true } : {}) })
      }
    }
    // No parent: the last snapshot is the only one kept reachable, so `gc --prune=now` frees every older version.
    const args = ['commit-tree', tree, '-m', 'snapshot']
    const commit = (await git(args, g)).trim()
    await git(['update-ref', 'HEAD', commit], g)
    return changes
  }

  /** Drops what only older snapshots held; the disk would otherwise grow with every version of every edited file. */
  async function collect(u: Unit): Promise<void> {
    if (!existsSync(join(u.gitDir, 'HEAD'))) return
    await git(['reflog', 'expire', '--expire=now', '--all'], { gitDir: u.gitDir, cwd: o.stateDir }).catch(() => {}) // a reflog keeps old commits reachable
    await git(['gc', '--prune=now', '--quiet'], { gitDir: u.gitDir, cwd: o.stateDir })
  }
  function enqueue(job: () => Promise<void>): Promise<void> {
    chain = chain.then(job).catch((err) => log(`watch: ${(err as Error).message.split('\n')[0]}`))
    return chain
  }
  async function runUnit(u: Unit, paths: Set<string> | null, catchUp = false): Promise<void> {
    if (stopped) return
    const changes = await snapshot(u, paths, catchUp)
    for (const c of changes) o.emit(c)
  }
  async function flushDirty(): Promise<void> {
    const work = [...dirty]
    dirty.clear()
    for (const [u, paths] of work) await runUnit(u, paths)
  }
  const scheduled = () => {
    clearTimeout(timer)
    timer = setTimeout(() => void enqueue(flushDirty), debounceMs)
    timers.add(timer)
  }
  function mark(u: Unit, rel: string): void {
    if (stopped || !rel) return
    if (u.only ? rel !== u.only : !eligibleRel(u, rel) && !existsSync(absOf(u, rel))) return
    if (!u.only && rel.split('/').some((s) => SKIP_DIRS.has(s))) return
    if (u.root.mainCheckout && inNestedRepo(u.workTree, rel)) return
    if (!dirty.has(u)) dirty.set(u, new Set())
    dirty.get(u)!.add(rel)
    scheduled()
  }

  // ---- event sources: FSEvents (recursive) on macOS; elsewhere one watcher per folder we walk ----
  const dirWatchers = new Map<string, FSWatcher>()
  async function watchDirs(u: Unit, relDir: string): Promise<void> {
    if (stopped || dirWatchers.has(u.real + '\0' + relDir)) return
    try {
      const w = watch(join(u.workTree, relDir), (_ev, name) => {
        if (!name) return
        const rel = relDir === '.' ? String(name) : join(relDir, String(name))
        mark(u, rel)
        void lstat(join(u.workTree, rel)).then(
          (st) => {
            if (st.isDirectory() && !skipDir(u, rel)) void watchDirs(u, rel)
          },
          () => {}
        )
      })
      w.on('error', () => {})
      dirWatchers.set(u.real + '\0' + relDir, w)
      watchers.push(w)
    } catch (err) {
      log(`watch ${relDir}: ${(err as Error).message}`)
      return
    }
    let entries: import('node:fs').Dirent[] = []
    try {
      entries = await readdir(join(u.workTree, relDir), { withFileTypes: true })
    } catch {}
    for (const e of entries) {
      if (!e.isDirectory()) continue
      const rel = relDir === '.' ? e.name : join(relDir, e.name)
      if (skipDir(u, rel)) continue
      await watchDirs(u, rel)
    }
  }

  const ready = (async () => {
    for (const root of o.roots) {
      if (!existsSync(root.path)) continue
      const u = unitFor(root, realOf(root.path))
      units.push(u)
    }
    for (const u of units) {
      try {
        if (u.only) {
          const w = watch(u.workTree, (_e, name) => name && String(name) === u.only && mark(u, u.only))
          w.on('error', () => {})
          watchers.push(w)
        } else if (process.platform === 'darwin' || process.platform === 'win32') {
          const w = watch(u.workTree, { recursive: true }, (_e, name) => name && mark(u, String(name)))
          w.on('error', () => {})
          watchers.push(w)
        } else {
          await watchDirs(u, '.')
        }
      } catch (err) {
        log(`watch ${u.root.path}: ${(err as Error).message}`)
      }
    }
    if (o.dropOtherSnapshots) {
      const mine = new Set(units.map((u) => basename(u.gitDir)))
      const all = await readdir(o.stateDir).catch(() => [] as string[])
      for (const n of all) {
        if (!n.endsWith('.git') || mine.has(n)) continue
        await rm(join(o.stateDir, n), { recursive: true, force: true })
        log(`dropped the snapshot ${n}: its folder is no longer watched`)
      }
    }
    // the catch-up: what changed since the last snapshot, or the baseline when there is none
    for (const u of units) {
      await enqueue(async () => {
        const t0 = Date.now()
        await runUnit(u, null, true)
        log(`snapshot ${u.root.path}: ${Date.now() - t0} ms`)
      })
    }
    if ((o.gcMs ?? 3_600_000) > 0) {
      const iv = setInterval(() => {
        for (const u of units) void enqueue(() => collect(u))
      }, o.gcMs ?? 3_600_000)
      timers.add(iv)
      for (const u of units) void enqueue(() => collect(u))
    }
    if ((o.rescanMs ?? 3_600_000) > 0) {
      const iv = setInterval(() => {
        for (const u of units) void enqueue(() => runUnit(u, null))
      }, o.rescanMs ?? 3_600_000)
      timers.add(iv)
    }
  })()

  return {
    ready,
    /** Prunes old snapshot objects now (tests). */
    gc: async () => {
      await ready
      for (const u of units) await enqueue(() => collect(u))
    },
    /** Takes any pending events now and waits for the snapshot work to finish (tests, shutdown). */
    flush: async () => {
      await ready
      clearTimeout(timer)
      await enqueue(flushDirty)
    },
    /** Stops watching and waits for work already under way, so a new watcher on the same state starts clean. */
    stop: async () => {
      stopped = true
      for (const t of timers) clearTimeout(t as ReturnType<typeof setTimeout>)
      for (const w of watchers) w.close()
      await chain
    }
  }
}

