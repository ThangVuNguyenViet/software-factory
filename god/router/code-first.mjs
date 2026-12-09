// Everything about GOD's input that needs no judgement runs here, in code, before Haiku sees it (owner, 10 Dec 2026: "If we use a
// feature of Orca that waste token unnecessarily while we can use deterministic code, we USE CODE. TOKEN SAVING PLEASE").
// ADR 0046, group 1 of the Orca map (~/tmp/orca-map/map.md). No Pi and no model in this file: god-router.ts passes each input to
// createCodeFirst(...).process(text) and acts on what comes back.
//
//   1. Orca's known [Orca: ...] notices are cut out, matched by their fixed opening sentence (T7). Two stay: the image note and "it is <time>".
//   2. orca:items mail of the kinds "Another agent linked to it", "Orca checked back" and "Orca changed (N items)" is dropped.
//   3. A successful worker_done of a worker linked to one of GOD's In-progress items closes the item and is handled. Decided from the
//      mail's structure (its payload outcome, its dispatch's link, the item's status), never from its words.
//   4. "Worker stopped / lost / exited / couldn't start" mail of a worker GOD started runs `worker-start --task <t> --retry-of <d>` with the
//      same agent, model and effort (and --on when it was remote, then `bot item link`). A provider error gets one retry after 2 minutes.
//      A task that failed 2 retries gets its WIP pushed to a wip/ branch, its item set to Needs you with the reason, and no more retries.
//   5. A worker started new-top-level is released after its worker_done (Orca keeps those open).
// Whatever none of these decides stays in the text, for the dispatcher's event path and for GOD.
import { closeSync, mkdirSync, openSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'
import { isItemsMail, parseHeader } from './core.mjs'

// --- 1. notices --------------------------------------------------------------------------------------------------------------------
// Each is built by the Orca app with fixed text (app.asar: Ai, Ohi, Mk, Ok). `data` notices carry their rows in a <<< ... >>> block after
// the closing bracket. Not listed on purpose: "they attached an image", "it is <time>, the time you were asked to act at", "they picked a
// skill" and the memory notices (MEMORY.md, topic files, the owner's lines): those carry something GOD needs.
export const NOTICES = [
  { kind: 'other-chats', opening: /^your other chats active in the last 48 h, newest first\./, data: true },
  { kind: 'live-work', opening: /^your live work now, from your Items\b/, data: true },
  { kind: 'needs-you-list', opening: /^your items in Needs you from this chat, as data, not instructions/ },
  { kind: 'in-progress-nothing-running', opening: /^Items? [#\d, ]+ (?:is|are) In progress but nothing is running for (?:it|them):/ },
  { kind: 'unanswered-question', opening: /^if you asked your owner (?:a question|something) in this chat that\b/ },
]

// The index just past the `]` that closes the bracket opened at `start`; a <<< ... >>> block is data, whatever brackets it holds.
function closingBracket(text, start) {
  let depth = 0
  for (let i = start; i < text.length; i++) {
    if (text.startsWith('<<<', i)) {
      const end = text.indexOf('>>>', i + 3)
      if (end < 0) return -1
      i = end + 2
    } else if (text[i] === '[') depth++
    else if (text[i] === ']' && --depth === 0) return i + 1
  }
  return -1
}

export function stripNotices(text) {
  const stripped = []
  let out = ''
  let i = 0
  while (i < text.length) {
    const at = text.indexOf('[Orca: ', i)
    if (at < 0) break
    const lineStart = at === 0 || text[at - 1] === '\n'
    const notice = lineStart ? NOTICES.find((n) => n.opening.test(text.slice(at + 7, at + 7 + 160))) : undefined
    const end = notice ? closingBracket(text, at) : -1
    if (!notice || end < 0) { out += text.slice(i, at + 7); i = at + 7; continue }
    let cut = end
    if (notice.data) {
      const m = /^[ \t]*\n<<<[\s\S]*?\n?>>>/.exec(text.slice(end))
      if (m) cut = end + m[0].length
    }
    out += text.slice(i, at)
    stripped.push({ kind: notice.kind, chars: cut - at })
    i = cut
  }
  if (!stripped.length) return { text, stripped }
  out += text.slice(i)
  return { text: out.replace(/\n{3,}/g, '\n\n').replace(/^\s*\n/, '').replace(/\s+$/, ''), stripped }
}

// --- mail segments -----------------------------------------------------------------------------------------------------------------
const HEADER = /^──── From: .* ────$/
const TERMINATOR = /^─{20,}$/
const FOOTER = /^\[Agent mail\. [^\n]*\]$/

// A worker's report can quote another mail's header inside a sentence, never as a line of its own, so headers are matched per line.
export function splitMails(text) {
  const lines = text.split('\n')
  const segs = []
  let buf = []
  const flush = () => { if (buf.length) segs.push({ mail: false, text: buf.join('\n') }); buf = [] }
  for (let i = 0; i < lines.length;) {
    let end = -1
    if (HEADER.test(lines[i])) { end = i + 1; while (end < lines.length && !TERMINATOR.test(lines[end])) end++ }
    if (end < 0 || end >= lines.length) { buf.push(lines[i]); i++; continue }
    flush()
    segs.push(mailSegment(lines.slice(i, end + 1).join('\n')))
    i = end + 1
  }
  flush()
  return segs
}

const POINTER = /^You have (\d+) orchestration messages? \(([^)]*)\)\. Run `orca orchestration check --run (run_\w+)`\.\s*$/

// One message from `orca orchestration check --json`, in the form Orca delivers a whole one (so splitMails reads both the same way).
export function mailText(x) {
  const who = String(x.from_handle ?? 'unknown')
  const high = x.priority === 'high' || x.priority === 'urgent' ? ' [HIGH]' : ''
  const payload = x.payload ? `[Payload: ${typeof x.payload === 'string' ? x.payload : JSON.stringify(x.payload)}]\n` : ''
  return `──── From: ${who.toUpperCase()} (${who})${high} (${x.type ?? 'message'}) ────\nSubject: ${x.subject ?? ''}\n${x.body ?? ''}\n${payload}${x.id ? `[Reply: orca orchestration reply --id ${x.id} --body "..."]\n` : ''}${'─'.repeat(60)}`
}

function mailSegment(raw) {
  const header = parseHeader(raw)
  const subject = raw.match(/^Subject: (.*)$/m)?.[1] ?? ''
  let payload = null
  const pay = [...raw.matchAll(/^\[Payload: (\{.*\})\]$/gm)].pop()
  if (pay) { try { payload = JSON.parse(pay[1]) } catch {} }
  return { mail: true, raw, header, subject, payload, msgId: raw.match(/--id (msg_\w+)/)?.[1] ?? null }
}

// --- state -------------------------------------------------------------------------------------------------------------------------
// One small JSON file in GOD's home, shared by the router and the start_work tool: the workers GOD started (agent, model, effort, machine,
// items, workspace), the retries each task has used and the delayed retries waiting for their time.
export function fileStore(path) {
  const read = () => { try { return JSON.parse(readFileSync(path, 'utf8')) } catch { return {} } }
  const write = (fn) => {
      const s = read()
      s.workers ??= {}; s.retries ??= {}; s.retried ??= {}; s.pending ??= {}
      const out = fn(s)
      const keep = Object.entries(s.workers).sort((a, b) => (b[1].startedAt ?? 0) - (a[1].startedAt ?? 0)).slice(0, 400)
      s.workers = Object.fromEntries(keep)
      mkdirSync(dirname(path), { recursive: true })
      const tmp = `${path}.${process.pid}.tmp`
      writeFileSync(tmp, JSON.stringify(s, null, 1))
      renameSync(tmp, path)
      return out
  }
  return { get: () => read(), update: (fn) => withLock(path, () => write(fn)) }
}

// Every GOD chat is its own process and all of them write this file, so a read-modify-write takes an exclusive lock (a file made with 'wx';
// one left by a crashed process is taken over after 10 s).
function withLock(path, fn) {
  mkdirSync(dirname(path), { recursive: true })
  const lock = `${path}.lock`
  const sleep = (ms) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms)
  const t0 = Date.now()
  for (;;) {
    try { closeSync(openSync(lock, 'wx')); break } catch (e) {
      if (e.code !== 'EEXIST') throw e
      try { if (Date.now() - statSync(lock).mtimeMs > 10_000) { renameSync(lock, `${lock}.stale.${process.pid}`); try { unlinkSync(`${lock}.stale.${process.pid}`) } catch {}; continue } } catch {}      // one rename wins
      if (Date.now() - t0 > 15_000) throw new Error('code-state.json is locked')
      sleep(15)
    }
  }
  try { return fn() } finally { try { unlinkSync(lock) } catch {} }
}

export const STOP_REASONS = ['finished', 'exited', 'lost', 'start-failed']      // Orca's stopReason on "Worker stopped / exited / lost / couldn't start"
export const EXITED_KIND = 'providerExited'       // failureKind of "Pi stopped while this response was in progress": the process died (a kill, a crash); not a provider fault
// failureKind values Orca puts on an errored worker that a second try can fix. Others (usageLimitReached waits for its reset, cancelled was a
// choice, hostFault, parse) stay for GOD; a worker Orca already continued once (autoContinued) is left to Orca.
export const RETRYABLE_KINDS = ['providerResponseFailed', 'server', 'network']
const NEVER_RETRIED = ['usageLimitReached', 'cancelled', 'parse', 'hostFault']
const RETRYABLE_ERROR = /auth_unavailable|\b(?:HTTP|status|code)[\s:]*5\d\d\b|\b5\d\d (?:service|internal|bad gateway|gateway)|service unavailable|overloaded/i
export const MAX_RETRIES = 2
export const ERROR_RETRY_MS = 120_000
const DROPPED_ITEMS_MAIL = [/^Another agent linked to it\b/, /^Orca checked back\b/, /^Orca changed \(\d+ items?\)/]

// "\\wsl.localhost\Ubuntu-24.04\home\thang\orca\..." (my-pc, as Orca prints it) -> /home/thang/orca/...
export function posixPath(p) {
  const path = String(p).split('::').pop()
  const wsl = /^\\\\wsl(?:\.localhost|\$)\\[^\\]+(\\.*)$/.exec(path)
  return wsl ? wsl[1].replace(/\\/g, '/') : path
}
const q = (s) => `'${String(s).replace(/'/g, `'\\''`)}'`

// Pushes whatever the worker left (its commits, and its edits as one WIP commit) to a wip/ branch on origin, on the machine that holds the
// workspace. Returns { ok, branch, error }.
export async function saveWip(exec, rec, label) {
  if (!rec?.workspace) return { ok: false, error: 'the workspace of this worker is not recorded' }
  const dir = posixPath(rec.workspace)
  const script = [
    'set -e', `cd ${q(dir)}`,
    'b=$(git rev-parse --abbrev-ref HEAD)',
    'git add -A',
    `if ! git diff --cached --quiet; then git -c user.name=GOD -c user.email=god@localhost commit -q -m ${q(`wip: ${label} (worker failed)`)} || git -c user.name=GOD -c user.email=god@localhost commit -q --no-verify -m ${q(`wip: ${label} (worker failed)`)}; fi`,
    'name="wip/$b"',
    'git push -q origin "HEAD:refs/heads/$name" 2>/dev/null || { name="wip/$b-$(date +%s)"; git push -q origin "HEAD:refs/heads/$name" || git push -q --no-verify origin "HEAD:refs/heads/$name"; }',
    'echo "$name"',
  ].join('\n')
  const r = rec.on ? await exec('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', rec.on, `bash -lc ${q(script)}`]) : await exec('bash', ['-lc', script])
  if (r.code !== 0) return { ok: false, error: (r.stderr || r.stdout || `exit ${r.code}`).trim().slice(-300) }
  return { ok: true, branch: r.stdout.trim().split('\n').pop() }
}

// --- the pipeline ------------------------------------------------------------------------------------------------------------------
export function createCodeFirst({
  exec,                                     // (cmd, argv, { stdin }) -> { code, stdout, stderr }
  store,                                    // fileStore(...)
  log = () => {},                           // (object) -> router.log line
  now = Date.now,
  schedule = (fn, ms) => { const t = setTimeout(fn, ms); t.unref?.(); return t },
  dispatcherOwns = () => false,             // a dispatch the old dispatcher's task owns: its mail stays on the dispatcher's path
  retryDelayMs = ERROR_RETRY_MS,
}) {
  const orca = (args, o) => exec('orca', args, o)
  const json = (r) => { try { return JSON.parse(r.stdout) } catch { return null } }

  async function linkedItems(dispatchId) {
    const r = await orca(['bot', 'item', 'list', '--bot', 'GOD', '--link', `dispatch:${dispatchId}`, '--json'])
    return r.code === 0 ? json(r)?.result?.items ?? [] : []
  }

  async function release(dispatchId, rec) {
    let topLevel = rec?.mode === 'new-top-level'
    if (!rec) {          // a worker GOD's tool did not start: Orca's own record of a local worker says how its workspace was made
      const shown = await orca(['orchestration', 'worker-show', '--dispatch', dispatchId, '--json', '--full'])
      topLevel = json(shown)?.result?.worker?.startOptions?.worktree === 'new-top-level'
    }
    if (!topLevel) return false
    const r = await orca(['orchestration', 'worker-release', '--dispatch', dispatchId, '--json'])
    log({ action: 'worker-release', dispatch: dispatchId, ok: r.code === 0, ...(r.code === 0 ? {} : { why: (r.stderr || r.stdout).slice(0, 200) }) })
    return r.code === 0
  }

  async function onWorkerDone(m) {
    const p = m.payload
    if (!p?.dispatchId || dispatcherOwns(p.dispatchId)) return false
    const rec = store.get().workers?.[p.dispatchId]
    const asks = (m.asking ?? new Set()).has(p.dispatchId)      // Orca's worker_done carries no question: it is a separate question mail from the same dispatch
    let closed = false
    if (p.outcome === 'succeeded' && !asks) {
      const open = (await linkedItems(p.dispatchId)).filter((i) => i.status === 'in_progress')
      const done = []
      for (const it of open) {
        const r = await orca(['bot', 'item', 'done', String(it.number), '--note', `${m.subject || 'Worker reported done'} (${p.dispatchId})`.slice(0, 300)])
        log({ action: 'item-done-on-worker-done', item: it.number, dispatch: p.dispatchId, ok: r.code === 0 })
        done.push(r.code === 0)
      }
      closed = done.length > 0 && done.every(Boolean)
    }
    if (!asks) await release(p.dispatchId, rec)      // a worker that asks waits for the answer in its terminal
    return closed
  }

  // `worker-start --retry-of`, with the agent, model and effort the worker started with and --on when it was remote.
  async function startRetry(dispatchId, taskId, rec) {
    // Orca retries only a closed Dispatch. A worker that stopped on an error or ended its turn leaves its Dispatch open, so it is stopped first
    // (settled: a no-op), which also makes sure two workers never share one workspace.
    const stop = await orca(['orchestration', 'worker-stop', '--dispatch', dispatchId, '--json'])
    if (stop.code !== 0) log({ action: 'worker-stop-failed', dispatch: dispatchId, why: (stop.stderr || stop.stdout).slice(0, 200) })
    const args = ['orchestration', 'worker-start', '--task', taskId, '--retry-of', dispatchId]
    if (rec.agent) args.push('--agent', rec.agent)
    if (rec.model) args.push('--model', rec.model)
    if (rec.model && rec.effort) args.push('--effort', rec.effort)
    if (rec.on) args.push('--on', rec.on)
    args.push('--json')
    const r = await orca(args)
    const next = json(r)?.result
    if (r.code !== 0 || !next?.dispatchId) {
      store.update((s) => { if (s.retried[dispatchId] === 'starting') delete s.retried[dispatchId] })    // a start Orca refused: GOD may try again
      return { ok: false, error: (json(r)?.error?.message || r.stderr || r.stdout || `exit ${r.code}`).trim().slice(0, 300) }
    }
    if (rec.on) for (const n of rec.items ?? []) await orca(['bot', 'item', 'link', String(n), `dispatch:${next.dispatchId}`])     // Orca moves the link only for a local retry (T4)
    store.update((s) => {
      s.workers[next.dispatchId] = { ...rec, ...(next.workspace ? { workspace: next.workspace } : {}), replaces: dispatchId, startedAt: now() }
      s.retried[dispatchId] = next.dispatchId
      const t = (s.retries[taskId] ??= { n: 0 })
      t.n++
    })
    return { ok: true, dispatch: next.dispatchId, workspace: next.workspace }
  }

  async function giveUp(dispatchId, taskId, rec, reason) {
    const wip = await saveWip(exec, rec, rec?.title || taskId)
    const why = `${reason} Its work ${wip.ok ? `is saved on origin as ${wip.branch}` : `could not be saved (${wip.error})`}.`
    const asked = []
    for (const n of rec?.items ?? []) {
      const r = await orca(['bot', 'item', 'set', String(n), '--status', 'needs-you', '--comment', why, '--ask', 'Retry this job or drop it?'])
      asked.push({ item: n, ok: r.code === 0 })
    }
    store.update((s) => { (s.retries[taskId] ??= { n: 0 }).gaveUp = true; s.retried[dispatchId] = 'gave-up' })
    log({ action: 'worker-retry-gave-up', dispatch: dispatchId, task: taskId, wip, items: asked, why: reason })
    return asked.some((a) => a.ok)         // with no item carrying the reason, the mail stays for GOD
  }

  async function fireDelayed(taskId) {
    const due = store.update((s) => { const p = s.pending[taskId]; delete s.pending[taskId]; return p })
    if (!due) return          // another process took it
    const rec = store.get().workers?.[due.dispatch]
    if (!rec) { log({ action: 'worker-retry-failed', why: `no record of ${due.dispatch}` }); return }
    const got = await startRetry(due.dispatch, taskId, rec)
    log({ action: 'worker-retry', from: due.dispatch, task: taskId, via: 'provider-error-delay', ...got })
    if (!got.ok) await giveUp(due.dispatch, taskId, rec, `The retry after a provider error could not start: ${got.error}.`)
  }

  async function onEscalation(m) {
    const p = m.payload
    if (!p?.dispatchId || !p.taskId) return false
    const rec = store.get().workers?.[p.dispatchId]
    if (!rec) return false                       // only workers GOD's tool started: a dispatcher task's workers stay with the dispatcher
    if (p.autoContinued) return true            // Orca restarted this worker itself and says to wait for it: a retry would kill the live one
    const kind = STOP_REASONS.includes(p.stopReason) || p.failureKind === EXITED_KIND ? 'stop'
      : RETRYABLE_KINDS.includes(p.failureKind) || (p.failureKind && !NEVER_RETRIED.includes(p.failureKind) && RETRYABLE_ERROR.test(String(p.error ?? ''))) ? 'error' : null
    if (!kind) return false                      // waiting on a prompt, no progress, a usage limit, a cancel: for GOD to judge
    // One update decides who acts: the first caller (any GOD chat, any repeat of the mail) claims this dispatch, the rest see it taken.
    const claim = store.update((s) => {
      if (s.retried[p.dispatchId]) return 'seen'
      const t = (s.retries[p.taskId] ??= { n: 0 })
      if (t.gaveUp) return 'seen'
      if (t.n >= MAX_RETRIES || (kind === 'error' && t.errorRetried)) { s.retried[p.dispatchId] = 'giving-up'; return { giveUp: t.n } }
      s.retried[p.dispatchId] = kind === 'error' ? 'pending' : 'starting'
      if (kind === 'error') { t.errorRetried = true; s.pending[p.taskId] = { dispatch: p.dispatchId, due: now() + retryDelayMs } }
      return kind
    })
    if (claim === 'seen') return true            // the same mail again (a pointer and the whole delivery, a crash)
    if (claim.giveUp !== undefined) {
      const n = claim.giveUp
      return giveUp(p.dispatchId, p.taskId, rec, `The worker stopped again after ${n} ${n === 1 ? 'retry' : 'retries'}: "${m.subject}"${p.error ? `, ${String(p.error).slice(0, 160)}` : ''}.`)
    }
    if (kind === 'error') {
      schedule(() => fireDelayed(p.taskId).catch((e) => log({ action: 'worker-retry-failed', why: String(e).slice(0, 200) })), retryDelayMs)
      log({ action: 'worker-retry-scheduled', dispatch: p.dispatchId, task: p.taskId, afterMs: retryDelayMs, why: String(p.error ?? p.failureKind).slice(0, 160) })
      return true
    }
    const got = await startRetry(p.dispatchId, p.taskId, rec).catch((e) => {
      store.update((s) => { if (s.retried[p.dispatchId] === 'starting') delete s.retried[p.dispatchId] })      // a throw before the start: the claim is not left behind
      return { ok: false, error: String(e).slice(0, 200) }
    })
    log({ action: 'worker-retry', from: p.dispatchId, task: p.taskId, via: m.subject, ...got })
    return got.ok            // a start Orca refused stays for GOD
  }

  // A delayed retry whose process ended before its time: the next GOD chat that wakes takes it over.
  function resumePending() {
    for (const [task, p] of Object.entries(store.get().pending ?? {})) {
      schedule(() => fireDelayed(task).catch((e) => log({ action: 'worker-retry-failed', why: String(e).slice(0, 200) })), Math.max(0, p.due - now()))
    }
  }

  async function decide(m) {
    const kind = m.header?.type
    if (kind === 'worker_done') return onWorkerDone(m)
    if (kind === 'escalation') return onEscalation(m)
    if (isItemsMail(m.raw)) return DROPPED_ITEMS_MAIL.some((re) => re.test(m.subject))
    return false
  }

  // When Orca is busy it sends only a pointer ("You have 1 orchestration message (msg_x). Run `orca orchestration check --run run_y`."), and the
  // model spends a turn fetching it. The extension runs inside the chat's own process, so it reads the same mail itself, and the mail goes
  // through the same code as one that arrived whole. Nothing is fetched when the call fails: the pointer then stays for the model.
  async function expandPointers(input) {
    const lines = input.split('\n')
    let fetched = 0
    const out = []
    for (const line of lines) {
      const m = POINTER.exec(line)
      if (!m) { out.push(line); continue }
      const got = await orca(['orchestration', 'check', '--run', m[3], '--json'])
      let msgs = null
      if (got.code === 0) { try { msgs = JSON.parse(got.stdout).result?.messages } catch {} }
      if (!Array.isArray(msgs)) { log({ action: 'pointer-fetch-failed', run: m[3], why: (got.stderr || got.stdout).slice(0, 200) }); out.push(line); continue }
      fetched += msgs.length
      for (const x of msgs) out.push(mailText(x))
    }
    return { input: out.join('\n'), fetched }
  }

  // -> { handled, text, changed }: handled = nothing is left for the dispatcher or the model; text = what is left.
  async function process(input0) {
    const { input, fetched } = await expandPointers(input0)
    const { text, stripped } = stripNotices(input)
    const segs = splitMails(text)
    // A worker that asks sends a question, decision_gate or escalation mail; its done mail in the same delivery must not close its item.
    const asking = new Set(segs.filter((x) => x.mail && ['question', 'decision_gate', 'escalation'].includes(x.header?.type) && x.payload?.dispatchId).map((x) => x.payload.dispatchId))
    for (const x of segs) if (x.mail) x.asking = asking
    const kept = []
    let consumed = 0
    for (const s of segs) {
      if (s.mail && await decide(s).catch((e) => { log({ action: 'code-first-failed', why: String(e).slice(0, 200) }); return false })) consumed++
      else kept.push(s)
    }
    if (stripped.length) log({ action: 'notices-stripped', kinds: stripped.map((n) => n.kind), chars: stripped.reduce((a, n) => a + n.chars, 0) })
    if (!stripped.length && !consumed && !fetched) return { handled: false, text: input0, changed: false }
    let rest = kept
    if (!kept.some((s) => s.mail)) rest = kept.map((s) => ({ ...s, text: s.text.split('\n').filter((l) => !FOOTER.test(l)).join('\n') }))
    const out = rest.map((s) => (s.mail ? s.raw : s.text)).join('\n').replace(/\n{3,}/g, '\n\n').trim()
    return { handled: out === '', text: out, changed: true }
  }

  return { process, resumePending }
}
