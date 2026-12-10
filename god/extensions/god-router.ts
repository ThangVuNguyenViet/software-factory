// GOD's front desk (ADR 0006, #594), installed into ~/.orca/bots/god/.pi/extensions by libexec/god-install.
// 1. The input hook: worker mail, nudges and the owner's words on a task's item (sf#818) go to bin/dispatch with no model turn: the Pi `input`
//    event returns "handled" (docs/research/orca-dispatcher-facts-261204.md, question a). Only what needs GOD's judgement
//    (an ask, an escalation, the owner's own words) continues to the model.
// 3. The minute check (ADR 0046, dispatcher/minute.py): a watch of the waiting list and a one-minute timer run `dispatch needs-you --plan`
//    (everything waiting on the owner is in Needs you with its page linked; merged, closed or answered items move on), the orca item
//    writes and `--applied`, from this process, which holds GOD's bot token: no chat message, no model turn.
// 2. The tools the front desk needs (../router/tools.mjs): orca, gh, dispatch, relay_report, wiki, router_log, and start_work, GOD's one way
//    to start work. The active tool list is pinned to read, bash, wiki and start_work.
// 4. Code before Haiku (owner, 10 Dec 2026: "If we use a feature of Orca that waste token unnecessarily while we can use deterministic code, we USE
//    CODE"; ../router/code-first.mjs): Orca's known notices are stripped, noise mail is dropped, a successful worker_done closes its item, a worker
//    that stopped is retried in place, a top-level worker is released. Only what needs judgement reaches the dispatcher's path and the model.
// Plain JSON Schema parameters (Pi validates any JSON Schema), so the file imports nothing outside node: and ../router.
import { spawn, spawnSync } from "node:child_process"
import { appendFileSync, existsSync, mkdirSync, readFileSync, watch } from "node:fs"
import { homedir } from "node:os"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { createCodeFirst, fileStore } from "../router/code-first.mjs"
import { postReplies, route, syncNeedsYou } from "../router/core.mjs"
import { FRONT_DESK_TOOLS, createTools } from "../router/tools.mjs"

// <home>/.pi/extensions/god-router.ts -> <home>
const HOME = process.env.DISPATCH_STATE ?? join(dirname(fileURLToPath(import.meta.url)), "..", "..")
const SF = process.env.SOFTWARE_FACTORY ?? join(homedir(), "Workspace/software-factory")
const VENV = join(HOME, "venv/bin/python")
const PYTHON = process.env.DISPATCH_PYTHON ?? (existsSync(VENV) ? VENV : "python3")

function dispatchSync(args: string[], stdin: string) {
  const done = spawnSync(PYTHON, [join(SF, "bin/dispatch"), "--state", HOME, ...args], { input: stdin, encoding: "utf8", cwd: HOME })
  return { code: done.status ?? 1, stdout: done.stdout ?? "" }
}

// async runners for the watcher: the sync never blocks Pi's event loop while a turn runs
function runAsync(cmd: string, argv: string[], stdin = ""): Promise<{ code: number; stdout: string }> {
  return withStdin(cmd, argv, HOME, stdin).then((r) => ({ code: r.code, stdout: r.stdout }))
}
const dispatchAsync = (args: string[], stdin: string) => runAsync(PYTHON, [join(SF, "bin/dispatch"), "--state", HOME, ...args], stdin)
const orcaAsync = (args: string[]) => runAsync("orca", args)

const SAFETY_MS = 60_000     // a change the watch misses (a grill session finishing in its own folder) is synced within a minute
const SETTLE_MS = 1_500      // writes come in bursts (the tick rewrites waiting.json): sync once they settle

// one sync at a time across every Pi process in GOD's folder (owner, 9 Dec 2026: items 373 and 374 for one page, see core.mjs)
const LOCK = join(HOME, "needs-you.lock")

export function watchNeedsYou(log: (line: string) => void, sync = () => syncNeedsYou(dispatchAsync, orcaAsync, { lock: LOCK })) {
  let timer: ReturnType<typeof setTimeout> | null = null
  let running = false
  let again = false
  const go = async () => {
    timer = null
    if (running) { again = true; return }
    running = true
    try {
      const results = await sync()
      if (results === null) again = true      // another process holds the sync: try again once it settles
      else if (results.length) log(JSON.stringify({ action: "needs-you-sync", via: "watch", pid: process.pid, ops: results.length, failed: results.filter((r: any) => !r.ok).length }) + "\n")
    } catch (e) {
      log(JSON.stringify({ action: "needs-you-sync-failed", why: String(e).slice(0, 300) }) + "\n")
    } finally {
      running = false
      if (again) { again = false; soon() }
    }
  }
  const soon = () => { if (!timer) { timer = setTimeout(go, SETTLE_MS); timer.unref?.() } }   // never keeps a process alive on its own
  const WATCHED = new Set(["waiting.json", "owner-pages.json", "task-links.json", "task-events.json", "page-sends.json"])   // task-links: sf#786; task-events: sf#818
  const watchers = []
  try { watchers.push(watch(HOME, (_e, name) => { if (name && WATCHED.has(String(name))) soon() })) } catch {}
  const asks = join(HOME, "asks")
  try { if (existsSync(asks)) watchers.push(watch(asks, () => soon())) } catch {}
  for (const w of watchers) w.unref?.()
  const safety = setInterval(soon, SAFETY_MS)
  safety.unref?.()
  soon()
  return () => { clearInterval(safety); if (timer) clearTimeout(timer); for (const w of watchers) w.close() }
}

// The dispatches the old dispatcher's tasks own (task-links.json): their mail stays on the dispatcher's path (bin/dispatch event), never
// taken over by code-first.mjs, until the dispatcher is deleted (ADR 0046 group 4).
export function dispatcherOwns(id: string): boolean {
  try {
    const links = JSON.parse(readFileSync(join(HOME, "task-links.json"), "utf8"))
    return Object.values(links).some((refs: any) => Array.isArray(refs) && refs.includes(`dispatch:${id}`))
  } catch { return false }
}

// Pi loads this file for every session whose cwd is GOD's home (<home>/.pi/extensions), so a worker started there (god work's
// `--worktree new-child` from GOD's chat) got GOD's front desk: the tools pinned to read and bash, the work guard and the 6000-character
// cut, and refused builds, tests, file writes and lookups (owner, 10 Dec 2026: "Yes, lift the guard for workers", sf#998). A session
// whose first message is Orca's dispatch preamble is a worker: none of GOD's limits apply to it. GOD's own chat keeps them all.
export function isWorkerBrief(text: string): boolean {
  return /You are a dispatched worker\.|^Your task ID is: task_[0-9a-z]+/m.test(text)
}

// What counts as doing the work. Coordinating stays allowed: orca, gh reads and comments, git reads, god, curl, ps, ls, cat.
export function workReason(tool: string, input: any, n: number): string {
  if (tool === "edit" || tool === "write") return "Changing files is doing the work."
  if (tool !== "bash") return n > 12 ? "That is a lot of looking for one message." : ""       // read, wiki
  const c = String(input.command ?? "")
  if (/(^|[\s;&|(\/])god\s+(work|sweep)\b/.test(c)) return "`god work` and `god sweep` are retired: start every job, many-project sweeps included, with the start_work tool."
  if (/(^|[\s;&|(\/])god\s+(idea|status)\b/.test(c)) return ""
  const acts = /^\s*orca\s+(orchestration\s+(send|reply|worker-start|worker-stop|worker-release)|bot\s+item\s+(add|set|done|comment|link|cancel|reassign))\b/.test(c)
  if (n > 12 && !acts) return "That is a lot of looking for one message."
  if (/\bgit\s+(commit|push|merge|rebase|reset|checkout|switch|cherry-pick|am|apply|stash|revert|clean|worktree\s+add)\b/.test(c)) return "Changing a repo is doing the work."
  if (/\bgh\s+pr\s+(merge|create|checkout|edit)\b|\bgh\s+(repo\s+(create|delete)|release\s+create)\b/.test(c)) return "Merging or opening PRs is doing the work."
  if (/\b(npm|pnpm|yarn|bun|npx|pytest|vitest|jest|flutter|dart|cargo|make|tsc|eslint|xcodebuild|gradle|pip3?\s+install|brew\s+install)\b/.test(c)) return "Building or testing is doing the work."
  if (/\bsed\s+-i|\bperl\s+-i|(^|[^>2&])>{1,2}\s*(~\/Workspace|\/Users\/[^/]+\/Workspace)|\brm\s+-r/.test(c)) return "Changing files is doing the work."
  return ""
}

// pi.exec takes no stdin; this runs a command with stdin without blocking Pi's event loop (dispatch event runs a tick)
function withStdin(cmd: string, argv: string[], cwd: string, stdin: string): Promise<{ code: number; stdout: string; stderr: string }> {
  return new Promise((done) => {
    const child = spawn(cmd, argv, { cwd, timeout: 180_000 })
    let stdout = "", stderr = ""
    child.stdout.on("data", (d) => { stdout += d })
    child.stderr.on("data", (d) => { stderr += d })
    child.on("error", (e) => done({ code: 1, stdout, stderr: stderr + String(e) }))
    child.on("close", (code) => done({ code: code ?? 1, stdout, stderr }))
    child.stdin.end(stdin)
  })
}

const str = (description: string) => ({ type: "string", description })
const obj = (properties: Record<string, unknown>, required: string[] = []) => ({ type: "object", properties, required, additionalProperties: false })
const args = (what: string) => ({ type: "array", items: { type: "string" }, description: what })

const SCHEMAS: Record<string, [string, unknown]> = {
  start_work: ["Start work, the only way you start any: one worker doing a whole job (a sweep over many projects, PRs or machines is one worker doing all of it). Pass `words` = his request exactly as he wrote it, `repo` = owner/repo (default the factory), `machine` = local, brother-vm or my-pc only when the job needs that machine (this Mac for his pages, UI, Chrome or a Mac path; the machine that holds a session he names; else leave it out and the least-loaded machine is picked). Code opens one item for the request, places a Sonnet worker, links it and records it; when the worker stops code retries it in place, and the item closes when it reports done.",
    obj({ words: str("His request, his exact words"), repo: str("owner/repo, default ThangVuNguyenViet/software-factory"), machine: { type: "string", enum: ["local", "brother-vm", "my-pc"], description: "Only when the job needs that machine" }, title: str("Optional short title for the item") }, ["words"])],
  orca: ["Run the Orca CLI with an argument list: bot items, orchestration (send, check, worker-show, worker-read; workers start only through start_work), terminal read/send, agent read, worktree ps, repo and host list... Multiline text: pass files [{flag:'--text-file', content}]. Not available: computer, worktree create (a worker's --worktree new-child makes one), automations create/run/edit.",
    obj({ args: args("Arguments after `orca`"), files: { type: "array", items: obj({ flag: { type: "string" }, content: { type: "string" } }, ["flag", "content"]) } }, ["args"])],
  gh: ["Run the GitHub CLI with an argument list (no shell): issue, pr, run verbs, to read. A product idea is `god idea`, never an issue you file here. gh api is not available.",
    obj({ args: args("Arguments after `gh`") }, ["args"])],
  dispatch: ["Run the dispatcher (bin/dispatch, plain code) on GOD's state: status, sessions --open, route, file-change, state, doctor, pages, adopt, event (text in stdin) and the rest. Not available: approve, review-answer, tick, loop, launchd; --state and --config are fixed.",
    obj({ args: args("Verb and its arguments, e.g. [\"status\"]"), stdin: str("Text for `event` (one mail)") }, ["args"])],
  shell: ["Run `~/.orca/bots/god/bin/god idea|status ...` (SOUL.md). Anything that needs looking into (logs, code, PRs, pages) is start_work, not your own commands. Not available: merges, git push, the owner's gates, the dispatcher's tick or loop, rm -r.",
    obj({ command: str("The bash command") }, ["command"])],
  relay_report: ["Post a worker's last report or question to the owner BYTE FOR BYTE (never re-type, summarise or shorten it). You choose only the dispatch and where it goes: item:<n> (item comment) or reply (the thread or chat that woke you). A question for the owner is never posted as options on an item: it goes to start_work as 'build a one-question page for the owner: <question>' (owner, 4 Dec 2026; ADR 0046 round 2.4).",
    obj({ dispatch: str("ctx_... of the worker that reported"), target: str("item:<n> or reply"), message_id: str("msg_... of the exact mail, if you have it") }, ["dispatch", "target"])],
  wiki: ["GOD's memory, a dated wiki (~/.orca/bots/god/wiki). read: index.md (default) or a page by name; read index first. add: one dated claim to a page (supersedes eNN when it replaces an older claim). Never write MEMORY.md.",
    obj({ action: { type: "string", enum: ["read", "add"] }, page: str("Page name without .md, default index"), text: str("add: the claim"), supersedes: str("add: the id it replaces, e.g. e012") })],
  router_log: ["The last lines of router.log: what the router did with mail it handled without you (worker_done, nudges, page Sends).",
    obj({ lines: { type: "number", description: "How many lines, default 40" } })],
}

export default function (pi: any) {
  const run = async (cmd: string, argv: string[], opts: { cwd?: string; stdin?: string } = {}) => {
    if (opts.stdin) return withStdin(cmd, argv, opts.cwd ?? HOME, opts.stdin)
    const r = await pi.exec(cmd, argv, { timeout: 180_000, cwd: opts.cwd ?? HOME })
    return { code: r.code, stdout: r.stdout ?? "", stderr: r.stderr ?? "" }
  }
  const tools: Record<string, (p: any) => Promise<unknown>> = createTools({ home: HOME, sf: SF, python: PYTHON, run })
  for (const name of FRONT_DESK_TOOLS) {
    const [description, parameters] = SCHEMAS[name]
    pi.registerTool({
      name, label: name, description, parameters,
      async execute(_id: string, params: any) {
        return { content: [{ type: "text", text: JSON.stringify(await tools[name](params ?? {}), null, 2) }], details: {} }
      },
    })
  }
  // "unknown" until the session's first message; a worker (isWorkerBrief) gets back every tool and none of the limits below
  let role: "unknown" | "god" | "worker" = "unknown"
  const pin = () => { if (role !== "worker") pi.setActiveTools(["read", "bash", ...FRONT_DESK_TOOLS]) }    // Pi's own read and bash, minus edit and write (owner, 9 Dec 2026)
  const logLine = (line: string) => { mkdirSync(HOME, { recursive: true }); appendFileSync(join(HOME, "router.log"), `${new Date().toISOString()} ${line}`) }
  let stopWatch: (() => void) | null = null
  pi.on("session_start", async () => {
    pin()
    if (!stopWatch && !process.env.GOD_NO_WATCH) stopWatch = watchNeedsYou(logLine)
  })
  const becomeWorker = () => {
    role = "worker"
    stopWatch?.(); stopWatch = null      // the Needs-you sync is GOD's chat's job
    const all: string[] = (pi.getAllTools?.() ?? []).map((t: any) => t.name)
    pi.setActiveTools([...new Set(["read", "bash", "edit", "write", ...all])].filter((n) => !FRONT_DESK_TOOLS.includes(n)))
    logLine(JSON.stringify({ action: "worker-session", why: "first message is an Orca dispatch preamble: GOD's front desk is off" }) + "\n")
  }
  pi.on("session_shutdown", async () => { stopWatch?.(); stopWatch = null })
  pi.on("before_agent_start", async () => { pin() })


  // The one limit on an otherwise out-of-the-box Orca bot (owner, 9 Dec 2026: "remove Just the thing so prevent it from doing the
  // actual work, leading to the context pollution ... don't remove too much"). GOD coordinates with orca, gh, git reads and its
  // own commands; doing the work (changing code or files, building, testing, merging, long digging) goes to a worker.
  let calls = 0
  pi.on("before_agent_start", async () => { calls = 0 })
  pi.on("tool_call", async (event: any) => {
    if (role === "worker") return
    const why = workReason(event.toolName, event.input ?? {}, ++calls)
    if (why) return { block: true, reason: `${why} That is a worker's job: hand it over with the start_work tool (one worker, one job, a whole sweep included).` }
    if (event.toolName === "read" && !(event.input?.limit > 0 && event.input.limit <= 200)) event.input.limit = 200
  })
  pi.on("tool_result", async (event: any) => {
    if (role === "worker") return
    const text = (event.content ?? []).map((c: any) => c.text ?? "").join("\n")
    if (text.length > 6000) return { content: [{ type: "text", text: text.slice(0, 6000) + `\n[... ${text.length - 6000} more characters cut: a deeper look is a worker's job]` }] }
  })

  const exec = (cmd: string, argv: string[], o: { stdin?: string } = {}) => withStdin(cmd, argv, HOME, o.stdin ?? "")
  const codeFirst = createCodeFirst({ exec, store: fileStore(join(HOME, "code-state.json")), log: (o: unknown) => logLine(JSON.stringify(o) + "\n"), dispatcherOwns })
  let resumed = false
  pi.on("input", async (event: { text: string }) => {
    if (role === "unknown") isWorkerBrief(event.text ?? "") ? becomeWorker() : (role = "god")
    if (role === "worker") return { action: "continue" }     // a worker's own mail is its own, never routed as GOD's
    if (!resumed) { resumed = true; codeFirst.resumePending() }
    // owner, 10 Dec 2026, ADR 0046 group 1: what needs no judgement is decided in code here, before the dispatcher's path and the model
    const first = await codeFirst.process(event.text ?? "")
    if (first.handled) return { action: "handled" }
    const text = first.text
    const result = route(text, dispatchSync)
    if (result.replies?.length) await postReplies(result.replies, orcaAsync)    // sf#818: a task with no live worker hears which step holds it
    if (!result.handled && result.text) {
      // sf#655: the model gets only the mails the dispatcher left; the whole delivery's lines stay in router.log for "what happened"
      mkdirSync(HOME, { recursive: true })
      appendFileSync(join(HOME, "router.log"), `${new Date().toISOString()} ${result.log}`)
      return { action: "transform", text: result.text }
    }
    if (!result.handled) return first.changed ? { action: "transform", text } : { action: "continue" }
    // a handled mail leaves no model note: GOD answers "what happened" from this file (router_log)
    mkdirSync(HOME, { recursive: true })
    appendFileSync(join(HOME, "router.log"), `${new Date().toISOString()} ${result.log}`)
    return { action: "handled" }
  })
}
