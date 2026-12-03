#!/usr/bin/env node
// PRIVILEGED. The only writer of approvals, findings and review rounds. Installed outside every shared skill directory
// (see god/docs/trust-boundary.md); its state directory is GOD_STATE_DIR / GOD_GATES_CONFIG (lib/io.mjs stateDir).
//
//   verify    --manifest <review-manifest.json>
//             Checks the reviewer's v2 manifest against GitHub, Orca and the round counter. Approve -> approvals/<key>.json
//             (exit 0). Must-Fix -> findings/<key>.json and findings/<key>.md, the brief for the ORIGINAL implementor
//             (exit 3). ADVISORY since 2026-12-03 (owner: remove checks and restrictions for now): every doubt is printed as
//             an ADVISORY, written into the approval as `advisories`, and the verdict is recorded anyway. Only a manifest that
//             cannot be recorded (not JSON, no valid verdict, pr, head or base) or a PR with no queued round to settle stops it
//             (exit 1). Before 2026-12-03 any doubt was refused (exit 1) and the round left unchanged.
//   bind      --pr o/r#n --head <sha> --reviewer-dispatch <ctx>
//             Records the reviewer dispatch when queue.mjs could not parse it from worker-start output.
//   abandon   --pr o/r#n --round <n> --reason <text> [--manifest <refused manifest> | --no-manifest]
//             Marks an in-flight round incomplete (reviewer died, stale head). Not counted toward the cap. Advisory: a reviewer
//             Orca shows as finished is abandoned with a warning (was: refused unless its manifest is one verify refuses).
//   implementor --pr o/r#n --dispatch <ctx> [--terminal <handle>] [--item <n>]
//             Records the original implementor before the first review. Advisory: changing it once set warns and records the new one.
//   rounds    [--pr o/r#n]   Prints the round counter.
//   telemetry --dispatch <ctx> [--record]
//
// Env (tests): ORCA_CLI_COMMAND, GOD_GH_COMMAND, GOD_STATE_DIR, GOD_GATES_CONFIG, GOD_PI_SESSIONS.
import { execFileSync } from 'node:child_process';
import { appendFileSync, copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, extname, isAbsolute, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { die, keyOf, parseArgs, readJson, sha256, stateDir, stateDirProblem, warn, writeJson } from '../lib/io.mjs';
import { makeLock } from '../lib/lock.mjs';
import { CTX_RE, FULL_ROUND_CAP, OPUS_EFFORT, PRIORITIES, PR_RE, REVIEWER_AGENT, REVIEWER_MODEL, SHA_RE } from '../lib/policy.mjs';
import { emptyRounds, ensurePr, findRound, inFlight } from '../lib/rounds.mjs';
import { uiCheckProblems, visualProblems } from '../lib/ui.mjs';
import { prLive } from '../lib/approval.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const STATE = stateDir();
const ROUNDS = join(STATE, 'rounds.json');
const APPROVALS = join(STATE, 'approvals');
const FINDINGS = join(STATE, 'findings');
const ORCA = process.env.ORCA_CLI_COMMAND || 'orca';
const PI_SESSIONS = process.env.GOD_PI_SESSIONS || join(homedir(), '.pi', 'agent', 'sessions');

function workerShow(dispatch) {
  try {
    return JSON.parse(execFileSync(ORCA, ['orchestration', 'worker-show', '--dispatch', dispatch, '--json', '--full'], { encoding: 'utf8' })).result || null;
  } catch { return null; }
}

const loadRounds = () => readJson(ROUNDS, emptyRounds());

// ---------------------------------------------------------------- verify
export function verifyManifest(manifestPath, rounds) {
  const p = [];
  let fatal = false; // a problem that leaves nothing to record against
  const m = readJson(manifestPath, null);
  if (!m) return { problems: ['manifest is missing or not JSON'], fatal: true };
  const mdir = dirname(resolve(manifestPath));
  const need = (bad, msg) => { if (bad) { p.push(msg); fatal = true; } };
  if (m.version !== 2) p.push('manifest.version must be 2 (round, kind, uiCheck, visual verdict)');
  need(!PR_RE.test(m.pr || ''), 'manifest.pr must be owner/repo#n');
  if (m.repo !== (m.pr || '').split('#')[0]) p.push('manifest.repo must match manifest.pr');
  need(!SHA_RE.test(m.head || ''), 'manifest.head must be a 40-char sha');
  need(!SHA_RE.test(m.base || ''), 'manifest.base must be a 40-char sha');
  need(!['approve', 'must-fix'].includes(m.verdict), 'manifest.verdict must be approve or must-fix');
  if (m.verdict === 'approve' && (m.mustFix || []).length) p.push('approve with Must-Fix items');
  if (m.verdict === 'must-fix' && !(m.mustFix || []).length) p.push('must-fix verdict lists no Must-Fix items');
  if (!Array.isArray(m.checks) || !m.checks.length) p.push('manifest.checks must list the checks the reviewer ran');
  const ids = new Set();
  for (const [i, x] of (m.mustFix || []).entries()) {
    if (!x.id || !/^[\w.-]+$/.test(x.id)) p.push(`mustFix[${i}].id missing (a short id such as MF1; a re-verify names it)`);
    else if (ids.has(x.id)) p.push(`mustFix id ${x.id} used twice`);
    ids.add(x.id);
    for (const k of ['where', 'what', 'seen']) if (!x[k]) p.push(`mustFix[${i}].${k} missing`);
  }
  for (const [i, x] of (m.shouldFix || []).entries()) {
    if (!PRIORITIES.includes(x.priority)) p.push(`shouldFix[${i}].priority must be one of ${PRIORITIES.join(', ')}`);
    if (!x.what) p.push(`shouldFix[${i}].what missing`);
  }
  if (fatal) return { problems: p, manifest: m, fatal };

  const rec = rounds.prs[m.pr];
  const round = findRound(rounds, m.pr, m.head);
  if (!rec || !round) p.push(`no reviewer was queued for ${m.pr} @ ${m.head}`);
  else {
    if (!['queued', 'launched'].includes(round.status)) p.push(`round ${round.n} for this head is already ${round.status}`);
    if (m.round !== round.n) p.push(`manifest.round is ${m.round}; the queued round is ${round.n}`);
    if (m.kind !== round.kind) p.push(`manifest.kind is ${m.kind}; the queued round is ${round.kind}`);
    if (round.kind === 'reverify') {
      const got = new Map((m.reverify || []).map((r) => [r.id, r]));
      for (const id of round.verifies) {
        const r = got.get(id);
        if (!r) p.push(`re-verify does not report Must-Fix ${id}`);
        else {
          if (!['fixed', 'not-fixed'].includes(r.result)) p.push(`re-verify ${id}: result must be fixed or not-fixed`);
          if (!r.seen) p.push(`re-verify ${id}: seen missing`);
          if (r.result === 'not-fixed' && !(m.mustFix || []).some((x) => x.id === id)) p.push(`re-verify ${id} is not-fixed but is not listed in mustFix`);
          if (r.result === 'not-fixed' && m.verdict === 'approve') p.push(`re-verify ${id} is not-fixed; cannot approve`);
        }
      }
    }
  }

  // Provenance: GitHub head/base, the round counter's reviewer record, Orca's launch record.
  const live = prLive(m.pr);
  if (!live) p.push(`could not read ${m.pr} from GitHub`);
  else {
    if (live.headRefOid !== m.head) p.push(`stale head: PR is at ${live.headRefOid}, manifest reviewed ${m.head}`);
    if (live.baseRefOid !== m.base) p.push(`stale base: PR base is ${live.baseRefOid}, manifest used ${m.base}`);
  }
  const rd = m.reviewer?.dispatch;
  if (round) {
    if (!rd || rd !== round.reviewerDispatch) p.push(`manifest reviewer ${rd} is not the queued reviewer ${round.reviewerDispatch}`);
    if (rd && rd === rec.implementor?.dispatch) p.push('reviewer is the implementor');
    if (rd && rec.rounds.some((r) => r !== round && r.reviewerDispatch === rd)) p.push(`reviewer ${rd} already reviewed an earlier round; every round gets a fresh reviewer`);
  }
  const show = rd ? workerShow(rd) : null;
  if (!show) p.push(`Orca has no worker record for reviewer ${rd}`);
  else {
    const eff = show.worker?.startOptions?.launch?.effective || {};
    const req = show.worker?.startOptions?.launch?.requested || {};
    const model = show.projection?.provider?.model || eff.model || req.model;
    if ((eff.agent || req.agent) !== REVIEWER_AGENT) p.push(`Orca says reviewer agent is ${eff.agent || req.agent}`);
    if (model !== REVIEWER_MODEL) p.push(`Orca says reviewer model is ${model}`);
    if ((eff.effort || req.effort) !== OPUS_EFFORT) p.push(`Orca says reviewer effort is ${eff.effort || req.effort}`);
    if (show.worker?.startOptions?.mode?.reason === 'reused_terminal') p.push('reviewer ran in a reused terminal');
    if (rec && show.worker?.worktreeId && rec.implementor?.worktreeId && show.worker.worktreeId === rec.implementor.worktreeId) p.push('reviewer shared the implementor worktree');
    if (!['succeeded', 'completed'].includes(show.projection?.outcome) && show.dispatch?.status !== 'completed') p.push('reviewer has not finished');
  }
  if (m.reviewer?.model && m.reviewer.model !== REVIEWER_MODEL) p.push('manifest.reviewer.model does not match');
  if (rd && show) {
    const other = (telemetry(rd).sessionModels || []).filter((x) => x !== REVIEWER_MODEL);
    if (other.length) p.push(`reviewer session answered with ${other.join(', ')}, not ${REVIEWER_MODEL}`);
  }

  // UI: the reviewer confirms the diff-derived classification; a UI review needs evidence and the visual verdict.
  const uc = uiCheckProblems(m, round ? round.ui : false);
  p.push(...uc.problems);
  const evidence = [];
  const take = (label, ent, wantSha) => {
    if (!ent?.path) { p.push(`${label}: path missing`); return; }
    const f = isAbsolute(ent.path) ? ent.path : join(mdir, ent.path);
    if (!existsSync(f)) { p.push(`${label}: file missing (${ent.path})`); return; }
    const h = sha256(f);
    if (h !== ent.sha256) { p.push(`${label}: sha256 mismatch`); return; }
    if (wantSha && ent.commit !== wantSha) p.push(`${label}: captured at ${ent.commit}, expected ${wantSha}`);
    evidence.push({ label, src: f, sha256: h, ext: extname(f) || '.bin' });
  };
  if (uc.ui && m.ui && typeof m.ui === 'object') {
    const ui = m.ui;
    const sc = ui.scenarios || [];
    if (!sc.length) p.push('ui: no scenarios');
    const sids = new Set();
    for (const s of sc) {
      if (!s.id || sids.has(s.id)) p.push(`ui: scenario id missing or duplicated (${s.id})`);
      sids.add(s.id);
      if (!s.name) p.push(`ui ${s.id}: scenario name missing`);
      if (!(s.viewport?.width > 0 && s.viewport?.height > 0)) p.push(`ui ${s.id}: viewport width/height missing`);
      take(`${s.id}.before`, s.before, m.base);
      take(`${s.id}.after`, s.after, m.head);
    }
    const g = ui.flowGraph;
    take('flow', g, m.head);
    for (const k of ['entry', 'states', 'exits']) if (!g || !(Array.isArray(g[k]) ? g[k].length : g[k])) p.push(`ui flow graph: ${k} missing`);
    if (!ui.golden || !['covered', 'added', 'missing', 'not-applicable'].includes(ui.golden.status)) p.push('ui: golden coverage status missing');
    if (ui.golden?.status === 'missing' && m.verdict === 'approve') p.push('ui: approve with golden coverage missing');
    p.push(...visualProblems(m));
    const at = ui.attestation;
    if (!at) p.push('ui: reviewer visual-inspection attestation missing');
    else {
      if (at.reviewerDispatch !== rd) p.push('ui attestation is not signed by the reviewer dispatch');
      const covered = new Set(at.inspected || []);
      for (const id of sids) if (!covered.has(id)) p.push(`ui attestation does not cover scenario ${id}`);
      if (!covered.has('flow')) p.push('ui attestation does not cover the flow graph');
    }
  }
  return { problems: p, manifest: m, evidence, round, rec, ui: uc.ui, manifestSha256: sha256(manifestPath), fatal };
}

// Should-Fix from every counted round of the PR plus this one, de-duplicated; listed on the artifact, filed after Merge.
function remainingShouldFix(rec, m) {
  const all = [...(rec.rounds || []).flatMap((r) => r.shouldFix || []), ...(m.shouldFix || [])];
  const seen = new Set();
  return all.filter((s) => { const k = `${s.where ?? ''}|${s.what}`; if (seen.has(k)) return false; seen.add(k); return true; })
    .map(({ where, what, priority }) => ({ where: where ?? null, what, priority }));
}

function findingsBrief(rec, round, m) {
  const tpl = readFileSync(join(HERE, '..', 'templates', 'findings-to-implementor.md'), 'utf8');
  const list = (m.mustFix || []).map((x, i) => `${i + 1}. \`${x.id}\` ${x.where}: ${x.what}\n   Seen: ${x.seen}${x.visual ? `\n   Visual: ${x.visual}` : ''}`).join('\n');
  const next = round.n >= FULL_ROUND_CAP
    ? `The ${FULL_ROUND_CAP} full review rounds are spent: the next reviewer only re-verifies these Must-Fix ids.`
    : `A new head gets review round ${round.n + 1} by a fresh reviewer. You will not see that reviewer's chat, and it will not see yours.`;
  const marker = `<!-- god-findings v1 pr=${m.pr} head=${m.head} implementor=${rec.implementor.dispatch} round=${round.n} -->`;
  return `${marker}\n${tpl.replaceAll('{{ROUND}}', String(round.n)).replaceAll('{{PR}}', m.pr).replaceAll('{{HEAD}}', m.head).replaceAll('{{MUST_FIX}}', list).replaceAll('{{NEXT}}', next)}`;
}

function cmdVerify(a) {
  if (!a.manifest) die('verify needs --manifest', 2);
  lock.acquire({ wait: true });
  const rounds = loadRounds();
  const r = verifyManifest(a.manifest, rounds);
  if (r.problems.length) warn(r.problems);
  if (r.fatal) die('CANNOT RECORD: the manifest has no valid verdict, pr, head and base to record against; nothing changed.');
  if (!r.round || !r.rec) die(`CANNOT RECORD: no round is queued for ${r.manifest.pr} @ ${r.manifest.head}; queue a reviewer with queue.mjs first. Nothing changed.`);
  const { manifest: m, evidence, round, rec, manifestSha256 } = r;
  const key = keyOf(m.pr, m.head);
  round.settledAt = new Date().toISOString();
  round.mustFix = (m.mustFix || []).map(({ id, where, what, seen, visual }) => ({ id, where, what, seen, ...(visual ? { visual } : {}) }));
  round.shouldFix = (m.shouldFix || []).map(({ where, what, priority }) => ({ where: where ?? null, what, priority }));
  round.ui = r.ui;
  if (m.verdict === 'must-fix') {
    const f = join(FINDINGS, `${key}.json`);
    const brief = join(FINDINGS, `${key}.md`);
    writeJson(f, { pr: m.pr, head: m.head, round: round.n, implementor: rec.implementor, reviewer: m.reviewer, mustFix: round.mustFix, manifestSha256 });
    mkdirSync(FINDINGS, { recursive: true });
    writeFileSync(brief, findingsBrief(rec, round, m));
    round.status = 'must-fix';
    round.findings = f;
    writeJson(ROUNDS, rounds);
    console.log(`MUST-FIX round ${round.n} recorded: ${f}\nSend it to the original implementor only:\n  queue.mjs resume --dispatch ${rec.implementor.dispatch} --item ${rec.item ?? '<n>'} --spec-file ${brief}`);
    process.exit(3);
  }
  const dir = join(APPROVALS, key);
  mkdirSync(dir, { recursive: true });
  const files = evidence.map((e) => {
    const dst = join(dir, `${e.sha256}${e.ext}`);
    copyFileSync(e.src, dst);
    return { label: e.label, path: dst, sha256: e.sha256 };
  });
  const out = join(APPROVALS, `${key}.json`);
  writeJson(out, {
    version: 2, pr: m.pr, repo: m.repo, base: m.base, head: m.head, verdict: 'approve', round: round.n, kind: round.kind,
    implementor: rec.implementor.dispatch,
    ...(r.problems.length ? { advisories: r.problems } : {}),
    reviewer: { dispatch: m.reviewer?.dispatch ?? null, agent: REVIEWER_AGENT, model: REVIEWER_MODEL, effort: OPUS_EFFORT },
    checks: m.checks, ui: r.ui, uiCheck: m.uiCheck, golden: r.ui ? m.ui?.golden ?? null : null, visual: r.ui ? m.ui?.visual ?? null : null,
    flow: r.ui && m.ui?.flowGraph ? { entry: m.ui.flowGraph.entry, states: m.ui.flowGraph.states, exits: m.ui.flowGraph.exits } : null,
    scenarios: r.ui ? (m.ui?.scenarios || []).map((s) => ({ id: s.id, name: s.name, viewport: s.viewport })) : [],
    shouldFix: remainingShouldFix(rec, m), evidence: files, manifestSha256, verifiedAt: new Date().toISOString(),
  });
  round.status = 'approve';
  round.approval = out;
  writeJson(ROUNDS, rounds);
  console.log(`APPROVED${r.problems.length ? ' (advisory: see the warnings above)' : ''} ${m.pr} @ ${m.head.slice(0, 8)} round ${round.n} (${round.kind}) by ${m.reviewer?.dispatch}\n${out}`);
}

function cmdBind(a) {
  lock.acquire({ wait: true });
  const rounds = loadRounds();
  const r = findRound(rounds, a.pr, a.head);
  if (!r) die(`No queued reviewer for ${a.pr} @ ${a.head}`);
  if (r.reviewerDispatch && r.reviewerDispatch !== a['reviewer-dispatch']) warn(`Already bound to ${r.reviewerDispatch}; rebinding to ${a['reviewer-dispatch']}`);
  if (a['reviewer-dispatch'] === rounds.prs[a.pr].implementor?.dispatch) warn('Reviewer dispatch equals implementor dispatch');
  r.reviewerDispatch = a['reviewer-dispatch'];
  if (r.status === 'queued') r.status = 'launched';
  writeJson(ROUNDS, rounds);
  console.log(`Bound ${a.pr} @ ${a.head.slice(0, 8)} round ${r.n} -> ${r.reviewerDispatch}`);
}

// A round that is still in flight because its reviewer died or its head moved. A reviewer that Orca says finished is
// not abandoned (review of #439, S9): verify its manifest. Only when that manifest is refused (or there is none) may the
// round be abandoned, with --manifest <the refused file> or --no-manifest.
function cmdAbandon(a) {
  if (!a.pr || !a.round || !a.reason || a.reason === true) die('abandon needs --pr --round --reason [--manifest <refused manifest> | --no-manifest]', 2);
  lock.acquire({ wait: true });
  const rounds = loadRounds();
  const r = (rounds.prs[a.pr]?.rounds || []).find((x) => x.n === Number(a.round) && ['queued', 'launched'].includes(x.status));
  if (!r) die(`No in-flight round ${a.round} for ${a.pr}`);
  const show = r.reviewerDispatch ? workerShow(r.reviewerDispatch) : null;
  const finished = !!show && (['succeeded', 'completed'].includes(show.projection?.outcome) || show.dispatch?.status === 'completed');
  if (r.reviewerDispatch && !show) warn(`could not read reviewer ${r.reviewerDispatch} from Orca; abandon only a reviewer Orca shows as failed, stopped or gone`);
  if (finished) {
    if (a.manifest && a.manifest !== true) {
      const v = verifyManifest(a.manifest, rounds);
      if (!v.problems.length) warn(`reviewer ${r.reviewerDispatch} finished with a manifest that verifies; review-gate.mjs verify --manifest ${a.manifest} would have counted it (a Must-Fix counts as a round)`);
      if (v.manifest?.reviewer?.dispatch && v.manifest.reviewer.dispatch !== r.reviewerDispatch) warn(`--manifest is not from reviewer ${r.reviewerDispatch}`);
      r.refusedManifest = { path: resolve(a.manifest), sha256: existsSync(a.manifest) ? sha256(a.manifest) : null, problems: v.problems };
    } else {
      if (a['no-manifest'] !== true) warn(`reviewer ${r.reviewerDispatch} finished; its manifest was not verified. Abandoning anyway (was: only with --manifest <a manifest verify refuses> or --no-manifest)`);
      r.noManifest = true;
    }
  }
  r.status = 'incomplete';
  r.reason = a.reason;
  r.settledAt = new Date().toISOString();
  writeJson(ROUNDS, rounds);
  console.log(`Round ${r.n} of ${a.pr} marked incomplete (not counted): ${a.reason}`);
}

function cmdImplementor(a) {
  if (!PR_RE.test(a.pr || '') || !CTX_RE.test(a.dispatch || '')) die('implementor needs --pr owner/repo#n --dispatch ctx_...', 2);
  lock.acquire({ wait: true });
  const rounds = loadRounds();
  const cur = rounds.prs[a.pr]?.implementor?.dispatch;
  if (cur && cur !== a.dispatch) warn(`${a.pr} already has implementor ${cur}; recording ${a.dispatch} instead (fixes stayed with ${cur} until now)`);
  const rec = ensurePr(rounds, a.pr, { item: a.item ?? null, implementorDispatch: a.dispatch, implementorTerminal: a.terminal ?? null });
  if (cur && cur !== a.dispatch) rec.implementor = { dispatch: a.dispatch, terminal: a.terminal ?? null };
  const show = workerShow(a.dispatch);
  if (show?.worker?.worktreeId) rec.implementor.worktreeId = show.worker.worktreeId;
  writeJson(ROUNDS, rounds);
  console.log(`${a.pr}: implementor ${a.dispatch}${rec.implementor.worktreeId ? ` (${rec.implementor.worktreeId})` : ''}`);
}

function cmdRounds(a) {
  const rounds = loadRounds();
  const recs = a.pr ? [rounds.prs[a.pr]].filter(Boolean) : Object.values(rounds.prs);
  for (const rec of recs) {
    const fly = inFlight(rec);
    console.log(`${rec.pr} item=${rec.item ?? '-'} implementor=${rec.implementor?.dispatch}${fly ? ` in-flight=round ${fly.n}` : ''}`);
    for (const r of rec.rounds) console.log(`  round ${r.n} ${r.kind} @${r.head.slice(0, 8)} ${r.status}${r.reviewerDispatch ? ` by ${r.reviewerDispatch}` : ''}${r.mustFix?.length ? ` must-fix ${r.mustFix.map((x) => x.id).join(',')}` : ''}`);
  }
  if (!recs.length) console.log('No review rounds recorded.');
}

// ---------------------------------------------------------------- telemetry (unchanged from item 34)
export function telemetry(dispatch) {
  /** @type {Record<string, any>} */
  const out = { dispatch, model: 'unavailable', turns: 'unavailable', peakContextTokens: 'unavailable', sources: [], notes: [] };
  const show = workerShow(dispatch);
  if (!show) { out.notes.push('orca worker-show failed'); return out; }
  const launch = show.worker?.startOptions?.launch || {};
  const agent = launch.effective?.agent || launch.requested?.agent;
  out.agent = agent || 'unavailable';
  out.effort = launch.effective?.effort || launch.requested?.effort || 'unavailable';
  const orcaModel = show.projection?.provider?.model || launch.effective?.model || launch.requested?.model;
  if (orcaModel) { out.model = orcaModel; out.sources.push('orca:worker-show'); }
  if (agent !== 'pi') { out.notes.push(`turns/context: no reliable source for agent ${agent}`); return out; }
  const wt = (show.worker?.worktreeId || '').split('::')[1];
  if (!wt) { out.notes.push('turns/context: Orca gave no worktree path'); return out; }
  const dir = join(PI_SESSIONS, `--${wt.replace(/^\//, '').replace(/\//g, '-')}--`);
  if (!existsSync(dir)) { out.notes.push(`turns/context: no Pi session dir ${dir}`); return out; }
  const needle = `--dispatch-id ${dispatch}`;
  const since = Date.parse(show.dispatch?.dispatchedAt?.replace(' ', 'T') + 'Z') || 0;
  const files = readdirSync(dir).filter((f) => f.endsWith('.jsonl')).map((f) => join(dir, f))
    .filter((f) => statSync(f).mtimeMs >= since - 60_000)
    .filter((f) => readFileSync(f, 'utf8').includes(needle));
  if (files.length !== 1) { out.notes.push(`turns/context: ${files.length} Pi session files name ${dispatch}; need exactly 1`); return out; }
  let inSlice = false; let turns = 0; let peak = 0; const models = new Set(); let usageMissing = 0;
  for (const line of readFileSync(files[0], 'utf8').split('\n')) {
    if (!line) continue;
    let o; try { o = JSON.parse(line); } catch { continue; }
    const msg = o.message || {};
    const text = JSON.stringify(msg.content ?? '');
    if (msg.role === 'user' && text.includes('--dispatch-id ctx_')) inSlice = text.includes(needle);
    if (!inSlice || o.type !== 'message' || msg.role !== 'assistant') continue;
    turns++;
    if (msg.provider && msg.model) models.add(`${msg.provider}/${msg.model}`);
    const u = msg.usage;
    if (!u) { usageMissing++; continue; }
    peak = Math.max(peak, (u.input || 0) + (u.cacheRead || 0) + (u.cacheWrite || 0));
  }
  out.sources.push(`pi-session:${files[0]}`);
  if (!turns) { out.notes.push('turns/context: dispatch slice has no assistant messages'); return out; }
  out.turns = turns;
  out.sessionModels = [...models];
  if (out.model === 'unavailable') {
    if (models.size === 1) out.model = [...models][0];
    else out.notes.push(`model: Orca has none and the session used ${models.size} models`);
  } else if (models.size && !(models.size === 1 && models.has(out.model))) {
    out.notes.push(`model: Orca launch says ${out.model}, Pi session says ${[...models].join(', ')}`);
    out.model = `conflict (orca: ${out.model}; session: ${[...models].join(', ')})`;
  }
  if (usageMissing) out.notes.push(`peak context: ${usageMissing} assistant messages had no usage`);
  else out.peakContextTokens = peak;
  return out;
}

function cmdTelemetry(a) {
  if (!a.dispatch) die('telemetry needs --dispatch', 2);
  const t = telemetry(a.dispatch);
  if (a.record) {
    mkdirSync(STATE, { recursive: true });
    appendFileSync(join(STATE, 'worker-telemetry.jsonl'), JSON.stringify({ ...t, recordedAt: new Date().toISOString() }) + '\n');
  }
  console.log(JSON.stringify(t, null, 2));
}

const [cmd, ...rest] = process.argv.slice(2);
const a = parseArgs(rest);
const cmds = { verify: cmdVerify, bind: cmdBind, abandon: cmdAbandon, implementor: cmdImplementor, rounds: cmdRounds, telemetry: cmdTelemetry };
if (!cmds[cmd]) die('Usage: review-gate.mjs verify|bind|abandon|implementor|rounds|telemetry ...', 2);
const bad = stateDirProblem(STATE);
if (bad) warn(bad);
const lock = makeLock(STATE, `review-gate ${cmd}`);
cmds[cmd](a);
