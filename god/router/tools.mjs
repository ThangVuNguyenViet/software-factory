// The front desk's tools (#594, ADR 0006): orca, gh, dispatch, relay_report, wiki and router_log. Plain JS with an injected
// command runner so tests run under `node --test`. Nothing is refused (owner, 7 Dec 2026); GOD delegates by judgement. relay_report, the option parsing and markRecommended
// are carried over unchanged from the old router (~/.orca/bots/god/.pi/router/core.mjs, 3 Dec), without its leases.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { fileStore } from './code-first.mjs'
import { createStartWork } from './start-work.mjs'

// GOD runs only its own commands (owner, 9 Dec 2026: Haiku improvised with orca/gh, e.g. started a Sonnet worker itself);
// anything else goes to a worker (god work) or an Opus Factory chat (god sweep), which have the full tools.
// start_work is GOD's only way to start work (owner, 10 Dec 2026, ADR 0046 group 1): code places and starts it, with no model between.
export const FRONT_DESK_TOOLS = ['wiki', 'start_work']

// No deny-lists (owner, 7 Dec 2026, evening): "whenever I ask GOD to do anything, there shouldn't be any limitation at all". GOD is the
// manager: it answers, looks and delegates to workers (SOUL.md), by judgement, not by fences. A merge without the owner's decision on
// record is caught after the fact by the dispatcher (adopt_hand_merge flags it on the issue). The only pin left keeps dispatch calls on
// GOD's own state and config, so a call can never point the dispatcher at another home.
export function deniedOrca(_args) { return null }
export function deniedShell(_command) { return null }
export function deniedGh(_args) { return null }
export const DISPATCH_DENIED = []
export function deniedDispatch(args) {
  const verb = String(args[0] ?? '')
  if (!verb || verb.startsWith('-')) return 'dispatch needs a verb first.'
  if (args.some((a) => /^--(state|config)(=|$)/.test(String(a)))) return 'dispatch --state and --config are fixed to GOD\'s home.'
  return null
}

// relay_report: the worker's text is posted byte for byte, after one routing line. Longer than the place takes:
// the first part (cut at a line break) is quoted and the whole text is attached as a file, byte for byte.
export const RELAY_INLINE_MAX = { item: 30000, reply: 3500, ask: 30000 }
export function relayPost(text, routing, max) {
  const head = `${routing}\n\n`
  const bytes = Buffer.byteLength(text, 'utf8')
  if (Buffer.byteLength(head + text, 'utf8') <= max) return { inline: head + text, attach: false, bytes }
  let cut = Buffer.from(text, 'utf8').subarray(0, Math.max(0, max - Buffer.byteLength(head, 'utf8') - 200)).toString('utf8').replace(/\uFFFD$/, '')
  const nl = cut.lastIndexOf('\n'); if (nl > cut.length / 2) cut = cut.slice(0, nl + 1)
  return { inline: `${head}${cut}\n\n(First ${Buffer.byteLength(cut, 'utf8')} of ${bytes} bytes above; the whole report is attached unchanged.)`, attach: true, bytes }
}

// Owner asks carry options (owner, 3 Dec: "ask me questions and give me the recommendation options"). A worker's question
// becomes one ask line plus its options (legacy-ok: old relay code; ADR 0046 round 2.4 retires options on items), the recommended one first and marked with --recommended 1 (Orca adds the
// "(recommended)" label itself, so the marker is taken out of the text). Options come from the ask's --options, or else from
// the question's own enumerated choices: "(1) ... (2) ...", "(a) ... (b) ...", or a numbered or bulleted list after the question.
const REC_MARK = /\s*[([]\s*(?:recommended|my default|default|my pick)\s*[)\]]\s*/i
const sentencesOf = (text) => String(text).split('\n').flatMap((l) => l.trim().split(/(?<=[.!?])\s+(?=[A-Z("'])/)).map((s) => s.trim()).filter(Boolean)
export function askLine(text) {
  return [...sentencesOf(text)].reverse().find((s) => s.endsWith('?') && s.length < 140 && !/^\(?(\d{1,2}|[a-h])[).]/.test(s)) || null
}
const tidy = (s) => s.replace(/\s+/g, ' ').trim().replace(/[,;]?\s*\b(?:or|and)$/i, '').replace(/[\s.,;:]+$/, '').trim()
function firstSentence(s) {
  const keepMark = s.match(REC_MARK)
  const cut = s.split(/(?<=[^\s.][.!?])\s+(?=[A-Z])/)[0]
  return keepMark && !REC_MARK.test(cut) ? `${cut} ${keepMark[0].trim()}` : cut
}
export function proseOptions(text) {
  const t = String(text)
  const at = t.search(/\b(?:options|choices)\s*:/i)
  // Choices follow "Options:" or the question itself; numbered points before any question are not choices.
  const qa = t.indexOf('?')
  if (at < 0 && qa < 0) return []
  const seg = at >= 0 ? t.slice(at) : t.slice(qa + 1)
  // Inline markers: (1) .. (2) .., or (a) .. (b) .., in order from the first.
  for (const kind of [/\((\d{1,2})\)\s+/g, /\(([a-h])\)\s+/g]) {
    const ms = [...seg.matchAll(kind)]
    const start = ms.findIndex((m) => m[1] === '1' || m[1] === 'a')
    if (start < 0) continue
    const run = [ms[start]]
    for (const m of ms.slice(start + 1)) {
      const prev = run[run.length - 1][1]
      const next = /\d/.test(prev) ? String(Number(prev) + 1) : String.fromCharCode(prev.charCodeAt(0) + 1)
      if (m[1] === next) run.push(m); else break
    }
    if (run.length < 2) continue
    return run.map((m, i) => tidy(firstSentence(seg.slice(m.index + m[0].length, i + 1 < run.length ? run[i + 1].index : undefined)))).filter(Boolean)
  }
  // A list after the question (or after "Options:"): "1. x", "a) x", "- x".
  const items = []
  for (const l of seg.split('\n').slice(1)) {
    const m = l.match(/^\s*(?:[-*•]|\d{1,2}[.)]|[a-h][.)])\s+(.+)$/)
    if (m) items.push(tidy(firstSentence(m[1]))); else if (items.length && l.trim()) break
  }
  return items.length >= 2 ? items.filter(Boolean) : []
}
export function askOptions(text, payloadOptions) {
  let raw = (Array.isArray(payloadOptions) ? payloadOptions : []).map((o) => (typeof o === 'string' ? { label: o } : { label: String(o?.label ?? JSON.stringify(o)), recommended: !!o?.recommended }))
  if (!raw.length) raw = proseOptions(text).map((label) => ({ label }))
  const opts = raw.map((o) => ({ rec: o.recommended || REC_MARK.test(o.label), label: tidy(o.label.replace(REC_MARK, ' ')) })).filter((o) => o.label)
  const r = opts.findIndex((o) => o.rec)
  if (r > 0) opts.unshift(...opts.splice(r, 1))
  // A long choice keeps a short label and the whole text as the button's hint ("label | detail").
  const shown = opts.map(({ label }) => (label.length <= 80 ? label : `${label.slice(0, 77).replace(/[\s,;:]+\S*$/, '')}… | ${label}`))
  return { options: shown, recommended: r >= 0 ? 1 : null }
}
// legacy-ok: old relay code. `orca bot item set ... --ask q --option "X (recommended)" --recommended 1` shows "X (recommended) (recommended)": Orca
// adds the mark itself (item 172 card, 3 Dec). Each --ask group's option labels lose the marker; a group with a marked
// option and no --recommended gets --recommended <its 1-based position>. Other args pass through unchanged.
export function markRecommended(args) {
  const groups = []
  let g = null
  for (let i = 0; i < args.length; i++) {
    const a = String(args[i])
    if (a === '--ask') { g = { options: [], rec: false, end: i + 1 }; groups.push(g); }
    if (!g) continue
    if (a === '--option' && i + 1 < args.length) { g.options.push(i + 1); g.end = i + 1; }
    else if (a === '--recommended') { g.rec = true; g.end = Math.max(g.end, i + 1); }
  }
  if (!groups.length) return args
  const out = [...args]
  const inserts = []
  for (const grp of groups) {
    let marked = -1
    grp.options.forEach((at, k) => {
      const [label, ...detail] = String(out[at]).split(' | ')
      if (!REC_MARK.test(label)) return
      out[at] = [tidy(label.replace(REC_MARK, ' ')), ...detail].join(' | ')
      if (marked < 0) marked = k
    })
    if (marked >= 0 && !grp.rec) inserts.push([grp.end + 1, ['--recommended', String(marked + 1)]])
  }
  for (const [at, add] of inserts.reverse()) out.splice(at, 0, ...add)
  return out
}
export const NO_OPTIONS = 'The worker\'s question names no options, so nothing was posted (owner, 3 Dec: every question to him comes with options and a recommended one). '
  + 'Send it back to the worker with the orca tool (orchestration send --to dispatch:<id>): "Re-ask the owner on a one-question page: bin/dispatch ask <task> --question \'<one line ending in ?>\' --option \'<recommended> (recommended) | <what it leads to>\' --option \'<choice> | <what it leads to>\' --context \'<why now>\'." '
  + 'If the worker has exited, use start_work with "build a one-question page for the owner: <the worker\'s question>" (owner, 4 Dec 2026: questions are Chrome pages, never Needs-you options).'

// sf#877 (owner Q2): every worker GOD starts carries the Waiting note and worker_done rules, added here in code: a rule GOD's model
// must remember to write into each brief is what failed (8 Dec 2026, ctx_f12c60bf0848). The Waiting rule is the dispatcher's own
// (wait-rule.md, also read by dispatcher/workers.py for task briefs); GOD's workers have no other line saying when they are done.
const WAIT_RULE = readFileSync(fileURLToPath(new URL('./wait-rule.md', import.meta.url)), 'utf8')
export const WORKER_RULES = `\n\n${WAIT_RULE}When the job is done, send worker_done once.\n`

// run(cmd, args, { cwd, stdin }) -> { code, stdout, stderr }. home: GOD's bot home (state, wiki, router.log). sf: the
// software-factory checkout (bin/dispatch, libexec/god-wiki). python: the interpreter for both (GOD's venv on the Mac).
export function createTools({ home, sf, python, run, now = () => Date.now(), env = process.env }) {
  const ORCA = env.ORCA_CLI_COMMAND || 'orca'
  const FILES = join(home, '.pi', '.router-state', 'specs')
  const writeFile = (text, tag) => { mkdirSync(FILES, { recursive: true }); const f = join(FILES, `${now()}-${tag}.md`); writeFileSync(f, text); return f }
  const out = (r) => ({ code: r.code, stdout: r.stdout, stderr: r.stderr })

  async function orca({ args, files = [] }) {
    const deny = deniedOrca(args)
    if (deny) return { status: 'denied', error: deny }
    const w = args.filter((a) => !String(a).startsWith('-'))
    const full = w[0] === 'bot' && w[1] === 'item' && w[2] === 'set' ? markRecommended(args) : [...args]
    const starts = w[0] === 'orchestration' && w[1] === 'worker-start'
    let briefed = false
    if (starts) {
      // the brief gets the rules, given as --spec <text>, --spec=<text>, --spec-file <path> or --spec-file=<path> (a path relative to
      // GOD's home, where Orca runs); a --spec-file of GOD's own is copied, never edited
      const withRules = (flag, value) => {
        if (flag === '--spec') return String(value) + WORKER_RULES
        const path = resolve(home, String(value))
        return existsSync(path) ? writeFile(readFileSync(path, 'utf8') + WORKER_RULES, 'spec') : null
      }
      for (let i = 0; i < full.length; i++) {
        const [flag, eq] = String(full[i]).match(/^(--spec(?:-file)?)(=.*)?$/s)?.slice(1) ?? []
        if (!flag) continue
        const value = eq !== undefined ? eq.slice(1) : full[i + 1]
        if (value === undefined) continue
        const made = withRules(flag, value)
        if (made === null) continue
        if (eq !== undefined) full[i] = `${flag}=${made}`
        else full[++i] = made
        briefed = true
      }
    }
    for (const { flag, content } of files) {
      const rules = starts && flag === '--spec-file'
      briefed ||= rules
      full.push(flag, writeFile(rules ? content + WORKER_RULES : content, 'orca-file'))
    }
    if (starts && !briefed) {      // never refused (owner, 7 Dec 2026): GOD is told the rules did not go with it
      return { ...out(await run(ORCA, full, { cwd: home })), warning: 'this worker-start had no brief the Waiting and worker_done rules could be added to (no --spec text or readable --spec-file); send them to the worker yourself.' }
    }
    return out(await run(ORCA, full, { cwd: home }))
  }
  async function gh({ args }) {
    const deny = deniedGh(args)
    if (deny) return { status: 'denied', error: deny }
    return out(await run('gh', args, { cwd: home }))
  }
  async function shell({ command }) {
    if (!/^\s*(~|\$HOME|\/Users\/[^/]+)\/\.orca\/bots\/god\/bin\/god\s+(work|idea|sweep|status)\b/.test(String(command)) || /[;&|]/.test(String(command).replace(/"[^"]*"/g, '""')) || /`|\$\(/.test(String(command)))
      return { status: 'denied', error: 'Only `~/.orca/bots/god/bin/god work|idea|sweep|status ...` runs here. Anything to look into, fix, resume or close is `god work`; anything over many projects or machines is `god sweep`.' }
    const deny = deniedShell(command)
    if (deny) return { status: 'denied', error: deny }
    const r = await run('bash', ['-lc', String(command)], { cwd: home })      // the run's own timeout (3 minutes) bounds it
    return { code: r.code, stdout: String(r.stdout).slice(-20000), stderr: String(r.stderr).slice(-4000) }
  }
  async function dispatch({ args, stdin }) {
    const deny = deniedDispatch(args)
    if (deny) return { status: 'denied', error: deny }
    return out(await run(python, [join(sf, 'bin', 'dispatch'), '--state', home, ...args], { cwd: home, stdin: stdin ?? '' }))
  }

  // GOD's memory (ticket #562): read index.md or a page; add a dated claim through libexec/god-wiki.
  const WIKI = join(home, 'wiki')
  async function wiki({ action = 'read', page = 'index', text, supersedes }) {
    if (!/^[a-z0-9][a-z0-9-]*$/i.test(String(page))) return { status: 'denied', error: `page must be a page name inside ${WIKI} (e.g. index, deploys)` }
    if (action === 'read') {
      const f = resolve(WIKI, `${page}.md`)
      if (!f.startsWith(WIKI + sep) || !existsSync(f)) return { status: 'error', error: `no page ${page} in ${WIKI}` }
      return { status: 'ok', text: readFileSync(f, 'utf8') }
    }
    if (action === 'add') {
      if (!text) return { status: 'error', error: 'add needs text' }
      // options first, then `--`, so a claim that starts with '-' stays text
      const args = [join(sf, 'libexec', 'god-wiki'), '--wiki', WIKI, 'add', ...(supersedes ? ['--supersedes', supersedes] : []), '--', page, text]
      return out(await run(python, args, { cwd: home }))
    }
    return { status: 'error', error: 'action is read or add' }
  }

  // What the router did with mail it handled without a model turn.
  async function router_log({ lines = 40 }) {
    const f = join(home, 'router.log')
    if (!existsSync(f)) return { status: 'ok', text: '' }
    const all = readFileSync(f, 'utf8').split('\n')
    if (all[all.length - 1] === '') all.pop()
    return { status: 'ok', text: all.slice(-Math.max(1, Math.min(500, Number(lines) || 40))).join('\n') + '\n' }
  }

  async function workerState(id) {
    const r = await run(ORCA, ['orchestration', 'worker-show', '--dispatch', id, '--json'], { cwd: home })
    if (r.code !== 0) return null
    try { return JSON.parse(r.stdout).result || null } catch { return null }
  }
  // Finds the dispatch's last report or question in Orca's mail (payload.dispatchId), never re-typed by the model.
  async function findReport(dispatch, message_id) {
    const show = await workerState(dispatch)
    const args = ['orchestration', 'inbox', '--full', '--json', '--limit', '1000']
    if (show?.runId) args.push('--run', show.runId)
    const r = await run(ORCA, args, { cwd: home })
    let rows = []
    try { rows = JSON.parse(r.stdout).result.messages || [] } catch { return { error: `could not read Orca mail: ${(r.stderr || r.stdout || '').trim().slice(0, 300)}` } }
    const pay = (m) => { try { return JSON.parse(m.payload || '{}') || {} } catch { return {} } }
    const mine = rows.filter((m) => (message_id ? m.id === message_id : pay(m).dispatchId === dispatch) && ['worker_done', 'question', 'escalation', 'handoff'].includes(m.type))
    mine.sort((a, b) => (a.sequence || 0) - (b.sequence || 0))
    const m = mine[mine.length - 1]
    if (!m) return { error: `no report or question from ${dispatch}${message_id ? ` with id ${message_id}` : ''} in Orca's mail yet` }
    return { m, p: pay(m) }
  }
  async function relay_report({ dispatch, target, message_id }) {
    const warnings = []
    const [kindT, num] = String(target).split(':')
    if (!['item', 'reply', 'ask'].includes(kindT) || (kindT !== 'reply' && !/^\d+$/.test(num || ''))) return { status: 'error', error: `target must be item:<n>, ask:<n> or reply, got ${target}` }
    const found = await findReport(dispatch, message_id)
    if (found.error) return { status: 'error', error: found.error }
    const { m, p } = found
    // Exactly once: a message already posted to this target (a re-delivered wake-up, a second GOD chat) is not posted again.
    const LOG = join(home, '.pi', '.router-state', 'relay.log')
    const logs = [join(home, 'state', 'step-tokens.jsonl'), LOG].filter((f) => existsSync(f))
    const posted = logs.some((f) => readFileSync(f, 'utf8').split('\n').some((line) => {
      try { const e = JSON.parse(line); return e.tool === 'relay_report' && e.message === m.id && e.target === target && e.code === 0 } catch { return false }
    }))
    if (posted) return { status: 'already_posted', target, message: m.id, warnings }
    const text = m.body ?? ''
    const kind = m.type === 'question' ? 'question' : m.type === 'escalation' ? 'blocker' : 'report'
    const routing = `Worker ${dispatch} ${kind}${m.subject ? ` "${m.subject}"` : ''}, unchanged:`
    const post = relayPost(text, routing, RELAY_INLINE_MAX[kindT])
    const textFile = writeFile(post.inline, `relay-${dispatch}`)
    const files = post.attach ? ['--file', writeFile(text, `relay-${dispatch}-full`)] : []
    let args
    if (kindT === 'item') args = ['bot', 'item', 'comment', num, '--text-file', textFile, ...files]
    else if (kindT === 'reply') args = ['bot', 'reply', '--text-file', textFile, ...files]
    else {
      const { options, recommended } = askOptions(p.question ?? text, p.options)
      if (!options.length) return { status: 'needs_options', target, message: m.id, error: NO_OPTIONS, warnings }
      if (!recommended) warnings.push({ code: 'NO_RECOMMENDED', message: 'the worker marked no option as recommended; the options are posted without one.' })
      const q = askLine(p.question ?? text)
      if (!q) warnings.push({ code: 'ASK_LINE_GENERIC', message: 'the worker\'s question has no sentence under 140 characters ending in ?; the ask line points to the quoted question instead.' })
      args = ['bot', 'item', 'set', num, '--status', 'needs-you', '--comment-file', textFile, ...files, '--ask', q || 'Which option do you choose?']
      for (const o of options) args.push('--option', o)
      if (recommended) args.push('--recommended', String(recommended))
    }
    const r = await run(ORCA, args, { cwd: home })
    mkdirSync(join(home, '.pi', '.router-state'), { recursive: true })
    writeFileSync(LOG, JSON.stringify({ time: new Date(now()).toISOString(), tool: 'relay_report', dispatch, message: m.id, target, bytes: post.bytes, attached: post.attach, code: r.code }) + '\n', { flag: 'a' })
    if (r.code !== 0) return { status: 'error', error: (r.stderr || r.stdout || '').trim().slice(0, 600), warnings }
    return { status: 'posted', target, message: m.id, bytes: post.bytes, attached: post.attach, warnings }
  }

  // Starting work: one item, the least-loaded machine, worker-start (--item here, --on plus item link elsewhere), my-pc's one retry. The worker
  // is recorded in code-state.json, which the router reads to retry it in place when it stops (code-first.mjs).
  const STATE = join(home, 'code-state.json')
  const workerConfig = async () => {
    const code = 'import sys, json; sys.path.insert(0, sys.argv[1]); from dispatcher import steps\nw = steps.load_config().worker_for("request"); print(json.dumps({"agent": w.agent, "model": w.model, "effort": w.effort}))'
    const r = await run(python, ['-c', code, sf], { cwd: home })
    try { return JSON.parse(r.stdout) } catch { throw new Error(`could not read worker.roles.request from ${sf}'s dispatcher config: ${(r.stderr || r.stdout).slice(-200)}`) }
  }
  const { start_work } = createStartWork({
    exec: (cmd, argv, o = {}) => run(cmd === 'orca' ? ORCA : cmd, argv, { cwd: home, ...o }),
    store: fileStore(STATE), writeSpec: (text) => writeFile(text, 'brief'), workerRules: WORKER_RULES, config: workerConfig, now,
  })

  return { orca, gh, dispatch, shell, relay_report, wiki, router_log, start_work }
}
