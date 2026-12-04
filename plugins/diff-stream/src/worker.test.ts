// Runs src/worker.ts's activate(orca) over a mock host, on real temporary folders.
import { assert, mockHost, mountWorker, test } from 'orca/testing'
import { execFileSync } from 'node:child_process'
import { appendFileSync, mkdirSync, mkdtempSync, realpathSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { piSessionDirName } from './lib.ts'

const root = realpathSync(mkdtempSync(join(tmpdir(), 'diff-stream-test-')))
const WS = join(root, 'ws')
const OUTSIDE = join(root, 'outside')
const PI = join(root, 'pi-sessions')
fakeWorktree(WS)
mkdirSync(OUTSIDE)
mkdirSync(PI)
process.env.DIFF_STREAM_PI_SESSIONS = PI
const GOD = join(root, 'home-god', '.orca', 'bots', 'god') // the one extra root, a plain folder
process.env.DIFF_STREAM_EXTRA_ROOTS = GOD
for (const d of ['bin', 'state', 'specs', '.router-state', 'node_modules/x']) mkdirSync(join(GOD, d), { recursive: true })
mkdirSync(join(root, 'home-god', '.orca', 'bots', 'retro'), { recursive: true })
mkdirSync(join(root, 'home-god', 'tmp'), { recursive: true })
process.env.DIFF_STREAM_WATCH = '0' // the watcher has its own tests (watch.test.ts, watch-feed.test.ts)
const main = await import('./worker.ts')

/** A repo with one commit and a linked worktree of it, which is what Orca makes: only that is a dedicated workspace. */
function linkedRepo(name: string, files: Record<string, string>): string {
  const base = join(root, `${name}-main`)
  mkdirSync(base)
  const g = (...a: string[]) => execFileSync('git', ['-C', base, '-c', 'user.email=t@t', '-c', 'user.name=t', ...a])
  g('init', '-q')
  for (const [f, c] of Object.entries(files)) writeFileSync(join(base, f), c)
  g('add', '.')
  g('commit', '-qm', 'init')
  const wt = join(root, name)
  g('worktree', 'add', '-q', '-b', `b-${name}`, wt)
  return realpathSync(wt)
}
/** A folder that looks like a linked worktree (a .git file), for tests that never run git. */
function fakeWorktree(dir: string): void {
  mkdirSync(dir, { recursive: true })
  writeFileSync(join(dir, '.git'), 'gitdir: /nonexistent\n')
}
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAEklEQVR4nGP4z8CAFWEXHbQSACj/P8Fu7N9hAAAAAElFTkSuQmCC'
const wsId = `repo::${WS}`
function host(storage: Record<string, never> = {}, agent = 'claude') {
  return mockHost({
    storage,
    results: {
      'workspace.list': { workspaces: [{ id: 'w1', kind: 'worktree', name: 'ws', path: WS, branch: null, hostId: 'local' }], truncated: false },
      'agents.list': { agents: [{ terminalId: 'term_a', title: 'agy', agent, state: 'working', stateStartedAt: 0 }] }
    }
  })
}
type E = { file: string; kind: string; added: number; removed: number; patch: string; source: string; redacted?: boolean; id: string; hasImage?: boolean; workspacePath: string }
const entries = async (w: { request: (n: string, i?: never) => Promise<unknown> }) =>
  ((await w.request('stream.list')) as { entries: E[] }).entries
const edit = (file: string, lines: string[], tool = 'Edit') => ({
  agent: 'claude', workspaceId: wsId, terminalId: 'term_c', tool,
  input: { file_path: file, old_string: 'a', new_string: 'b' },
  output: { structuredPatch: [{ oldStart: 1, oldLines: 1, newStart: 1, newLines: 1, lines }] }
})

test('a hooked edit streams to panels in one batch, relative to its workspace', async () => {
  const w = await mountWorker(main, { host: host() })
  await w.hooks.fire('agent.tool.after', edit(join(WS, 'src/a.ts'), ['-const a = 1', '+const a = 2']))
  await sleep(400)
  const batch = w.posts.find((p) => p.event === 'stream.entries')?.payload as { entries: E[] }
  assert.equal(batch.entries.length, 1)
  assert.equal(batch.entries[0].file, 'src/a.ts')
  assert.deepEqual([batch.entries[0].kind, batch.entries[0].added, batch.entries[0].removed], ['code', 1, 1])
  assert.deepEqual(w.refusals, [])
  await w.deactivate()
})

test('secret files, files outside every workspace, and secret values never reach the stream', async () => {
  const h = host()
  const w = await mountWorker(main, { host: h })
  await w.hooks.fire('agent.tool.after', edit(join(WS, '.env'), ['-A=1', '+API_TOKEN=abcdefghijkl']))
  await w.hooks.fire('agent.tool.after', edit(join(WS, 'certs/server.pem'), ['+x']))
  await w.hooks.fire('agent.tool.after', edit(join(OUTSIDE, 'b.ts'), ['+x']))
  await w.hooks.fire('agent.tool.after', edit(join(WS, 'cfg.ts'), ['+const key = "sk-ant-api03-zzzzzzzzzzzzzzzzzzzzzz"']))
  await sleep(400)
  const list = await entries(w)
  assert.deepEqual(list.map((e) => e.file), ['cfg.ts'])
  assert.equal(list[0].redacted, true)
  await w.deactivate()
  const stored = JSON.stringify(h.data().storage)
  assert.ok(!stored.includes('zzzzzzzzzzzzzzzzzzzzzz') && !stored.includes('abcdefghijkl') && !stored.includes('server.pem'))
})

test('a worker restart keeps every entry once, and the same edit from two sources shows once', async () => {
  const h = host()
  const w = await mountWorker(main, { host: h })
  await w.hooks.fire('agent.tool.after', edit(join(WS, 'r.ts'), ['-x', '+y']))
  await w.hooks.fire('agent.tool.after', edit(join(WS, 'r.ts'), [' ctx', '-x', '+y', ' ctx'], 'MultiEdit'))
  await sleep(400)
  assert.equal((await entries(w)).length, 1)
  await w.deactivate()
  const w2 = await mountWorker(main, { host: mockHost({ storage: h.data().storage as never, results: { 'workspace.list': { workspaces: [{ id: 'w1', kind: 'worktree', name: 'ws', path: WS, branch: null, hostId: 'local' }], truncated: false } } }) })
  const again = await entries(w2)
  assert.deepEqual(again.map((e) => e.file), ['r.ts'])
  await w2.hooks.fire('agent.tool.after', edit(join(WS, 'r.ts'), ['-x', '+y']))
  await sleep(400)
  assert.equal((await entries(w2)).length, 1)
  await w2.deactivate()
})

test('Pi: tails the session file, carries viewed images, and resumes after a restart without loss', async () => {
  const dir = join(PI, piSessionDirName(WS))
  mkdirSync(dir, { recursive: true })
  const sid = '01a23b75-749a-77e4-86d9-89254d30024d'
  const file = join(dir, `2026-12-03T10-31-23-035Z_${sid}.jsonl`)
  const line = (o: unknown) => appendFileSync(file, JSON.stringify(o) + '\n')
  writeFileSync(file, JSON.stringify({ type: 'session', cwd: WS }) + '\n')
  const call = (id: string, name: string, args: unknown) => line({ type: 'message', message: { role: 'assistant', content: [{ type: 'toolCall', id, name, arguments: args }] } })
  const result = (id: string, name: string, extra: unknown) => line({ type: 'message', message: { role: 'toolResult', toolCallId: id, toolName: name, ...(extra as object) } })
  const h = host({}, 'pi')
  const w = await mountWorker(main, { host: h })
  const status = (state: 'working' | 'done') =>
    w.emit('agent.status.changed', { workspaceId: wsId, paneKey: 'p:1', terminalId: 'term_p', state, receivedAt: Date.now(), sessionId: sid })
  await status('working') // opens the tail at the end: history before the plugin is not replayed
  call('c1', 'edit', { path: join(WS, 'p.ts'), edits: [{ oldText: 'x + 1', newText: 'x + 2' }] })
  result('c1', 'edit', { content: [], details: { patch: `--- ${WS}/p.ts\n+++ ${WS}/p.ts\n@@ -1,2 +1,2 @@\n def f(x):\n-    return x + 1\n+    return x + 2\n` } })
  call('c2', 'read', { path: join(WS, 'red.png') })
  result('c2', 'read', { content: [{ type: 'image', mimeType: 'image/png', data: PNG }] })
  await status('done')
  await sleep(400)
  let list = await entries(w)
  assert.deepEqual(list.map((e) => [e.source, e.kind, e.file]), [['pi-session', 'image', 'red.png'], ['pi-session', 'code', 'p.ts']])
  const img = (await w.request('stream.image', { id: list[0].id } as never)) as { chunk: string; total: number }
  assert.equal(img.chunk, `data:image/png;base64,${PNG}`)
  assert.deepEqual(await w.request('stream.thumb', { id: list[0].id, data: `data:image/jpeg;base64,${PNG}` } as never), { stored: true })
  assert.deepEqual(await w.request('stream.thumb', { id: list[0].id, data: 'data:text/html;base64,AAAA' } as never), { stored: false })
  await w.deactivate()
  // While the worker is stopped the agent keeps working; the call is made before, its result after.
  call('c3', 'write', { path: join(WS, 'notes.md'), content: 'hello\n' })
  const h2 = mockHost({ storage: h.data().storage as never, results: { 'workspace.list': { workspaces: [{ id: 'w1', kind: 'worktree', name: 'ws', path: WS, branch: null, hostId: 'local' }], truncated: false } } })
  const w2 = await mountWorker(main, { host: h2 })
  result('c3', 'write', { content: [] })
  await w2.emit('agent.status.changed', { workspaceId: wsId, paneKey: 'p:1', terminalId: 'term_p', state: 'done', receivedAt: Date.now(), sessionId: sid })
  await sleep(400)
  list = await entries(w2)
  assert.deepEqual(list.map((e) => e.file), ['notes.md', 'red.png', 'p.ts'])
  assert.equal(((await w2.request('stream.getThumb', { id: list[1].id } as never)) as { data: string }).data, `data:image/jpeg;base64,${PNG}`)
  await w2.deactivate()
})

test('Antigravity: a finished turn streams the workspace git diff, without secret files', async () => {
  const repo = linkedRepo('repo', { 'g.py': 'def g():\n    return 1\n' })
  const h = mockHost({
    results: {
      'workspace.list': { workspaces: [{ id: 'w2', kind: 'worktree', name: 'repo', path: repo, branch: 'main', hostId: 'local' }], truncated: false },
      'agents.list': { agents: [{ terminalId: 'term_a', title: 'agy', agent: 'antigravity', state: 'working', stateStartedAt: 0 }] }
    }
  })
  const w = await mountWorker(main, { host: h })
  const status = (state: 'working' | 'done') =>
    w.emit('agent.status.changed', { workspaceId: `r::${repo}`, workspaceListId: 'w2', paneKey: 'agy:1', terminalId: 'term_a', state, receivedAt: Date.now() })
  await status('working')
  writeFileSync(join(repo, 'g.py'), 'def g():\n    return 2\n')
  writeFileSync(join(repo, '.env'), 'SECRET=abcdefghijk\n')
  writeFileSync(join(repo, 'n.md'), '# notes\n')
  await status('done')
  await sleep(400)
  const list = await entries(w)
  assert.deepEqual(list.map((e) => [e.source, e.file, e.added, e.removed]).sort(), [['git', 'g.py', 1, 1], ['git', 'n.md', 1, 0]])
  // no change in the next turn, no new entries
  await status('working')
  await status('done')
  assert.equal((await entries(w)).length, 2)
  await w.deactivate()
})

const piLines = (file: string) => {
  const line = (o: unknown) => appendFileSync(file, JSON.stringify(o) + '\n')
  return {
    line,
    edit(id: string, path: string, oldText: string, newText: string, at?: number) {
      const ts = at === undefined ? {} : { timestamp: new Date(at).toISOString() }
      line({ type: 'message', ...ts, message: { role: 'assistant', content: [{ type: 'toolCall', id, name: 'edit', arguments: { path, edits: [{ oldText, newText }] } }] } })
      line({ type: 'message', ...ts, message: { role: 'toolResult', toolCallId: id, toolName: 'edit', content: [], details: {} } })
    },
    bash(id: string, command: string) {
      line({ type: 'message', message: { role: 'assistant', content: [{ type: 'toolCall', id, name: 'bash', arguments: { command } }] } })
      line({ type: 'message', message: { role: 'toolResult', toolCallId: id, toolName: 'bash', content: [{ type: 'text', text: 'ok' }] } })
    }
  }
}

test('Pi backfill: the last 24 hours of a session show at their own times, once, across restarts', async () => {
  const ws = join(root, 'ws-backfill')
  fakeWorktree(ws)
  const dir = join(PI, piSessionDirName(ws))
  mkdirSync(dir, { recursive: true })
  const sid = '01a23b75-0000-77e4-86d9-89254d30aaaa'
  const file = join(dir, `2026-12-03T10-31-23-035Z_${sid}.jsonl`)
  writeFileSync(file, JSON.stringify({ type: 'session', cwd: ws, timestamp: new Date().toISOString() }) + '\n')
  const pi = piLines(file)
  const now = Date.now()
  const H = 3600_000
  pi.edit('o1', join(ws, 'old.ts'), 'a', 'b', now - 30 * H) // past the window
  pi.edit('c1', join(ws, 'one.ts'), 'x = 1', 'x = 2', now - 5 * H)
  pi.edit('c2', join(ws, 'two.ts'), 'y = 1', 'y = 2', now - 1 * H)
  pi.edit('n1', join(ws, 'untimed.ts'), 'q', 'r') // no time written: cannot be placed, left out
  const results = { 'workspace.list': { workspaces: [{ id: 'w9', kind: 'worktree', name: 'ws', path: ws, branch: null, hostId: 'local' }], truncated: false } }
  const h = mockHost({ results })
  const w = await mountWorker(main, { host: h })
  const list = await entries(w)
  assert.deepEqual(list.map((e) => e.file), ['two.ts', 'one.ts'])
  assert.deepEqual(list.map((e) => (e as unknown as { at: number }).at), [now - 1 * H, now - 5 * H])
  assert.ok(list.every((e) => e.source === 'pi-session'))
  // the live tail goes on from the end of the file
  pi.edit('c3', join(ws, 'three.ts'), 'z = 1', 'z = 2')
  await sleep(2300)
  assert.deepEqual((await entries(w)).map((e) => e.file), ['three.ts', 'two.ts', 'one.ts'])
  await w.deactivate()
  // restart with the stored offsets and backfill marker: nothing repeats
  assert.ok('pi:backfilled' in (h.data().storage as object))
  const w2 = await mountWorker(main, { host: mockHost({ results, storage: h.data().storage as never }) })
  assert.deepEqual((await entries(w2)).map((e) => e.file), ['three.ts', 'two.ts', 'one.ts'])
  await w2.deactivate()
})

test('Pi backfill: a restart that lost its offsets and marker still shows each change once', async () => {
  const ws = join(root, 'ws-backfill2')
  fakeWorktree(ws)
  const dir = join(PI, piSessionDirName(ws))
  mkdirSync(dir, { recursive: true })
  const file = join(dir, '2026-12-03T10-31-23-035Z_01a23b75-0000-77e4-86d9-89254d30bbbb.jsonl')
  writeFileSync(file, JSON.stringify({ type: 'session', cwd: ws }) + '\n')
  const pi = piLines(file)
  pi.edit('c1', join(ws, 'a.ts'), 'a = 1', 'a = 2', Date.now() - 3600_000)
  pi.edit('c2', join(ws, 'b.ts'), 'b = 1', 'b = 2', Date.now() - 1800_000)
  const results = { 'workspace.list': { workspaces: [{ id: 'w8', kind: 'worktree', name: 'ws', path: ws, branch: null, hostId: 'local' }], truncated: false } }
  const h = mockHost({ results })
  const w = await mountWorker(main, { host: h })
  assert.equal((await entries(w)).length, 2)
  await w.deactivate()
  const storage = { ...(h.data().storage as Record<string, never>) }
  delete storage['pi:backfilled']
  delete storage['pi:offsets']
  const w2 = await mountWorker(main, { host: mockHost({ results, storage }) })
  assert.deepEqual((await entries(w2)).map((e) => e.file), ['b.ts', 'a.ts'])
  await w2.deactivate()
})

test('every agent: a turn end shows what bash changed, and not what a tool entry already showed', async () => {
  const repo = linkedRepo('repo-pi', { 'a.py': 'def a():\n    return 1\n', 'b.py': 'def b():\n    return 1\n' })
  const dir = join(PI, piSessionDirName(repo))
  mkdirSync(dir, { recursive: true })
  const sid = '01a23b75-0000-77e4-86d9-89254d30cccc'
  const file = join(dir, `2026-12-03T10-31-23-035Z_${sid}.jsonl`)
  writeFileSync(file, JSON.stringify({ type: 'session', cwd: repo }) + '\n')
  const pi = piLines(file)
  const h = mockHost({
    results: {
      'workspace.list': { workspaces: [{ id: 'w7', kind: 'worktree', name: 'repo', path: repo, branch: 'main', hostId: 'local' }], truncated: false },
      'agents.list': { agents: [{ terminalId: 'term_pi', title: 'pi', agent: 'pi', state: 'working', stateStartedAt: 0 }] }
    }
  })
  const w = await mountWorker(main, { host: h })
  const status = (state: 'working' | 'done' | 'waiting') =>
    w.emit('agent.status.changed', { workspaceId: `r::${repo}`, workspaceListId: 'w7', paneKey: 'pi:1', terminalId: 'term_pi', state, receivedAt: Date.now(), sessionId: sid })
  const shape = async () => (await entries(w)).map((e) => [e.source, e.file, e.added, e.removed])
  // turn 1: the edit tool changes a.py; a bash sed changes b.py
  await status('working')
  pi.edit('c1', join(repo, 'a.py'), '    return 1', '    return 2')
  writeFileSync(join(repo, 'a.py'), 'def a():\n    return 2\n')
  pi.bash('b1', "sed -i '' 's/return 1/return 2/' b.py")
  writeFileSync(join(repo, 'b.py'), 'def b():\n    return 2\n')
  await status('waiting')
  await sleep(400)
  assert.deepEqual((await shape()).sort(), [['git', 'b.py', 1, 1], ['pi-session', 'a.py', 1, 1]])
  // a second end of the same turn, nothing changed: nothing new
  await status('working')
  await status('done')
  assert.equal((await entries(w)).length, 2)
  // turn 2: bash adds a line to a.py, a file the edit tool also touched earlier: it shows
  await status('working')
  writeFileSync(join(repo, 'a.py'), 'def a():\n    return 2\n\n\ndef c():\n    return 3\n')
  await status('done')
  await sleep(400)
  const list = await entries(w)
  assert.equal(list.length, 3)
  assert.equal(list[0].source, 'git')
  assert.equal(list[0].file, 'a.py')
  await w.deactivate()
})

test('a hooked agent: its Edit shows once, and a script run in the same turn shows through git', async () => {
  const repo = linkedRepo('repo-hook', { 'h.ts': 'export const h = 1\n', 'k.ts': 'export const k = 1\n' })
  writeFileSync(join(repo, 'h.ts'), 'export const h = 1\nexport const pre = 0\n') // dirty before the turn: its git diff differs from the tool's
  const h = mockHost({
    results: {
      'workspace.list': { workspaces: [{ id: 'w6', kind: 'worktree', name: 'repo', path: repo, branch: 'main', hostId: 'local' }], truncated: false },
      'agents.list': { agents: [{ terminalId: 'term_c', title: 'claude', agent: 'claude', state: 'working', stateStartedAt: 0 }] }
    }
  })
  const w = await mountWorker(main, { host: h })
  const status = (state: 'working' | 'done') =>
    w.emit('agent.status.changed', { workspaceId: `r::${repo}`, workspaceListId: 'w6', paneKey: 'c:1', terminalId: 'term_c', state, receivedAt: Date.now() })
  await status('working')
  await w.hooks.fire('agent.tool.after', { ...edit(join(repo, 'h.ts'), ['-export const h = 1', '+export const h = 2']), workspaceId: `r::${repo}`, terminalId: 'term_c' })
  writeFileSync(join(repo, 'h.ts'), 'export const h = 2\nexport const pre = 0\n')
  writeFileSync(join(repo, 'k.ts'), 'export const k = 2\n') // a script, no tool call
  await status('done')
  await sleep(400)
  assert.deepEqual((await entries(w)).map((e) => [e.source, e.file]).sort(), [['git', 'k.ts'], ['hook', 'h.ts']])
  await w.deactivate()
})

const wl = (...rows: { id: string; kind: 'worktree' | 'folder'; path: string }[]) => ({
  'workspace.list': { workspaces: rows.map((r) => ({ name: r.id, branch: null, hostId: 'local', ...r })), truncated: false }
})

test('scope: only a dedicated workspace shows; the home folder, a repo checkout and a symlink out are ignored', async () => {
  const home = join(root, 'home-ctx')
  mkdirSync(join(home, 'tmp'), { recursive: true })
  mkdirSync(join(home, '.orca/bots'), { recursive: true })
  const checkout = join(root, 'checkout') // a repo's own checkout: .git is a folder
  mkdirSync(join(checkout, '.git'), { recursive: true })
  const wt = join(root, 'wt-scope')
  fakeWorktree(wt)
  mkdirSync(join(wt, 'src'))
  symlinkSync(join(home, 'tmp'), join(wt, 'link-out')) // inside the worktree by name, outside by real path
  symlinkSync(join(wt, 'src'), join(wt, 'link-in'))
  const h = mockHost({ results: wl({ id: 'home', kind: 'folder', path: home }, { id: 'co', kind: 'worktree', path: checkout }, { id: 'wt', kind: 'worktree', path: wt }) })
  const w = await mountWorker(main, { host: h })
  const fire = (file: string, workspaceId: string) => w.hooks.fire('agent.tool.after', { ...edit(file, ['-a', '+b']), workspaceId })
  await fire(join(home, 'tmp/probe.ts'), `folder:home`) // ~/tmp probe
  await fire(join(home, '.orca/bots/memory.ts'), `folder:home`)
  await fire(join(checkout, 'main.ts'), `r::${checkout}`)
  await fire(join(wt, 'link-out/probe.ts'), `r::${wt}`) // symlink out of the worktree
  await fire(join(wt, 'link-out/new-file.ts'), `r::${wt}`) // through the link, not created yet
  await fire(join(wt, 'src/kept.ts'), `r::${wt}`)
  await fire(join(wt, 'link-in/via-link.ts'), `r::${wt}`) // a link that stays inside
  await fire(join(wt, 'brand-new/deep/file.ts'), `r::${wt}`) // a path that does not exist yet
  await sleep(400)
  assert.deepEqual((await entries(w)).map((e) => e.file).sort(), ['brand-new/deep/file.ts', 'link-in/via-link.ts', 'src/kept.ts'])
  await w.deactivate()
})

test('scope: entries stored before the rule that no longer qualify are dropped once at start', async () => {
  const home = join(root, 'home-old')
  mkdirSync(join(home, 'tmp'), { recursive: true })
  const wt = join(root, 'wt-old')
  fakeWorktree(wt)
  const row = (id: string, absFile: string, workspacePath: string, at: number) => ({
    id, at, agent: 'pi', source: 'pi-session', workspaceId: null, workspacePath, terminalId: null, file: absFile.slice(workspacePath.length + 1), absFile,
    kind: 'code', patch: '--- a/f\n+++ b/f\n@@ -1 +1 @@\n-a\n+b\n', added: 1, removed: 1, key: id
  })
  const now = Date.now()
  const storage = { 'page:0': [row('old2', join(wt, 'x.ts'), wt, now - 2000), row('old1', join(home, 'tmp/probe.txt'), home, now - 1000)], meta: { pages: 1, lastReadAt: 0, version: 2 } }
  const h = mockHost({ results: wl({ id: 'home', kind: 'folder', path: home }, { id: 'wt', kind: 'worktree', path: wt }), storage: storage as never })
  const w = await mountWorker(main, { host: h })
  assert.deepEqual((await entries(w)).map((e) => e.id), ['old2'])
  await w.deactivate()
  assert.equal((h.data().storage as { meta: { scope: number } }).meta.scope, 1)
  assert.equal(JSON.stringify(h.data().storage['page:0']).includes('probe.txt'), false)
})

test('scope: the Pi backfill ignores a session of the home folder and files outside the worktree', async () => {
  const home = join(root, 'home-bf')
  mkdirSync(join(home, 'tmp'), { recursive: true })
  const wt = join(root, 'wt-bf')
  fakeWorktree(wt)
  const mk = (cwd: string, edits: [string, string][]) => {
    const dir = join(PI, piSessionDirName(cwd))
    mkdirSync(dir, { recursive: true })
    const file = join(dir, `2026-12-03T10-31-23-035Z_01a23b75-0000-77e4-86d9-89254d30${cwd.length.toString(16).padStart(4, '0')}.jsonl`)
    writeFileSync(file, JSON.stringify({ type: 'session', cwd }) + '\n')
    const pi = piLines(file)
    edits.forEach(([f, id], i) => pi.edit(id, f, 'a', 'b', Date.now() - (i + 1) * 60_000))
  }
  mk(home, [[join(home, 'tmp/h.ts'), 'h1']])
  mk(wt, [[join(wt, 'in.ts'), 'w1'], [join(home, 'tmp/out.ts'), 'w2']])
  const w = await mountWorker(main, { host: mockHost({ results: wl({ id: 'home', kind: 'folder', path: home }, { id: 'wt', kind: 'worktree', path: wt }) }) })
  assert.deepEqual((await entries(w)).map((e) => e.file), ['in.ts'])
  await w.deactivate()
})

test('scope: the git fallback does not run in a repo checkout or a folder', async () => {
  const base = join(root, 'plain-checkout')
  mkdirSync(base)
  const g = (...a: string[]) => execFileSync('git', ['-C', base, '-c', 'user.email=t@t', '-c', 'user.name=t', ...a])
  g('init', '-q')
  writeFileSync(join(base, 'a.ts'), 'export const a = 1\n')
  g('add', '.')
  g('commit', '-qm', 'init')
  const w = await mountWorker(main, { host: mockHost({ results: wl({ id: 'co', kind: 'worktree', path: base }) }) })
  const status = (state: 'working' | 'done') => w.emit('agent.status.changed', { workspaceId: `r::${base}`, paneKey: 'x:1', terminalId: 'term_x', state, receivedAt: Date.now() })
  await status('working')
  writeFileSync(join(base, 'a.ts'), 'export const a = 2\n')
  await status('done')
  await sleep(300)
  assert.equal((await entries(w)).length, 0)
  await w.deactivate()
})

test('stream.list answers in pieces under 1 MiB and together they hold the whole stream', async () => {
  const w = await mountWorker(main, { host: host() })
  const big = (i: number) => Array.from({ length: 260 }, (_, n) => `+line ${i} ${n} ${'x'.repeat(100)}`)
  for (let i = 0; i < 120; i++) await w.hooks.fire('agent.tool.after', edit(join(WS, `big-${i}.ts`), big(i)))
  await sleep(400)
  const ids: string[] = []
  let offset = 0
  let answers = 0
  let total = 0
  for (;;) {
    const r = (await w.request('stream.list', { offset } as never)) as { entries: { id: string }[]; next: number | null; total: number }
    assert.ok(Buffer.byteLength(JSON.stringify(r)) < 1024 * 1024, 'one answer fits what Orca allows a panel')
    ids.push(...r.entries.map((e) => e.id))
    total = r.total
    answers++
    if (r.next === null) break
    offset = r.next
  }
  assert.ok(answers > 1, 'the stream needed more than one answer')
  assert.ok(total > 60) // the stream keeps 3 MB, so not every one of the 120 big entries stays
  assert.equal(new Set(ids).size, total)
  await w.deactivate()
})

test('extra root: ~/.orca/bots/god files show, everything else outside a worktree stays ignored', async () => {
  const home = join(root, 'home-god')
  const wt = join(root, 'wt-god')
  fakeWorktree(wt)
  const elsewhere = join(root, 'elsewhere')
  mkdirSync(elsewhere)
  symlinkSync(elsewhere, join(GOD, 'link-out'))
  symlinkSync(join(GOD, 'bin'), join(GOD, 'link-in'))
  const w = await mountWorker(main, { host: mockHost({ results: wl({ id: 'home', kind: 'folder', path: home }, { id: 'wt', kind: 'worktree', path: wt }) }) })
  // a worker in a dedicated worktree edits god's files by absolute path, and another folder context edits them too
  const fire = (file: string, workspaceId = `r::${wt}`) => w.hooks.fire('agent.tool.after', { ...edit(file, ['-a', '+b']), workspaceId })
  await fire(join(GOD, 'bin/queue.mjs'))
  await fire(join(GOD, '.pi/router/core.mjs'), 'folder:god')
  await fire(join(GOD, 'link-in/via.mjs'))
  await fire(join(root, 'home-god', '.orca/bots/retro/memory.md')) // another bot folder
  await fire(join(home, 'tmp/probe.ts'))
  await fire(join(GOD, 'state/queue.json'))
  await fire(join(GOD, '.router-state/x.ts'))
  await fire(join(GOD, 'specs/s.ts'))
  await fire(join(GOD, 'SOUL.md.pre-soul33-20261203'))
  await fire(join(GOD, 'bin/old.mjs.pre-fix-20261203'))
  await fire(join(GOD, 'node_modules/x/i.ts'))
  await fire(join(GOD, 'bin/run.log'))
  await fire(join(GOD, 'link-out/probe.ts')) // symlink out of the root
  await fire(join(wt, 'src/kept.ts'))
  await sleep(400)
  const list = await entries(w)
  assert.deepEqual(list.map((e) => e.file).sort(), ['.pi/router/core.mjs', 'bin/queue.mjs', 'link-in/via.mjs', 'src/kept.ts'])
  assert.deepEqual(list.filter((e) => e.workspacePath === GOD).length, 3)
  await w.deactivate()
})

test('extra root: the 24 h backfill covers it, reads again once when the roots changed, and repeats nothing', async () => {
  const wt = join(root, 'wt-god-bf')
  fakeWorktree(wt)
  const dir = join(PI, piSessionDirName(wt))
  mkdirSync(dir, { recursive: true })
  const file = join(dir, '2026-12-03T10-31-23-035Z_01a23b75-0000-77e4-86d9-89254d30eeee.jsonl')
  writeFileSync(file, JSON.stringify({ type: 'session', cwd: wt }) + '\n')
  const pi = piLines(file)
  const now = Date.now()
  pi.edit('g1', join(GOD, 'bin/queue.mjs'), 'a = 1', 'a = 2', now - 3600_000)
  pi.edit('g2', join(GOD, 'state/queue.json'), 'x', 'y', now - 3000_000)
  pi.edit('g3', join(wt, 'in.ts'), 'q', 'r', now - 2000_000)
  const results = wl({ id: 'wt', kind: 'worktree', path: wt })
  const h = mockHost({ results })
  const w = await mountWorker(main, { host: h })
  assert.deepEqual((await entries(w)).map((e) => e.file), ['in.ts', 'bin/queue.mjs'])
  await w.deactivate()
  // storage as 0.3.2 left it: a backfill marker made before any extra root (no roots in meta), the god edit never read
  const storage = { ...(h.data().storage as Record<string, never>) } as Record<string, any>
  storage['page:0'] = (storage['page:0'] as { file: string }[]).filter((e) => e.file !== 'bin/queue.mjs')
  const { roots: _roots, ...meta } = storage.meta
  storage.meta = meta
  const h2 = mockHost({ results, storage: storage as never })
  const w2 = await mountWorker(main, { host: h2 })
  assert.deepEqual((await entries(w2)).map((e) => e.file), ['in.ts', 'bin/queue.mjs'], 'the god edit is found, in.ts is not repeated')
  await w2.deactivate()
  const w2Storage = h2.data().storage
  // and with the marker now made for these roots, a restart reads nothing again
  const w3 = await mountWorker(main, { host: mockHost({ results, storage: w2Storage as never }) })
  assert.equal((await entries(w3)).length, 2)
  assert.equal(((w2Storage as Record<string, { roots: string }>).meta).roots.endsWith('/god'), true)
  await w3.deactivate()
})

test('clear empties the stream and its storage', async () => {
  const h = host()
  const w = await mountWorker(main, { host: h })
  await w.hooks.fire('agent.tool.after', edit(join(WS, 'c.ts'), ['-q', '+z']))
  await sleep(400)
  await w.request('stream.clear')
  assert.equal((await entries(w)).length, 0)
  await w.deactivate()
  assert.ok(!Object.keys(h.data().storage).some((k) => k.startsWith('page:') || k.startsWith('thumb:')))
})

test('many workspaces at once, and images over the size cap are refused', async () => {
  const paths = Array.from({ length: 8 }, (_, i) => join(root, `many-${i}`))
  for (const p of paths) fakeWorktree(p)
  const big = join(paths[0], 'huge.png')
  writeFileSync(big, Buffer.alloc(6 * 1024 * 1024))
  const w = await mountWorker(main, {
    host: mockHost({
      results: {
        'workspace.list': {
          workspaces: paths.map((p, i) => ({ id: `m${i}`, kind: 'worktree', name: `m${i}`, path: p, branch: null, hostId: 'local' })),
          truncated: false
        }
      }
    })
  })
  for (const p of paths) await w.hooks.fire('agent.tool.after', { ...edit(join(p, 'x.ts'), ['-1', '+2']), workspaceId: `r::${p}` })
  await w.hooks.fire('agent.tool.after', { agent: 'claude', workspaceId: `r::${paths[0]}`, tool: 'Read', input: { file_path: big }, output: { type: 'text' } })
  await sleep(400)
  const list = await entries(w)
  assert.equal(new Set(list.filter((e) => e.kind === 'code').map((e) => e.workspacePath)).size, 8)
  const huge = list.find((e) => e.hasImage)!
  assert.deepEqual(await w.request('stream.image', { id: huge.id } as never), { missing: true, tooLarge: true })
  await w.deactivate()
})
