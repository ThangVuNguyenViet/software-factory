// The watcher as a program, for a machine the plugin worker does not run on (brother-vm). The worker sends
// watch.ts, secrets.ts, lib.ts and this file over ssh and reads one JSON line per change from stdout:
//   {"type":"ready"} | {"type":"log","message":"..."} | {"type":"change", host, ...WatchChange}
// Ends when its stdin closes (the ssh session went away). Type-stripped by node >= 22.18, so no
// parameter properties or enums anywhere it imports.
import { homedir } from 'node:os'
import { join } from 'node:path'
import { tailEditLog } from './edit-log.ts'
import { defaultRoots, startWatcher } from './watch.ts'

const args = process.argv.slice(2)
const opt = (name: string, fallback: string) => {
  const i = args.indexOf(name)
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback
}
const host = opt('--host', 'remote')
const state = opt('--state', join(homedir(), '.diff-stream', 'state'))
const only = opt('--roots', '')
const roots = only
  ? only.split(':').filter(Boolean).map((path) => ({ path }))
  : defaultRoots(homedir())
const send = (o: object) => process.stdout.write(JSON.stringify(o) + '\n')

const w = startWatcher({
  roots,
  stateDir: state,
  emit: (c) => send({ type: 'change', host, ...c }),
  log: (message) => send({ type: 'log', message })
})
tailEditLog(opt('--edit-log', join(homedir(), '.pi', 'agent', 'diff-stream', 'edits.jsonl')), (e) => {
  // only edits inside a watched root, tagged with it, as the worker does for its own machine
  const r = roots.find((x) => e.path === x.path || e.path.startsWith(x.path + '/'))
  if (r) send({ type: 'edit', host, root: r.path, scratch: Boolean((r as { scratch?: boolean }).scratch), ...e })
})
w.ready.then(() => send({ type: 'ready' }))
process.stdin.resume()
process.stdin.on('end', () => void w.stop().then(() => process.exit(0)))
process.stdin.on('close', () => void w.stop().then(() => process.exit(0)))
