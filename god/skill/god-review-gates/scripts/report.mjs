#!/usr/bin/env node
// Read-only gatherer for GOD's status reports. Runs only: orca bot item list,
// orca bot work list, queue.mjs status, gh pr view, and reads the gate state (approvals, rounds, blockers).
// Moved from ~/.orca/bots/god/skills/orchestrator-report (item 68): the gate state comes from lib/io.mjs stateDir(),
// the queue from GOD_QUEUE (default <home>/bin/queue.mjs); adds review rounds and the blocked-per-item section.
// Never writes items, starts workers or edits files.
//
// Usage: node report.mjs [--json|--text] [--bot god] [--home <bot home>] [--repo <owner/repo>]
//                        [--idle-hours 3] [--fixture <dir>]
// --fixture <dir> replaces live calls with files so the output is reproducible:
//   items.json, work.json (raw `--json` output), queue.txt, gh/<owner>__<repo>__<n>.json
//   (a missing gh file behaves like a gh failure), approvals/*.json (else <home>/state/approvals).
import { execFileSync } from 'node:child_process';
import { readFileSync, readdirSync, existsSync } from 'node:fs';
import { join, dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import os from 'node:os';
import { stateDir } from './lib/io.mjs';
import { blockedReport } from './lib/blocked.mjs';
import { emptyRounds, fullCount, lastCounted } from './lib/rounds.mjs';

const argv = process.argv.slice(2);
const opt = (n, d) => { const i = argv.indexOf(`--${n}`); return i >= 0 && argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[i + 1] : d; };
const has = (n) => argv.includes(`--${n}`);
const bot = opt('bot', 'god');
const home = resolve(opt('home', process.env.GOD_HOME || join(os.homedir(), '.orca/bots', bot)));
const fixture = opt('fixture', null);
const repoFilter = opt('repo', null);
const idleMs = Number(opt('idle-hours', '3')) * 3600e3;
const wantText = has('text') || !has('json');
const now = Date.now();
const errors = [];

const run = (cmd, args, cwd) => execFileSync(cmd, args, { encoding: 'utf8', cwd, timeout: 60000, stdio: ['ignore', 'pipe', 'pipe'] });
const unwrap = (s) => { const j = JSON.parse(s); return j.result ?? j; };
const short = (s) => (s ? String(s).slice(0, 8) : null);

function load(name, live, fix) {
  try { return fixture ? fix() : live(); }
  catch (e) { errors.push(`${name}: ${String(e.message || e).split('\n')[0]}`); return null; }
}

// ---- Orca records ----
const items = (load('item list', () => unwrap(run('orca', ['bot', 'item', 'list', '--bot', bot, '--json', '--limit', '100'])),
  () => unwrap(readFileSync(join(fixture, 'items.json'), 'utf8')))?.items) ?? [];
const work = (load('work list', () => unwrap(run('orca', ['bot', 'work', 'list', '--bot', bot, '--json'])),
  () => unwrap(readFileSync(join(fixture, 'work.json'), 'utf8')))?.items) ?? [];
const queueText = load('queue status', () => run('node', [process.env.GOD_QUEUE || join(home, 'bin/queue.mjs'), 'status'], home),
  () => readFileSync(join(fixture, 'queue.txt'), 'utf8'));

// ---- approvals ----
const gateState = fixture && existsSync(join(fixture, 'state')) ? join(fixture, 'state') : stateDir();
const apDir = fixture && existsSync(join(fixture, 'approvals')) ? join(fixture, 'approvals') : join(gateState, 'approvals');
const rounds = (() => { try { return JSON.parse(readFileSync(join(gateState, 'rounds.json'), 'utf8')); } catch { return emptyRounds(); } })();
const blocked = (() => { try { return blockedReport(gateState); } catch (e) { errors.push(`blocked: ${e.message}`); return {}; } })();
const approvals = [];
try {
  for (const f of readdirSync(apDir)) {
    if (!f.endsWith('.json')) continue;
    try { const a = JSON.parse(readFileSync(join(apDir, f), 'utf8')); if (a.pr && a.head) approvals.push(a); }
    catch { errors.push(`approval ${f}: unreadable`); }
  }
} catch (e) { if (e.code !== 'ENOENT') errors.push(`approvals: ${String(e.message).split('\n')[0]}`); } // a fresh state has no approvals yet

// ---- PR refs per item ----
const prRefs = new Map(); // ref -> {itemNumbers:Set, orcaState}
for (const it of items) for (const l of it.links ?? []) {
  const p = l.pr; if (!p || !p.ref) continue;
  if (!prRefs.has(p.ref)) prRefs.set(p.ref, { items: new Set(), orcaState: p.state });
  prRefs.get(p.ref).items.add(it.number);
}
for (const it of items) for (const l of it.links ?? []) if (l.kind === 'pr' && l.ref && !prRefs.has(l.ref)) prRefs.set(l.ref, { items: new Set([it.number]), orcaState: null });
for (const it of items) for (const l of it.links ?? []) if (l.kind === 'pr' && l.ref) prRefs.get(l.ref)?.items.add(it.number);

function ghView(ref) {
  const m = /^(.+)#(\d+)$/.exec(ref); if (!m) return { error: 'bad ref' };
  const [, repo, n] = m;
  const fields = 'number,title,url,state,isDraft,mergedAt,headRefOid,baseRefName,mergeable,reviewDecision,statusCheckRollup';
  try {
    const raw = fixture ? readFileSync(join(fixture, 'gh', `${repo.replace('/', '__')}__${n}.json`), 'utf8')
      : run('gh', ['pr', 'view', n, '-R', repo, '--json', fields]);
    return { repo, data: JSON.parse(raw) };
  } catch (e) { return { repo, error: String(e.stderr || e.message || e).split('\n')[0].slice(0, 160) }; }
}
function ci(rollup) {
  if (!Array.isArray(rollup)) return 'unknown';
  if (!rollup.length) return 'none reported';
  let ok = 0, bad = 0, pend = 0;
  for (const c of rollup) {
    const s = (c.conclusion || c.state || c.status || '').toUpperCase();
    if (['SUCCESS', 'NEUTRAL', 'SKIPPED'].includes(s)) ok++;
    else if (['FAILURE', 'ERROR', 'TIMED_OUT', 'CANCELLED', 'ACTION_REQUIRED', 'STARTUP_FAILURE'].includes(s)) bad++;
    else pend++;
  }
  return bad ? `failing (${bad} failed, ${ok} ok, ${pend} pending)` : pend ? `pending (${ok} ok, ${pend} pending)` : `passing (${ok} checks)`;
}

const prs = [];
for (const [ref, meta] of prRefs) {
  if (repoFilter && !ref.startsWith(repoFilter + '#')) continue;
  const g = ghView(ref);
  const pr = { ref, items: [...meta.items].sort((a, b) => a - b), url: g.data?.url ?? null };
  if (g.error || !g.data) {
    Object.assign(pr, { live: false, state: 'unknown', head: 'unknown', ci: 'unknown', approval: 'unknown', gh_error: g.error ?? 'no data', orca_last_seen_state: meta.orcaState });
  } else {
    const d = g.data;
    const state = d.mergedAt || d.state === 'MERGED' ? 'merged' : d.state === 'CLOSED' ? 'closed' : d.isDraft ? 'draft' : 'open';
    const mine = state === 'merged' || state === 'closed' ? [] : approvals.filter((a) => a.pr === ref);
    const okHere = mine.find((a) => a.head === d.headRefOid && a.verdict === 'approve');
    const sameHeadOther = mine.find((a) => a.head === d.headRefOid);
    let approval, approved_head = null;
    if (okHere) { approval = 'approved'; approved_head = short(okHere.head); }
    else if (sameHeadOther) { approval = `reviewed, verdict ${sameHeadOther.verdict}`; }
    else if (mine.length) { const last = mine.sort((a, b) => String(b.verifiedAt).localeCompare(String(a.verifiedAt)))[0]; approval = 'stale'; approved_head = short(last.head); }
    else approval = state === 'merged' || state === 'closed' ? 'n/a (' + state + ')' : 'none';
    const rec = rounds.prs[ref];
    pr.rounds = rec ? { full: fullCount(rec), last: lastCounted(rec) ? `${lastCounted(rec).n} ${lastCounted(rec).status} @${short(lastCounted(rec).head)}` : null, implementor: rec.implementor?.dispatch ?? null } : null;
    Object.assign(pr, { live: true, title: d.title, state, head: short(d.headRefOid), head_full: d.headRefOid, ci: ci(d.statusCheckRollup),
      review_decision: d.reviewDecision || null, mergeable: d.mergeable ?? null, approval, approved_head });
  }
  prs.push(pr);
}
const prByRef = Object.fromEntries(prs.map((p) => [p.ref, p]));

// ---- items ----
const lastReport = (it) => {
  const ds = (it.links ?? []).filter((l) => l.kind === 'dispatch' && l.report).sort((a, b) => (b.settledAt ?? 0) - (a.settledAt ?? 0));
  return ds[0] ? { dispatch: ds[0].ref, subject: ds[0].report.subject } : null;
};
const normQ = (q) => {
  if (!q) return null;
  if (typeof q === 'string') return { gist: q, decisions: [] };
  return { gist: String(q.gist ?? q.text ?? '').split('\n\n1.')[0].slice(0, 600),
    decisions: (q.decisions ?? []).map((d) => ({ question: d.question, options: (d.replies ?? []).map((r) => r.label + (r.recommended ? ' (recommended)' : '')) })) };
};
const outItems = items.map((it) => {
  const linked = [...new Set((it.links ?? []).map((l) => l.pr?.ref || (l.kind === 'pr' ? l.ref : null)).filter(Boolean))];
  const disp = (it.links ?? []).filter((l) => l.kind === 'dispatch');
  const flags = [];
  const open = ['in_progress', 'waiting', 'needs_you', 'planned'].includes(it.status);
  const prObjs = linked.map((r) => prByRef[r]).filter(Boolean);
  if (open && prObjs.length && prObjs.every((p) => p.state === 'merged')) flags.push('all linked PRs merged but item still open: ready to close or re-plan');
  else for (const p of prObjs) if (open && p.state === 'merged') flags.push(`${p.ref} is merged (do not list as open)`);
  for (const p of prObjs) if (p.state === 'closed') flags.push(`${p.ref} closed without merge`);
  return { number: it.number, title: it.title, status: it.status, done_means: it.doneMeans, question: normQ(it.question), wait: it.wait?.text ?? null,
    prs: linked, dispatches: disp.map((d) => ({ ref: d.ref, state: d.state })), last_report: lastReport(it), flags, updated_at: it.updatedAt };
});

const needsYou = outItems.filter((i) => i.status === 'needs_you' || (i.question && ['in_progress', 'waiting', 'needs_you'].includes(i.status)));
const openItems = outItems.filter((i) => ['in_progress', 'waiting', 'planned'].includes(i.status) && !needsYou.includes(i));

// ---- workers needing a nudge ----
const itemOfDispatch = {};
for (const it of items) for (const l of it.links ?? []) if (l.kind === 'dispatch') itemOfDispatch[l.ref] = it.number;
const openNums = new Set(outItems.filter((i) => ['in_progress', 'waiting', 'needs_you'].includes(i.status)).map((i) => i.number));
const nudge = [];
for (const w of work) {
  const it = itemOfDispatch[w.dispatchId]; const age = w.startedAt ? now - w.startedAt : null;
  if (w.state === 'working' && age != null && age > idleMs) nudge.push({ dispatch: w.dispatchId, item: it ?? null, state: w.state, reason: `working for ${Math.round(age / 3600e3 * 10) / 10}h, check it is still moving` });
  else if (!['working', 'completed'].includes(w.state) && (it == null || openNums.has(it))) nudge.push({ dispatch: w.dispatchId, item: it ?? null, state: w.state, reason: `worker is ${w.state} while its item is open` });
}
const running = work.filter((w) => w.state === 'working').map((w) => ({ dispatch: w.dispatchId, item: itemOfDispatch[w.dispatchId] ?? null, title: (w.title || '').slice(0, 80), agent: w.agent, started_at: w.startedAt }));

// ---- approvals roll-up and next ----
const openPrs = prs.filter((p) => p.live && ['open', 'draft'].includes(p.state));
const approved = openPrs.filter((p) => p.approval === 'approved');
const stale = openPrs.filter((p) => p.approval === 'stale');
const unreviewed = openPrs.filter((p) => !['approved', 'stale'].includes(p.approval));
const next = [];
for (const p of approved) next.push({ kind: 'owner-merge', text: `${p.ref} @${p.head} approved at its live head: ready for the owner to merge`, pr: p.ref });
for (const p of stale) next.push({ kind: 're-review', text: `${p.ref} moved from ${p.approved_head} to ${p.head} after approval: needs a fresh independent review`, pr: p.ref });
for (const p of unreviewed) next.push({ kind: 'review', text: `${p.ref} @${p.head} has no independent approval: queue a reviewer`, pr: p.ref });
for (const i of outItems.filter((x) => x.status === 'planned')) next.push({ kind: 'start', text: `item ${i.number} is planned: ${i.title}`, item: i.number });
for (const i of outItems) if (i.flags.some((f) => f.startsWith('all linked'))) next.push({ kind: 'close', text: `item ${i.number}: all PRs merged, close or re-plan`, item: i.number });

const digest = {
  generated_at: new Date(now).toISOString(), bot, source: fixture ? 'fixture' : 'live',
  errors, needs_you: needsYou, running, items: openItems, prs, approvals: {
    approved: approved.map((p) => p.ref), stale: stale.map((p) => p.ref), none: unreviewed.map((p) => p.ref), unknown: prs.filter((p) => !p.live).map((p) => p.ref) },
  nudge, blocked, queue: queueText ? queueText.trim() : 'unknown', next,
  counts: { needs_you: needsYou.length, open_items: openItems.length, open_prs: openPrs.length, merged_prs: prs.filter((p) => p.state === 'merged').length },
};

if (!wantText || has('json')) { console.log(JSON.stringify(digest, null, 2)); process.exit(0); }

// ---- text ----
const L = [];
const apTxt = (p) => p.approval === 'approved' ? 'APPROVED @' + p.approved_head : p.approval === 'stale' ? `STALE approval (was @${p.approved_head})` : p.approval === 'none' ? 'no independent approval' : p.approval.startsWith('n/a') ? '' : p.approval;
const pl = (p) => p.live ? `${p.ref} [${p.state}] @${p.head} CI ${p.ci}${apTxt(p) ? '; ' + apTxt(p) : ''}${p.rounds ? `; review rounds ${p.rounds.full} full, last ${p.rounds.last}` : ''}`
  : `${p.ref} [unknown] gh failed: ${p.gh_error}`;
L.push(`GOD status ${digest.generated_at} (${digest.source}). Open items ${digest.counts.open_items + digest.counts.needs_you}, open PRs ${digest.counts.open_prs}, merged PRs linked ${digest.counts.merged_prs}`);
if (errors.length) L.push('Gather errors (treat as unknown): ' + errors.join(' | '));
L.push('', '1. NEEDS YOU');
if (!needsYou.length) L.push('  none');
for (const i of needsYou) {
  L.push(`  item ${i.number} ${i.title}`);
  if (!i.question) L.push('    (status needs_you but no question recorded; read the item)');
  else { L.push(`    context: ${i.question.gist}`); i.question.decisions.forEach((d, n) => L.push(`    Q${n + 1}: ${d.question}  options: ${d.options.join(' | ')}`)); }
}
L.push('', '2. RUNNING / OPEN WORK');
for (const i of openItems) {
  L.push(`  item ${i.number} [${i.status}] ${i.title}`);
  if (i.wait) L.push(`    waiting: ${i.wait}`);
  for (const r of i.prs) if (prByRef[r]) L.push(`    PR ${pl(prByRef[r])}`);
  if (i.last_report) L.push(`    last report (${i.last_report.dispatch}): ${i.last_report.subject}`);
  for (const f of i.flags) L.push(`    FLAG: ${f}`);
}
L.push('', '3. APPROVALS (live head vs approved head)');
L.push(`  approved: ${approved.map((p) => `${p.ref}@${p.head}`).join(', ') || 'none'}`);
L.push(`  stale (PR moved after approval): ${stale.map((p) => `${p.ref} ${p.approved_head}->${p.head}`).join(', ') || 'none'}`);
L.push(`  no independent approval: ${unreviewed.map((p) => `${p.ref}@${p.head}`).join(', ') || 'none'}`);
if (digest.approvals.unknown.length) L.push(`  unknown (gh failed): ${digest.approvals.unknown.join(', ')}`);
L.push('', '4. NEEDS A NUDGE');
if (!nudge.length) L.push('  none');
for (const n of nudge) L.push(`  ${n.dispatch} (item ${n.item ?? '?'}): ${n.reason}`);
L.push('', '4b. BLOCKED, PER ITEM');
if (!Object.keys(blocked).length) L.push('  none');
for (const [it, rows] of Object.entries(blocked)) { L.push(`  item ${it}`); for (const r of rows) L.push(`    ${r.kind}: ${r.why}`); }
L.push('', '5. QUEUE AND GATE', ...(queueText ? queueText.trim().split('\n').map((x) => '  ' + x) : ['  unknown']));
L.push('', '6. COULD QUEUE NEXT');
if (!next.length) L.push('  nothing obvious');
for (const n of next) L.push(`  - ${n.text}`);
console.log(L.join('\n'));
