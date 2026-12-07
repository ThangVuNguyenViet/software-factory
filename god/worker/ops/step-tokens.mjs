#!/usr/bin/env node
// Token log (owner, 3 Dec): appends one line per step to state/step-tokens.jsonl, a plain file the owner can read.
// Usage: node bin/ops/step-tokens.mjs --dispatch <ctx> [--item <n>] [--role <role>] [--step <name>]
// Called by `review-gate.mjs telemetry --record` on every worker_done. A field no reliable source has is "unavailable".
//
// How it measures:
//   - Worker tokens: telemetry() (review-gate.mjs) finds the worker's Pi session log; this script sums input, output,
//     cacheRead and cacheWrite over that dispatch's assistant messages (the same slice telemetry uses).
//   - Router tokens: GOD's own Pi session logs (~/.pi/agent/sessions/--<GOD home>--/*.jsonl), summed over assistant
//     messages written since the previous line in step-tokens.jsonl. That is the router's own cost per event.
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = dirname(dirname(dirname(fileURLToPath(import.meta.url))));
const STATE_DIR = process.env.GOD_STATE_DIR || join(ROOT, 'state');
const LOG = join(STATE_DIR, 'step-tokens.jsonl');
const PI_SESSIONS = process.env.GOD_PI_SESSIONS || join(homedir(), '.pi', 'agent', 'sessions');
const GOD_SESSIONS = join(PI_SESSIONS, `--${ROOT.replace(/^\//, '').replace(/\//g, '-')}--`);
const U = 'unavailable';

const jsonl = (f) => readFileSync(f, 'utf8').split('\n').filter(Boolean).map((l) => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean);
const add = (t, u) => { t.input += u.input || 0; t.output += u.output || 0; t.cacheRead += u.cacheRead || 0; t.cacheWrite += u.cacheWrite || 0; t.turns++; };
const zero = () => ({ input: 0, output: 0, cacheRead: 0, cacheWrite: 0, turns: 0 });

// Sum one dispatch's slice of a worker session (user message carrying `--dispatch-id <ctx>` starts it).
export function workerTokens(sessionFile, dispatch) {
  const t = zero(); const models = new Set(); let inSlice = false; let missing = 0;
  for (const o of jsonl(sessionFile)) {
    const m = o.message || {};
    if (m.role === 'user' && JSON.stringify(m.content ?? '').includes('--dispatch-id ctx_')) inSlice = JSON.stringify(m.content).includes(`--dispatch-id ${dispatch}`);
    if (!inSlice || o.type !== 'message' || m.role !== 'assistant') continue;
    if (m.provider && m.model) models.add(`${m.provider}/${m.model}`);
    if (!m.usage) { missing++; continue; }
    add(t, m.usage);
  }
  return { ...t, models: [...models], missing };
}

// Router tokens: GOD's own assistant messages after `sinceMs`.
export function routerTokens(sinceMs, dir = GOD_SESSIONS) {
  if (!existsSync(dir)) return null;
  const t = zero();
  for (const f of readdirSync(dir).filter((x) => x.endsWith('.jsonl')).map((x) => join(dir, x))) {
    if (statSync(f).mtimeMs < sinceMs) continue;
    for (const o of jsonl(f)) {
      const m = o.message || {};
      const ts = Date.parse(o.timestamp || '') || m.timestamp || 0;
      if (o.type === 'message' && m.role === 'assistant' && m.usage && ts > sinceMs) add(t, m.usage);
    }
  }
  return t;
}

function lastLineTime() {
  if (!existsSync(LOG)) return 0;
  const lines = readFileSync(LOG, 'utf8').trim().split('\n');
  try { return Date.parse(JSON.parse(lines[lines.length - 1]).time) || 0; } catch { return 0; }
}

export function stepLine({ dispatch, item, role, step, telemetry: t }) {
  const line = { time: new Date().toISOString(), item: item ?? U, role: role ?? U, step: step ?? 'worker_done', dispatch, model: t?.model ?? U,
    input: U, output: U, cacheRead: U, cacheWrite: U, router: U, notes: [] };
  const src = (t?.sources || []).find((x) => x.startsWith('pi-session:'));
  if (src) {
    const w = workerTokens(src.slice('pi-session:'.length), dispatch);
    if (w.turns && !w.missing) Object.assign(line, { input: w.input, output: w.output, cacheRead: w.cacheRead, cacheWrite: w.cacheWrite, turns: w.turns });
    else line.notes.push(w.missing ? `${w.missing} assistant messages had no usage` : 'dispatch slice has no assistant messages');
  } else line.notes.push(...(t?.notes || ['no Pi session log for this worker']));
  const since = lastLineTime();
  const r = since ? routerTokens(since) : null;
  if (!since) line.notes.push('router: first line in the log, so there is no earlier event to measure from');
  else if (r) line.router = { input: r.input, output: r.output, cacheRead: r.cacheRead, cacheWrite: r.cacheWrite, turns: r.turns };
  else if (since) line.notes.push(`no GOD session dir ${GOD_SESSIONS}`);
  if (!line.notes.length) delete line.notes;
  return line;
}

export function record(args) {
  const line = stepLine(args);
  mkdirSync(STATE_DIR, { recursive: true });
  appendFileSync(LOG, JSON.stringify(line) + '\n');
  return line;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const a = {}; const v = process.argv.slice(2);
  for (let i = 0; i < v.length; i++) if (v[i].startsWith('--')) a[v[i].slice(2)] = v[i + 1] && !v[i + 1].startsWith('--') ? v[++i] : true;
  if (!a.dispatch) { console.error('Usage: step-tokens.mjs --dispatch <ctx> [--item <n>] [--role <role>] [--step <name>]'); process.exit(2); }
  const { telemetry } = await import('../review-gate.mjs');
  console.log(JSON.stringify(record({ ...a, telemetry: telemetry(a.dispatch) })));
}
