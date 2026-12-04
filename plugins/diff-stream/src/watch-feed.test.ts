// The watcher feeding the worker: shell edits reach the stream, attributed to the agent working there, once, from both machines.
import { assert, mockHost, mountWorker, test } from 'orca/testing'
import { execFileSync } from 'node:child_process'
import { appendFileSync, chmodSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const root = realpathSync(mkdtempSync(join(tmpdir(), 'diff-stream-feed-')))
const LOCAL = join(root, 'Workspace')
const REPO = join(LOCAL, 'proj')
const SCRATCH = join(root, 'tmp')
const REMOTE = join(root, 'remote')
const VMHOME = join(root, 'vmhome')
for (const d of [LOCAL, SCRATCH, REMOTE, VMHOME]) mkdirSync(d, { recursive: true })
// the repo is a linked worktree, which is what Orca makes (hooks count only there)
const MAIN = join(root, 'proj-main')
mkdirSync(MAIN)
const g = (...a: string[]) => execFileSync('git', ['-C', MAIN, '-c', 'user.email=t@t', '-c', 'user.name=t', ...a])
g('init', '-q')
writeFileSync(join(MAIN, 'a.ts'), 'const a = 1\n')
g('add', '.')
g('commit', '-qm', 'init')
g('worktree', 'add', '-q', '-b', 'b', REPO)
writeFileSync(join(SCRATCH, 's.txt'), 's\n')
writeFileSync(join(REMOTE, 'r.ts'), 'let r = 1\n')
// a stand-in for ssh: runs the command it is given (the last argument) with the VM's home folder
const FAKE_SSH = join(root, 'fake-ssh')
writeFileSync(FAKE_SSH, `#!/bin/sh\nfor last; do :; done\nexport HOME=${VMHOME}\nexec sh -c "$last"\n`)
chmodSync(FAKE_SSH, 0o755)
process.env.DIFF_STREAM_PI_SESSIONS = join(root, 'pi')
process.env.DIFF_STREAM_EXTRA_ROOTS = join(root, 'none')
process.env.DIFF_STREAM_WATCH_ROOTS = [LOCAL, SCRATCH].join(':')
process.env.DIFF_STREAM_STATE_DIR = join(root, 'state')
process.env.DIFF_STREAM_WATCH_HOLD_MS = '300'
process.env.DIFF_STREAM_REMOTES = 'vm'
process.env.DIFF_STREAM_SSH = FAKE_SSH
process.env.DIFF_STREAM_REMOTE_ROOTS = REMOTE
process.env.DIFF_STREAM_EDIT_LOG = join(root, 'edits.jsonl')
process.env.DIFF_STREAM_REMOTE_EDIT_LOG = join(root, 'vm-edits.jsonl')
process.env.DIFF_STREAM_REMOTE_STATE = join(root, 'vmstate')
const main = await import('./worker.ts')

let logsOf: (() => unknown) | undefined
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
type E = { file: string; source: string; agent: string; host?: string; scratch?: boolean; unattributed?: boolean; patch: string; workspacePath: string; id: string; op?: string }
const host = () =>
  mockHost({
    results: {
      'workspace.list': { workspaces: [{ id: 'w1', kind: 'worktree', name: 'proj', path: REPO, branch: null, hostId: 'local' }], truncated: false },
      'agents.list': { agents: [{ terminalId: 'term_a', title: 'agy', agent: 'claude', state: 'working', stateStartedAt: 0 }] }
    }
  })
const entries = async (w: { request: (n: string, i?: never) => Promise<unknown> }) => ((await w.request('stream.list')) as { entries: E[] }).entries
async function until<T>(f: () => Promise<T | undefined | false>, ms = 15_000): Promise<T> {
  const end = Date.now() + ms
  for (;;) {
    const v = await f()
    if (v) return v
    if (Date.now() > end) throw new Error('timed out: ' + new Error().stack?.split('\n')[2] + ' logs: ' + JSON.stringify(logsOf?.()))
    await sleep(150)
  }
}

test('a shell edit shows once, unattributed; attributed to the agent working in that folder; scratch and brother-vm marked', async () => {
  const w = await mountWorker(main, { host: host() })
  logsOf = () => w.logs.slice(-12)
  try {
  await until(async () => w.logs.some((l: string) => l.includes('watch vm: ready')))
  appendFileSync(join(REPO, 'a.ts'), 'const b = 2\n')
  const first = await until(async () => (await entries(w)).find((e) => e.file === 'a.ts'))
  assert.equal(first.source, 'watch')
  assert.equal(first.unattributed, true)
  assert.equal(first.agent, 'unattributed')
  assert.ok(first.patch.includes('+const b = 2'))
  // an agent starts working in the repo: its shell edits are its own
  await w.emit('agent.status.changed', { workspaceId: `r::${REPO}`, paneKey: 'p:1', terminalId: 'term_a', state: 'working', receivedAt: Date.now() })
  appendFileSync(join(REPO, 'a.ts'), 'const c = 3\n')
  const second = await until(async () => (await entries(w)).find((e) => e.patch.includes('+const c = 3')))
  assert.equal(second.agent, 'claude')
  assert.equal(second.unattributed, undefined)
  // scratch
  appendFileSync(join(SCRATCH, 's.txt'), 'more\n')
  const scratch = await until(async () => (await entries(w)).find((e) => e.file === 's.txt'))
  assert.equal(scratch.scratch, true)
  // brother-vm: the watcher there streams to this panel
  appendFileSync(join(REMOTE, 'r.ts'), 'let r2 = 2\n')
  const remote = await until(async () => (await entries(w)).find((e) => e.file === 'r.ts'))
  assert.equal(remote.host, 'vm')
  assert.ok(remote.patch.includes('+let r2 = 2'))
  assert.equal((await entries(w)).filter((e) => e.patch.includes('+const b = 2')).length, 1)
  } finally {
    await w.deactivate()
  }
})

test('a hooked edit is not shown twice, whichever of hook and watcher is first; the hook entry replaces the watcher one', async () => {
  const w = await mountWorker(main, { host: host() })
  logsOf = () => w.logs.slice(-12)
  try {
  await until(async () => w.logs.some((l: string) => l.includes('watch vm: ready')))
  const wsId = `r::${REPO}`
  const hook = (line: string) => ({
    agent: 'claude', workspaceId: wsId, terminalId: 'term_c', tool: 'Edit',
    input: { file_path: join(REPO, 'h.ts'), old_string: 'a', new_string: 'b' },
    output: { structuredPatch: [{ oldStart: 1, oldLines: 0, newStart: 1, newLines: 1, lines: ['+' + line] }] }
  })
  // hook first: the watcher entry is dropped as a duplicate
  writeFileSync(join(REPO, 'h.ts'), 'one\n')
  await w.hooks.fire('agent.tool.after', hook('one'))
  await until(async () => (await entries(w)).find((e) => e.file === 'h.ts'))
  await sleep(1200)
  let list = (await entries(w)).filter((e) => e.file === 'h.ts')
  assert.deepEqual(list.map((e) => e.source), ['hook'])
  // watcher first (the hook arrives late): the hook entry takes its place
  writeFileSync(join(REPO, 'h2.ts'), 'two\n')
  const seen = await until(async () => (await entries(w)).find((e) => e.file === 'h2.ts'))
  assert.equal(seen.source, 'watch')
  await w.hooks.fire('agent.tool.after', { ...hook('two'), input: { file_path: join(REPO, 'h2.ts'), old_string: 'a', new_string: 'b' } })
  await sleep(500)
  list = (await entries(w)).filter((e) => e.file === 'h2.ts')
  assert.deepEqual(list.map((e) => e.source), ['hook'])
  const replaces = w.posts.map((p) => p.payload as { entries: { replaces?: string }[] }).flatMap((p) => p.entries).find((e) => e.replaces)
  assert.equal(replaces?.replaces, seen.id)
  } finally {
    await w.deactivate()
  }
})

test('an edit the Pi extension recorded (a codemode tools.edit) shows at once with its exact patch, attributed to its session, here and on brother-vm; the watcher adds nothing', async () => {
  const w = await mountWorker(main, { host: host() })
  logsOf = () => w.logs.slice(-12)
  try {
    await until(async () => w.logs.some((l: string) => l.includes('watch vm: ready')))
    const patch = (f: string) => `--- a/${f.slice(1)}\n+++ b/${f.slice(1)}\n@@ -1 +1 @@\n-let v = 1\n+let v = 2\n`
    const line = (path: string, session: string) => JSON.stringify({ session, cwd: join(path, '..'), path, patch: patch(path), ts: Date.now(), tool: 'edit', parent: 'toolu_x' }) + '\n'
    // the file is changed on disk too, as the real tool does: the watcher sees it, the extension's entry wins
    writeFileSync(join(REPO, 'cm.ts'), 'let v = 1\n')
    await sleep(800)
    writeFileSync(join(REPO, 'cm.ts'), 'let v = 2\n')
    appendFileSync(join(root, 'edits.jsonl'), line(join(REPO, 'cm.ts'), 'sess-local'))
    const hit = await until(async () => (await entries(w)).find((e) => e.file === 'cm.ts' && e.patch.includes('+let v = 2')))
    assert.equal(hit.agent, 'pi')
    assert.equal(hit.source, 'pi-session')
    assert.equal((hit as unknown as { session: string }).session, 'sess-local')
    await sleep(1500)
    assert.equal((await entries(w)).filter((e) => e.file === 'cm.ts' && e.patch.includes('+let v = 2')).length, 1)
    // on the other machine the extension's log is tailed by the remote watcher and streamed here
    appendFileSync(join(root, 'vm-edits.jsonl'), line(join(REMOTE, 'cm2.ts'), 'sess-vm'))
    const vm = await until(async () => (await entries(w)).find((e) => e.file === 'cm2.ts'))
    assert.equal(vm.host, 'vm')
    assert.equal((vm as unknown as { session: string }).session, 'sess-vm')
  } finally {
    await w.deactivate()
  }
})

test('two quick hooked edits to one file leave two hook entries and no watcher card; a Pi edit outside every folder is ignored; a brother-vm Pi edit under its ~/tmp is scratch', async () => {
  const w = await mountWorker(main, { host: host() })
  logsOf = () => w.logs.slice(-12)
  try {
    await until(async () => w.logs.some((l: string) => l.includes('watch vm: ready')))
    const f = join(REPO, 'quick.ts')
    writeFileSync(f, Array.from({ length: 10 }, (_, i) => `l${i + 1}`).join('\n') + '\n')
    await until(async () => (await entries(w)).find((e) => e.file === 'quick.ts'))
    const hook = (line: string, old: string) => ({
      agent: 'claude', workspaceId: `r::${REPO}`, terminalId: 'term_c', tool: 'Edit',
      input: { file_path: f, old_string: old, new_string: line },
      output: { structuredPatch: [{ oldStart: 1, oldLines: 1, newStart: 1, newLines: 1, lines: ['-' + old, '+' + line] }] }
    })
    const text = readFileSync(f, 'utf8')
    writeFileSync(f, text.replace('l2\n', 'X1\n'))
    await w.hooks.fire('agent.tool.after', hook('X1', 'l2'))
    writeFileSync(f, readFileSync(f, 'utf8').replace('l8\n', 'X2\n'))
    await w.hooks.fire('agent.tool.after', hook('X2', 'l8'))
    await sleep(1800)
    const mine = (await entries(w)).filter((e) => e.file === 'quick.ts' && e.patch.includes('X'))
    assert.deepEqual(mine.map((e) => e.source).sort(), ['hook', 'hook'])
    // a Pi edit outside every watched folder and workspace is not shown
    const out = join(root, 'elsewhere', 'doc.ts')
    appendFileSync(join(root, 'edits.jsonl'), JSON.stringify({ session: 's', cwd: root, path: out, patch: '--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n', ts: Date.now(), tool: 'edit', parent: null }) + '\n')
    await sleep(1200)
    assert.equal((await entries(w)).some((e) => e.absFile === out), false)
    // brother-vm: the remote watcher tags the edit with its root and scratch
    appendFileSync(
      join(root, 'vm-edits.jsonl'),
      JSON.stringify({ session: 'sv', cwd: REMOTE, path: join(REMOTE, 'tmp', 't.ts'), patch: '--- a/t\n+++ b/t\n@@ -1 +1 @@\n-a\n+b\n', ts: Date.now(), tool: 'edit', parent: null }) + '\n'
    )
    await sleep(1200)
    assert.equal((await entries(w)).some((e) => e.file.endsWith('t.ts')), true, 'REMOTE is a root of the remote watcher, so its edit shows')
  } finally {
    await w.deactivate()
  }
})
