// The watcher on real temporary folders and real git: every kind of change shows, nothing secret does.
import { assert, test } from 'orca/testing'
import { execFileSync, spawn } from 'node:child_process'
import { appendFileSync, copyFileSync, existsSync, mkdirSync, readdirSync, mkdtempSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { defaultRoots, mainCheckoutRoots, skipRel, startWatcher, type WatchChange, type WatchRoot } from './watch.ts'

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
function setup(roots: (base: string) => WatchRoot[]) {
  const base = realpathSync(mkdtempSync(join(tmpdir(), 'diff-stream-watch-')))
  const state = join(base, '.state')
  const got: WatchChange[] = []
  const make = () => startWatcher({ roots: roots(base), stateDir: state, emit: (c) => got.push(c), debounceMs: 50, rescanMs: 0 })
  return { base, state, got, make }
}
const rel = (c: WatchChange, base: string) => c.file.slice(base.length + 1)

test('first look is a silent baseline; a shell edit, add and delete each show as a diff', async () => {
  const s = setup((b) => [{ path: join(b, 'w') }])
  mkdirSync(join(s.base, 'w/src'), { recursive: true })
  writeFileSync(join(s.base, 'w/src/a.ts'), 'const a = 1\n')
  const w = s.make()
  await w.ready
  assert.equal(s.got.length, 0)
  // sed-style rewrite, cp, rm: what no tool hook sees
  writeFileSync(join(s.base, 'w/src/a.ts'), 'const a = 2\n')
  copyFileSync(join(s.base, 'w/src/a.ts'), join(s.base, 'w/src/b.ts'))
  await sleep(400)
  await w.flush()
  rmSync(join(s.base, 'w/src/a.ts'))
  await sleep(400)
  await w.flush()
  await w.stop()
  const byFile = Object.fromEntries(s.got.map((c) => [`${rel(c, s.base)}:${c.op}`, c]))
  assert.deepEqual(Object.keys(byFile).sort(), ['w/src/a.ts:delete', 'w/src/a.ts:edit', 'w/src/b.ts:add'])
  assert.ok(byFile['w/src/a.ts:edit'].patch.includes('-const a = 1') && byFile['w/src/a.ts:edit'].patch.includes('+const a = 2'))
  assert.ok(byFile['w/src/b.ts:add'].patch.includes('+const a = 2'))
  assert.ok(byFile['w/src/a.ts:delete'].patch.includes('-const a = 2'))
  assert.equal(byFile['w/src/a.ts:edit'].kind, 'code')
})

test('a file outside git, edited in place or replaced atomically, shows (a single-file root like ~/AGENTS.md)', async () => {
  const s = setup((b) => [{ path: join(b, 'AGENTS.md') }])
  writeFileSync(join(s.base, 'AGENTS.md'), '# Rules\n')
  writeFileSync(join(s.base, 'other.md'), 'not watched\n')
  const w = s.make()
  await w.ready
  appendFileSync(join(s.base, 'AGENTS.md'), '- new rule\n')
  appendFileSync(join(s.base, 'other.md'), 'x\n')
  await sleep(400)
  await w.flush()
  writeFileSync(join(s.base, 'AGENTS.md.tmp'), '# Rules\n- new rule\n- second\n')
  renameSync(join(s.base, 'AGENTS.md.tmp'), join(s.base, 'AGENTS.md'))
  await sleep(400)
  await w.flush()
  await w.stop()
  assert.deepEqual(s.got.map((c) => rel(c, s.base)), ['AGENTS.md', 'AGENTS.md'])
  assert.ok(s.got[0].patch.includes('+- new rule'))
  assert.ok(s.got[1].patch.includes('+- second'))
})

test('an edit made through codemode (tools.edit rewrites the file on disk) shows', async () => {
  const s = setup((b) => [{ path: join(b, 'w') }])
  mkdirSync(join(s.base, 'w'))
  writeFileSync(join(s.base, 'w/x.ts'), 'let v = 1\nlet keep = 0\n')
  const w = s.make()
  await w.ready
  // what codemode's tools.edit does: read, replace exactly once, write back
  const text = readFileSync(join(s.base, 'w/x.ts'), 'utf8')
  writeFileSync(join(s.base, 'w/x.ts'), text.replace('let v = 1', 'let v = 2'))
  await sleep(400)
  await w.flush()
  await w.stop()
  assert.equal(s.got.length, 1)
  assert.ok(s.got[0].patch.includes('-let v = 1') && s.got[0].patch.includes('+let v = 2'))
})

test('edits made while the watcher was not running are caught up from the snapshot, at their file time', async () => {
  const s = setup((b) => [{ path: join(b, 'w') }])
  mkdirSync(join(s.base, 'w'))
  writeFileSync(join(s.base, 'w/a.txt'), 'one\n')
  const first = s.make()
  await first.ready
  await first.stop()
  writeFileSync(join(s.base, 'w/a.txt'), 'two\n')
  writeFileSync(join(s.base, 'w/new.txt'), 'fresh\n')
  const second = s.make()
  await second.ready
  await second.stop()
  assert.deepEqual(s.got.map((c) => `${rel(c, s.base)}:${c.op}:${c.catchUp}`).sort(), ['w/a.txt:edit:true', 'w/new.txt:add:true'])
  assert.ok(Math.abs(s.got[0].at - Date.now()) < 10_000)
})

test('secrets, dependency and build folders, gitignored files and binaries never show or enter the snapshot', async () => {
  const s = setup((b) => [{ path: join(b, 'w') }])
  const w0 = join(s.base, 'w')
  mkdirSync(join(w0, 'repo/node_modules/x'), { recursive: true })
  mkdirSync(join(w0, 'repo/out'), { recursive: true })
  execFileSync('git', ['-C', join(w0, 'repo'), 'init', '-q'])
  writeFileSync(join(w0, 'repo/.gitignore'), 'out/\n*.gen.ts\n')
  writeFileSync(join(w0, 'repo/keep.ts'), 'k\n')
  const w = s.make()
  await w.ready
  writeFileSync(join(w0, 'repo/.env'), 'API_TOKEN=abcdefghijkl\n')
  writeFileSync(join(w0, 'repo/node_modules/x/i.js'), 'x\n')
  writeFileSync(join(w0, 'repo/out/o.js'), 'x\n')
  writeFileSync(join(w0, 'repo/b.gen.ts'), 'x\n')
  writeFileSync(join(w0, 'repo/blob.zip'), 'PK')
  writeFileSync(join(w0, 'repo/keep.ts'), 'k2\n')
  await sleep(400)
  await w.flush()
  await w.stop()
  assert.deepEqual(s.got.map((c) => rel(c, s.base)), ['w/repo/keep.ts'])
  const files = execFileSync('git', [`--git-dir=${join(s.state, readdirOnly(s.state))}`, 'ls-tree', '-r', '--name-only', 'HEAD']).toString()
  assert.equal(files.trim(), 'repo/.gitignore\nrepo/keep.ts')
  assert.ok(!files.includes('.env'))
})
function readdirOnly(dir: string): string {
  return (execFileSync('ls', [dir]).toString().trim().split('\n'))[0]
}

test('a new folder with files (mkdir -p, cp -r) shows each file; a deleted folder shows each delete', async () => {
  const s = setup((b) => [{ path: join(b, 'w') }])
  mkdirSync(join(s.base, 'w/old'), { recursive: true })
  writeFileSync(join(s.base, 'w/old/f.txt'), 'f\n')
  const w = s.make()
  await w.ready
  mkdirSync(join(s.base, 'w/deep/er'), { recursive: true })
  writeFileSync(join(s.base, 'w/deep/er/n.txt'), 'n\n')
  rmSync(join(s.base, 'w/old'), { recursive: true })
  await sleep(500)
  await w.flush()
  await w.stop()
  assert.deepEqual(s.got.map((c) => `${rel(c, s.base)}:${c.op}`).sort(), ['w/deep/er/n.txt:add', 'w/old/f.txt:delete'])
})

test('scratch roots mark their changes', async () => {
  const s = setup((b) => [{ path: join(b, 'tmp'), scratch: true }])
  mkdirSync(join(s.base, 'tmp'))
  writeFileSync(join(s.base, 'tmp/n.txt'), 'a\n')
  const w = s.make()
  await w.ready
  writeFileSync(join(s.base, 'tmp/n.txt'), 'b\n')
  await sleep(400)
  await w.flush()
  await w.stop()
  assert.equal(s.got.length, 1)
  assert.equal(s.got[0].scratch, true)
})

test('skip rules and default roots', () => {
  const root: WatchRoot = { path: '/h/.orca/bots', skip: [/(^|\/)state(\/|$)/] }
  assert.equal(skipRel('a/node_modules/x.js', '/h/a/node_modules/x.js', root), true)
  assert.equal(skipRel('god/state/q.json', '/h/god/state/q.json', root), true)
  assert.equal(skipRel('god/bin/q.mjs', '/h/god/bin/q.mjs', root), false)
  assert.equal(skipRel('a/.env', '/h/a/.env', root), true)
  assert.equal(skipRel('a/pkg/package-lock.json', '/h/a/pkg/package-lock.json', root), true)
  const names = defaultRoots('/h').map((r) => r.path)
  assert.deepEqual(names, ['/h/Workspace', '/h/orca/workspaces', '/h/.orca/bots', '/h/.pi/agent', '/h/.agents/skills', '/h/AGENTS.md', '/h/tmp'])
  assert.equal(defaultRoots('/h').find((r) => r.path === '/h/tmp')?.scratch, true)
})

test('a broken worktree (its .git file points at a git dir that is gone) is walked as a plain folder', async () => {
  const s = setup((b) => [{ path: join(b, 'w') }])
  mkdirSync(join(s.base, 'w/dead/src/deep'), { recursive: true })
  writeFileSync(join(s.base, 'w/dead/.git'), 'gitdir: /nonexistent/gone\n')
  writeFileSync(join(s.base, 'w/dead/src/deep/a.ts'), 'a\n')
  const w = s.make()
  await w.ready
  writeFileSync(join(s.base, 'w/dead/src/deep/a.ts'), 'b\n')
  await sleep(400)
  await w.flush()
  await w.stop()
  assert.deepEqual(s.got.map((c) => rel(c, s.base)), ['w/dead/src/deep/a.ts'])
})

test('the snapshot store stays bounded: after many edits and a gc only the latest version is kept', async () => {
  const s = setup((b) => [{ path: join(b, 'w') }])
  mkdirSync(join(s.base, 'w'))
  writeFileSync(join(s.base, 'w/big.txt'), 'start\n')
  const w = s.make()
  await w.ready
  for (let i = 0; i < 12; i++) {
    writeFileSync(join(s.base, 'w/big.txt'), `version ${i}\n${String(i).repeat(5000)}\n`)
    await sleep(120)
    await w.flush()
  }
  assert.equal(s.got.length, 12)
  await w.gc()
  await w.stop()
  const gitDir = join(s.state, readdirOnly(s.state))
  const objects = execFileSync('git', [`--git-dir=${gitDir}`, 'count-objects', '-v']).toString()
  const n = (k: string) => Number(new RegExp(`^${k}: (\\d+)`, 'm').exec(objects)?.[1] ?? 0)
  assert.ok(n('count') + n('in-pack') <= 4, objects) // one commit, one tree, one blob (and slack)
})

/** A fake home with ~/Workspace/app as a repo's main checkout and Orca's worktrees inside it, as on brother-vm. */
function brotherHome(base: string) {
  const app = join(base, 'Workspace/app')
  mkdirSync(app, { recursive: true })
  const g = (...a: string[]) => execFileSync('git', ['-C', app, '-c', 'user.name=t', '-c', 'user.email=t@t', ...a], { stdio: 'ignore' })
  g('init', '-q')
  writeFileSync(join(app, 'main.ts'), 'm\n')
  g('add', '.')
  g('commit', '-qm', 'init')
  g('worktree', 'add', '-q', join(app, 'worktrees/app/app-1-build'))
  g('worktree', 'add', '-q', join(app, '.worktrees/side'))
  g('worktree', 'add', '-q', join(app, 'apps/inner'))
  for (const d of ['node_modules/x', 'build', '.dart_tool']) mkdirSync(join(app, d), { recursive: true })
  // a worktree checked out as its own folder in ~/Workspace, and a plain folder: neither is a main checkout
  g('worktree', 'add', '-q', join(base, 'Workspace/app-wt'))
  mkdirSync(join(base, 'Workspace/notes'))
  writeFileSync(join(base, 'Workspace/notes/n.md'), 'n\n')
  writeFileSync(join(base, 'Workspace/sync.log'), 'l\n')
  mkdirSync(join(base, 'tmp'))
  return app
}
/** Writes to every place a worker touches on brother-vm; only main.ts is the main checkout's own file. */
function touchEverywhere(base: string, app: string, n: string) {
  for (const f of ['worktrees/app/app-1-build/main.ts', '.worktrees/side/main.ts', 'apps/inner/main.ts', 'node_modules/x/i.js', 'build/o.js', '.dart_tool/p.json'])
    writeFileSync(join(app, f), `${n}\n`)
  writeFileSync(join(base, 'Workspace/app-wt/main.ts'), `${n}\n`)
  writeFileSync(join(base, 'Workspace/notes/n.md'), `${n}\n`)
  writeFileSync(join(base, 'tmp/scratch.txt'), `${n}\n`)
  writeFileSync(join(app, 'main.ts'), `${n}\n`)
}

test('brother-vm roots: only the repos\' main checkouts in ~/Workspace, never a worktree or a plain folder', () => {
  const base = realpathSync(mkdtempSync(join(tmpdir(), 'diff-stream-main-')))
  const app = brotherHome(base)
  const roots = mainCheckoutRoots(base)
  assert.deepEqual(roots.map((r) => r.path), [app])
  assert.equal(roots[0].mainCheckout, true)
})

test('a main-checkout root shows its own edits, never its worktrees, node_modules, build or .dart_tool', async () => {
  const s = setup((b) => mainCheckoutRoots(b))
  const app = brotherHome(s.base)
  const w = s.make()
  await w.ready
  touchEverywhere(s.base, app, 'two')
  await sleep(400)
  await w.flush()
  await w.stop()
  assert.deepEqual(s.got.map((c) => `${rel(c, s.base)}:${c.op}`), ['Workspace/app/main.ts:edit'])
  const files = execFileSync('git', [`--git-dir=${join(s.state, readdirOnly(s.state))}`, 'ls-tree', '-r', '--name-only', 'HEAD']).toString()
  assert.equal(files.trim(), 'main.ts')
})

test('watch-cli (what runs on brother-vm) streams the main checkout\'s edits only', async () => {
  const base = realpathSync(mkdtempSync(join(tmpdir(), 'diff-stream-cli-')))
  const app = brotherHome(base)
  const cli = spawn(process.execPath, [join(import.meta.dirname, 'watch-cli.ts'), '--host', 'vm', '--state', join(base, '.state')], {
    env: { ...process.env, HOME: base },
    stdio: ['pipe', 'pipe', 'inherit']
  })
  const lines: { type: string; file?: string; root?: string }[] = []
  let buf = ''
  const seen = (want: (l: { type: string; file?: string }) => boolean) =>
    new Promise<void>((done, fail) => {
      const t = setTimeout(() => fail(new Error(`no such line within 20 s: ${JSON.stringify(lines)}`)), 20_000) // only a hang guard
      const check = () => {
        if (lines.some(want)) {
          clearTimeout(t)
          cli.stdout.off('data', check)
          done()
        }
      }
      cli.stdout.on('data', check)
      check()
    })
  cli.stdout.on('data', (d: Buffer) => {
    buf += d.toString('utf8')
    const parts = buf.split('\n')
    buf = parts.pop() ?? ''
    for (const p of parts) if (p) lines.push(JSON.parse(p))
  })
  try {
    await seen((l) => l.type === 'ready')
    // the main checkout's edit comes last, so the watcher has had every other event before it reports
    touchEverywhere(base, app, 'two')
    await seen((l) => l.type === 'change' && l.file === join(app, 'main.ts'))
  } finally {
    cli.stdin.end()
  }
  const changes = lines.filter((l) => l.type === 'change').map((l) => l.file)
  assert.deepEqual(changes, [join(app, 'main.ts')])
  const roots = new Set(lines.filter((l) => l.type === 'log' && /^snapshot /.test((l as { message?: string }).message ?? '')).map((l) => (l as { message?: string }).message!.split(':')[0]))
  assert.deepEqual([...roots], [`snapshot ${app}`])
})

test('snapshots of folders no longer watched are removed when asked; the watched folder keeps its own', async () => {
  const s = setup((b) => [{ path: join(b, 'w') }])
  mkdirSync(join(s.base, 'w'))
  writeFileSync(join(s.base, 'w/a.txt'), 'a\n')
  const first = s.make()
  await first.ready
  await first.stop()
  const kept = readdirSync(s.state)
  mkdirSync(join(s.state, 'Workspace-old.git'))
  writeFileSync(join(s.state, 'Workspace-old.git/HEAD'), 'ref: refs/heads/main\n')
  writeFileSync(join(s.state, 'notes.txt'), 'not a snapshot\n')
  const w = startWatcher({ roots: [{ path: join(s.base, 'w') }], stateDir: s.state, emit: () => {}, rescanMs: 0, dropOtherSnapshots: true })
  await w.ready
  await w.stop()
  assert.deepEqual(readdirSync(s.state).sort(), [...kept, 'notes.txt'].sort())
  assert.ok(!existsSync(join(s.state, 'Workspace-old.git')))
})
