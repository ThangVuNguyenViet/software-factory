// GOD's one way to start work (owner, 10 Dec 2026, ADR 0046 group 1): it replaces `god work`, `god sweep` and every worker-start GOD wrote by hand.
// A sweep is one worker doing the whole job. In code, with no model between the request and the start:
//   1. one Orca item per request (`bot item add`, In progress, with what done means);
//   2. the machine: the one the request names, else the least loaded by load per core (the Mac counts +0.5, so it is used when the others are
//      busier or down; owner, 9 Dec 2026: "WE have the brother-vm and the my-pc for worker");
//   3. `worker-start` with the repo's setup on that machine: `--item` for this Mac, and `--on <machine>` plus `bot item link` for another one
//      (Orca refuses --item with --on, T4); one retry when my-pc answers that Pi isn't installed (its agent check flaps, T3);
//   4. the worker is recorded (agent, model, effort, machine, items, workspace) so code can retry it in place when it stops (code-first.mjs).
import { loadavg, cpus } from 'node:os'

export const MACHINES = ['local', 'brother-vm', 'my-pc']
export const MAC_LOAD_BIAS = 0.5
export const DEFAULT_REPO = 'ThangVuNguyenViet/software-factory'

export function briefFor(words, repo) {
  return `The owner asked, in his words: "${words}"

You are an ad hoc worker (~/AGENTS.md, Worker rules). Do the whole job yourself, now, end to end: when the job covers many projects, machines or PRs, you do every one of them.
- No grill, no design session, no step labels, no owner page for this. Only if the result is a change users of a product would see, file it with \`bin/dispatch file-change\` at the end and say so.
- Look before you act: read the logs, git, the machines, the code. Find the root cause, not only the symptom. If the same kind of failure has happened before, fix the shared cause and say what it was.
- "Verify" means run it and show the evidence (command and output), never "it should work".
- Merge or deploy only when the owner's words above ask for it; name his words in the merge.
- Push your work to a branch after every commit, so a worker that takes over from you loses nothing.
- Report to GOD when done: first line what happened, then at most 5 bullets with evidence, then Refs.
Repo: ${repo}
`
}

// "...isn't installed on this computer" from `worker-start --on my-pc`
export const NOT_INSTALLED = /isn.t installed on this computer/i

export function createStartWork({
  exec,                                                   // (cmd, argv, { stdin }) -> { code, stdout, stderr }
  store,                                                  // fileStore(...) shared with code-first.mjs
  writeSpec,                                              // (text) -> path of a file holding it
  workerRules = '',                                       // the Waiting note and worker_done rule added to every brief (tools.mjs WORKER_RULES)
  config,                                                 // () -> { agent, model, effort } of dispatcher.yaml worker.roles.request
  localLoad = () => loadavg()[0] / Math.max(1, cpus().length),
  now = Date.now,
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)),
  notInstalledWaitMs = 20_000,
}) {
  const orca = (args, o) => exec('orca', args, o)
  const parse = (r) => { try { return JSON.parse(r.stdout) } catch { return null } }
  const errorOf = (r) => (parse(r)?.error?.message || r.stderr || r.stdout || `exit ${r.code}`).toString().trim().slice(0, 400)

  async function loadOf(machine) {
    if (machine === 'local') return localLoad() + MAC_LOAD_BIAS
    const r = await exec('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', machine, 'awk \'{print $1}\' /proc/loadavg; nproc'])
    const [load, cores] = r.stdout.trim().split('\n').map(Number)
    return r.code === 0 && Number.isFinite(load) && cores > 0 ? load / cores : null
  }

  async function leastLoaded() {
    const loads = await Promise.all(MACHINES.map(async (m) => [m, await loadOf(m).catch(() => null)]))
    const up = loads.filter(([, l]) => l !== null).sort((a, b) => a[1] - b[1])
    return { machine: up[0]?.[0] ?? 'local', loads: Object.fromEntries(loads) }
  }

  // the repo's setup id on a machine: `orca project setups --environment <m>` prints "<id>  project:github:<owner/repo>  host:...  ready  <path>"
  async function setupId(machine, repo) {
    const r = await orca(['project', 'setups', '--environment', machine])
    const want = `project:github:${repo.toLowerCase()}`
    for (const line of r.stdout.split('\n')) {
      const cols = line.trim().split(/\s+/)
      if (cols[1] === want && cols.includes('ready')) return cols[0]
    }
    return null
  }

  async function addItem(words, title) {
    const r = await orca(['bot', 'item', 'add', '--title', title, '--description-file', '-', '--done-means', 'The worker did what the owner asked and showed the evidence (commands and output, merged PRs).', '--status', 'in-progress', '--json'], { stdin: words })
    const n = parse(r)?.result?.item?.number
    return r.code === 0 && n ? n : null
  }

  async function startOnce(args) {
    let r = await orca(args)
    if (r.code !== 0 && NOT_INSTALLED.test(errorOf(r)) && args.includes('--on')) {
      await sleep(notInstalledWaitMs)
      r = await orca(args)
    }
    return r
  }

  async function start({ words, repo = DEFAULT_REPO, machine, title }) {
    words = String(words ?? '').trim()
    if (!words) return { status: 'error', error: 'words is the owner\'s request, exactly as he wrote it.' }
    if (!/^[\w.-]+\/[\w.-]+$/.test(repo)) return { status: 'error', error: `repo must be owner/repo, got ${repo}` }
    if (machine && !MACHINES.includes(machine)) return { status: 'error', error: `machine is one of ${MACHINES.join(', ')}` }
    const cfg = await config()
    const heading = (title || words).replace(/\s+/g, ' ').replace(/^[-\s]+/, '').slice(0, 90) || 'Job'      // never starts with a dash: the CLI would read it as a flag
    const pick = machine ? { machine, loads: null } : await leastLoaded()
    let target = pick.machine
    let rid = null
    if (target !== 'local') {
      rid = await setupId(target, repo)
      if (!rid && machine) return { status: 'error', error: `${repo} is not set up on ${target} (orca project setups --environment ${target}); pick another machine or leave it out.` }
      if (!rid) target = 'local'
    }
    const item = await addItem(words, heading)
    const spec = writeSpec(briefFor(words, repo) + (workerRules ? `\n${workerRules}` : ''))
    const taskTitle = heading.slice(0, 70)
    const common = ['--agent', cfg.agent ?? 'pi', '--model', cfg.model, ...(cfg.effort ? ['--effort', cfg.effort] : []), '--task-title', taskTitle, '--spec-file', spec, '--json']
    const args = target === 'local'
      ? ['orchestration', 'worker-start', ...common, '--worktree', 'new-child', '--repo', `name:${repo.split('/')[1]}`, ...(item ? ['--item', String(item)] : [])]
      : ['orchestration', 'worker-start', '--on', target, ...common, '--worktree', 'new-top-level', '--repo', `id:${rid}`]
    const r = await startOnce(args)
    const got = parse(r)?.result
    if (r.code !== 0 || !got?.dispatchId) {
      if (item) await orca(['bot', 'item', 'cancel', String(item), '--reason', `The worker did not start: ${errorOf(r)}`.slice(0, 300)])
      return { status: 'error', error: `worker-start on ${target} failed: ${errorOf(r)}`, machine: target, item: null }
    }
    const warnings = []
    if (target !== 'local' && item) {
      const l = await orca(['bot', 'item', 'link', String(item), `dispatch:${got.dispatchId}`])
      if (l.code !== 0) warnings.push(`item ${item} was not linked to the worker: ${errorOf(l)}`)
    }
    try { store.update((s) => {
      s.workers[got.dispatchId] = {
        task: got.taskId, title: taskTitle, items: item ? [item] : [], agent: got.agent ?? cfg.agent ?? 'pi', model: got.model ?? cfg.model, effort: got.effort ?? cfg.effort,
        ...(target === 'local' ? {} : { on: target }), mode: target === 'local' ? 'new-child' : 'new-top-level', repo, workspace: got.workspace, startedAt: now(),
      }
    })} catch (e) { warnings.push(`the worker started, but its record could not be saved (${String(e).slice(0, 120)}), so code will not retry it`) }      // never report a failed start for a running worker
    return {
      status: 'started', dispatch: got.dispatchId, task: got.taskId, machine: target,
      placed: machine ? 'named in the request' : `least loaded (load per core ${JSON.stringify(pick.loads)})`,
      item: item ?? 'none (bot item add failed; the worker still started)', ...(warnings.length ? { warnings } : {}),
    }
  }

  return { start_work: start }
}
