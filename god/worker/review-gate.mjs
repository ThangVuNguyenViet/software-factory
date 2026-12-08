#!/usr/bin/env node
// Independent-review gate for GOD (item 34). Fail-closed: every command exits non-zero on any doubt.
//
//   spec      --pr o/r#n --head <sha> --implementor-dispatch <ctx> --ticket <url> [--spec-ref <path|url>] [--ui] --out <file>
//             Writes the reviewer spec (diff/ticket/spec/PR link only) with the marker queue.mjs requires.
//   bind      --pr o/r#n --head <sha> --reviewer-dispatch <ctx>
//             Records the reviewer dispatch when queue.mjs could not parse it from worker-start output.
//   verify    --manifest <review-manifest.json>
//             Checks the reviewer's manifest against GitHub, Orca and state/reviews.json, hashes every evidence
//             file, copies it into state/approvals/<key>/ and writes state/approvals/<key>.json (the approval).
//             Must-Fix manifests are recorded as findings (exit 3) so they can go to the implementor.
//   assemble  --approval <approval.json> --draft <screens.draft.json|draft.md|draft.html> --out <screens.json|artifact>
//             Owner 2026-12-04 (item 207): the review page has two parts, Screens and System, built by software-factory
//             `bin/ship review-page review`; it carries no verdict. assemble only fills {{evidence:<id>.before|after}} (and
//             {{evidence-text:<id>}}) with the reviewer's verified evidence, mainly in a screens.json draft: each picture is
//             copied next to --out (shots/<sha256>.<ext>) and referenced by its relative path. No {{review:block}} is
//             needed or written (a leftover one is removed). Writes <out>.review.json with hashes.
//   check     --approval <approval.json> --artifact <page.html|artifact>
//             Used by item-needs-you.mjs before owner handoff, warnings only: approval still matches the live PR head and
//             base, evidence hashes still match, the page's <meta name="pr-head"> is the reviewed head, and the
//             screens.json beside it shows the reviewer's evidence. The verdict lives in the approval and on the card.
//   telemetry --dispatch <ctx> [--record]
//             Model / turns / peak context for a finished worker. Fields Orca and the Pi session log cannot
//             answer reliably are written as "unavailable" with the reason.
//
// Env (tests): ORCA_CLI_COMMAND, GOD_GH_COMMAND, GOD_STATE_DIR, GOD_PI_SESSIONS.

import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync, appendFileSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, dirname, extname, isAbsolute, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
const PR_RE = /^[\w.-]+\/[\w.-]+#\d+$/;
const SHA_RE = /^[0-9a-f]{40}$/;
// Owner 2026-12-03: the gate no longer checks the reviewer's model, effort, agent, worktree or independence. It records what ran
// (reviewer dispatch, and model/effort when known) and verifies the verdict and the evidence hashes.

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));
const STATE_DIR = process.env.GOD_STATE_DIR || join(ROOT, 'state');
const REVIEWS_FILE = join(STATE_DIR, 'reviews.json');
const APPROVALS = join(STATE_DIR, 'approvals');
const ORCA = process.env.ORCA_CLI_COMMAND || 'orca';
const GH = process.env.GOD_GH_COMMAND || 'gh';
const PI_SESSIONS = process.env.GOD_PI_SESSIONS || join(homedir(), '.pi', 'agent', 'sessions');

const readJson = (f, d) => { try { return JSON.parse(readFileSync(f, 'utf8')); } catch { return d; } };
const writeJson = (f, v) => { mkdirSync(dirname(f), { recursive: true }); writeFileSync(f, JSON.stringify(v, null, 2) + '\n'); };
const sha256 = (f) => createHash('sha256').update(readFileSync(f)).digest('hex');
const keyOf = (pr, head) => `${pr.replace(/[/#]/g, '_')}_${head}`;
// Owner 2026-12-03: the gate enforces nothing. Anything that used to refuse is printed as a WARNING and the command goes on (exit 0).
// The only non-zero exits left are a usage error (missing arguments) and 3 = the reviewer's verdict was Must-Fix (information for the flow).
const warn = (list) => { for (const w of [].concat(list)) console.error(`WARNING: ${w}`); };
const die = (msg, code = 1) => { console.error(Array.isArray(msg) ? `REFUSED:\n  - ${msg.join('\n  - ')}` : msg); process.exit(code); };

function parseArgs(argv) {
  const a = {};
  for (let i = 0; i < argv.length; i++) {
    if (!argv[i].startsWith('--')) continue;
    const k = argv[i].slice(2);
    a[k] = argv[i + 1] !== undefined && !argv[i + 1].startsWith('--') ? argv[++i] : true;
  }
  return a;
}

function prLive(pr) {
  const [repo, n] = pr.split('#');
  try {
    const out = execFileSync(GH, ['pr', 'view', n, '--repo', repo, '--json', 'headRefOid,baseRefOid,url'], { encoding: 'utf8' });
    return JSON.parse(out);
  } catch { return null; }
}

function workerShow(dispatch) {
  try {
    const out = execFileSync(ORCA, ['orchestration', 'worker-show', '--dispatch', dispatch, '--json', '--full'], { encoding: 'utf8' });
    return JSON.parse(out).result || null;
  } catch { return null; }
}

// ---------------------------------------------------------------- spec
function cmdSpec(a) {
  const p = [];
  if (!PR_RE.test(a.pr || '')) p.push('--pr owner/repo#n');
  if (!SHA_RE.test(a.head || '')) p.push('--head <40-char sha>');
  if (!/^ctx_/.test(a['implementor-dispatch'] || '')) p.push('--implementor-dispatch ctx_...');
  if (!a.ticket) p.push('--ticket <issue url>');
  if (!a.out) p.push('--out <file>');
  if (!a.out) die('spec needs --out <file>', 2);
  if (p.length) warn(p.filter((x) => !x.startsWith('--out')));
  const [repo, n] = a.pr.split('#');
  const ui = a.ui === true;
  const tpl = readFileSync(join(ROOT, 'templates', 'reviewer-spec.md'), 'utf8');
  const body = tpl
    .replaceAll('{{PR}}', a.pr).replaceAll('{{REPO}}', repo).replaceAll('{{N}}', n)
    .replaceAll('{{HEAD}}', a.head).replaceAll('{{IMPLEMENTOR}}', a['implementor-dispatch'])
    .replaceAll('{{TICKET}}', a.ticket).replaceAll('{{SPEC_REF}}', a['spec-ref'] || '(none: the ticket is the spec)')
    .replaceAll('{{UI}}', ui ? 'yes' : 'no')
    .replace(/<!-- ui:start -->([\s\S]*?)<!-- ui:end -->/g, ui ? '$1' : '');
  const marker = `<!-- god-review-spec v1 pr=${a.pr} head=${a.head} implementor=${a['implementor-dispatch']} -->`;
  mkdirSync(dirname(resolve(a.out)), { recursive: true });
  writeFileSync(a.out, `${marker}\n${body}`);
  console.log(`Wrote reviewer spec ${resolve(a.out)}`);
}

// What the artifact says about the reviewer: only what was recorded. Nothing here is checked.
function reviewerRecord(m) {
  const rec = [...readJson(REVIEWS_FILE, [])].reverse().find((x) => x.pr === m.pr && x.head === m.head) || {};
  return { dispatch: m.reviewer.dispatch, agent: rec.agent || null, model: m.reviewer.model || rec.model || null, effort: rec.effort || null };
}

// ---------------------------------------------------------------- bind
function cmdBind(a) {
  const reviews = readJson(REVIEWS_FILE, []);
  let r = [...reviews].reverse().find((x) => x.pr === a.pr && x.head === a.head);
  if (!r) { warn(`no reviewer was queued by GOD for ${a.pr} @ ${a.head}; recording this one`); r = { pr: a.pr, head: a.head, verdict: null }; reviews.push(r); }
  else if (r.reviewerDispatch && r.reviewerDispatch !== a['reviewer-dispatch']) warn(`was bound to ${r.reviewerDispatch}; now ${a['reviewer-dispatch']}`);
  r.reviewerDispatch = a['reviewer-dispatch'];
  writeJson(REVIEWS_FILE, reviews);
  console.log(`Bound ${a.pr} @ ${a.head.slice(0, 8)} -> ${r.reviewerDispatch}`);
}

// ---------------------------------------------------------------- verify
export function verifyManifest(manifestPath) {
  const p = [];
  const m = readJson(manifestPath, null);
  if (!m) return { problems: ['manifest is missing or not JSON'] };
  const mdir = dirname(resolve(manifestPath));
  if (m.version !== 1) p.push('manifest.version must be 1');
  if (!PR_RE.test(m.pr || '')) p.push('manifest.pr must be owner/repo#n');
  if (m.repo !== (m.pr || '').split('#')[0]) p.push('manifest.repo must match manifest.pr');
  if (!SHA_RE.test(m.head || '')) p.push('manifest.head must be a 40-char sha');
  if (!SHA_RE.test(m.base || '')) p.push('manifest.base must be a 40-char sha');
  if (!['approve', 'must-fix'].includes(m.verdict)) p.push('manifest.verdict must be approve or must-fix');
  if (m.verdict === 'approve' && (m.mustFix || []).length) p.push('approve with Must-Fix items');
  if (m.verdict === 'must-fix' && !(m.mustFix || []).length) p.push('must-fix verdict lists no Must-Fix items');
  if (!Array.isArray(m.checks) || !m.checks.length) p.push('manifest.checks must list the checks the reviewer ran');
  if (p.length) return { problems: p, manifest: m };

  // Provenance: GitHub head/base, GOD's own reviewer record, Orca's launch record.
  const live = prLive(m.pr);
  if (!live) p.push(`could not read ${m.pr} from GitHub`);
  else {
    if (live.headRefOid !== m.head) p.push(`stale head: PR is at ${live.headRefOid}, manifest reviewed ${m.head}`);
    if (live.baseRefOid !== m.base) p.push(`stale base: PR base is ${live.baseRefOid}, manifest used ${m.base}`);
  }
  const rec = [...readJson(REVIEWS_FILE, [])].reverse().find((x) => x.pr === m.pr && x.head === m.head);
  const rd = m.reviewer?.dispatch;
  if (!rec) p.push(`no reviewer was queued by GOD for ${m.pr} @ ${m.head}`);
  else {
    if (!rd || rd !== rec.reviewerDispatch) p.push(`manifest reviewer ${rd} is not the queued reviewer ${rec.reviewerDispatch}`);
  }
  const show = rd ? workerShow(rd) : null;
  if (!show) p.push(`Orca has no worker record for reviewer ${rd}`);
  else {
    if (!['succeeded', 'completed'].includes(show.projection?.outcome) && show.dispatch?.status !== 'completed') p.push('reviewer has not finished');
  }

  // UI evidence: every scenario, viewport, screenshot, flow graph and attestation, bound by hash.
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
  if (m.ui === true || (m.ui && typeof m.ui === 'object')) {
    const ui = typeof m.ui === 'object' ? m.ui : {};
    const sc = ui.scenarios || [];
    if (!sc.length) p.push('ui: no scenarios');
    const ids = new Set();
    for (const s of sc) {
      if (!s.id || ids.has(s.id)) p.push(`ui: scenario id missing or duplicated (${s.id})`);
      ids.add(s.id);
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
    const at = ui.attestation;
    if (!at) p.push('ui: reviewer visual-inspection attestation missing');
    else {
      if (at.reviewerDispatch !== rd) p.push('ui attestation is not signed by the reviewer dispatch');
      const covered = new Set(at.inspected || []);
      for (const id of ids) if (!covered.has(id)) p.push(`ui attestation does not cover scenario ${id}`);
      if (!covered.has('flow')) p.push('ui attestation does not cover the flow graph');
    }
  }
  return { problems: p, manifest: m, evidence, manifestSha256: sha256(manifestPath) };
}

function cmdVerify(a) {
  if (!a.manifest) die('verify needs --manifest');
  const res = verifyManifest(a.manifest);
  const { problems, manifest: m, manifestSha256 } = res;
  const evidence = res.evidence || [];
  if (problems.length) warn(problems);
  if (!m || !m.pr || !m.head) { console.log('Nothing recorded: the manifest has no usable pr and head.'); return; }
  m.reviewer = m.reviewer || { dispatch: null };
  const key = keyOf(m.pr, m.head);
  if (m.verdict === 'must-fix') {
    const f = join(STATE_DIR, 'findings', `${key}.json`);
    writeJson(f, { pr: m.pr, head: m.head, reviewer: m.reviewer, mustFix: m.mustFix, shouldFix: m.shouldFix || [], manifestSha256 });
    console.log(`MUST-FIX recorded: ${f}`);
    sendFindings(m, f);
    process.exit(3);
  }
  const dir = join(APPROVALS, key);
  mkdirSync(dir, { recursive: true });
  const files = evidence.map((e) => {
    const dst = join(dir, `${e.sha256}${e.ext}`);
    try { copyFileSync(e.src, dst); } catch (err) { warn(`could not copy evidence ${e.label}: ${err.message}`); }
    return { label: e.label, path: dst, sha256: e.sha256 };
  });
  const approval = {
    version: 1, pr: m.pr, repo: m.repo, base: m.base, head: m.head, verdict: m.verdict === 'approve' ? 'approve' : (m.verdict || 'unknown'), warnings: problems,
    reviewer: reviewerRecord(m),
    checks: m.checks, shouldFix: m.shouldFix || [], ui: !!m.ui, golden: m.ui?.golden || null,
    flow: m.ui?.flowGraph ? { entry: m.ui.flowGraph.entry, states: m.ui.flowGraph.states, exits: m.ui.flowGraph.exits } : null,
    scenarios: (m.ui?.scenarios || []).map((s) => ({ id: s.id, name: s.name, viewport: s.viewport })),
    evidence: files, manifestSha256, verifiedAt: new Date().toISOString(),
  };
  const out = join(APPROVALS, `${key}.json`);
  writeJson(out, approval);
  const reviews = readJson(REVIEWS_FILE, []);
  const rec = [...reviews].reverse().find((x) => x.pr === m.pr && x.head === m.head);
  if (rec) { rec.verdict = 'approve'; rec.approval = out; writeJson(REVIEWS_FILE, reviews); }
  console.log(`APPROVED ${m.pr} @ ${m.head.slice(0, 8)} by ${m.reviewer.dispatch}\n${out}`);
  if (approval.shouldFix.length) console.log(`Should-Fix: ${approval.shouldFix.length}; record them with bin/dispatch should-fix <task> --manifest <this manifest> and the dispatcher files each as an issue with its priority when the PR merges`);
}

// Owner 2026-12-03 (item 176): one review round. Must-Fix goes straight to the implementor's own session (warm, or a
// finished one resumed by `orca orchestration send --to dispatch:`), never to a new implementor and never through an owner gate.
function sendFindings(m, findingsFile) {
  const rec = [...readJson(REVIEWS_FILE, [])].reverse().find((x) => x.pr === m.pr && x.head === m.head) || {};
  const impl = m.implementorDispatch || rec.implementorDispatch;
  if (!impl) { warn('no implementor dispatch in the manifest or state/reviews.json; send the findings with queue.mjs resume yourself'); return; }
  const list = (m.mustFix || []).map((x, i) => `${i + 1}. \`${x.where || '?'}\`: ${x.what || ''}${x.seen ? ` (seen: ${x.seen})` : ''}`).join('\n');
  const body = readFileSync(join(ROOT, 'templates', 'findings-to-implementor.md'), 'utf8')
    .replaceAll('{{PR}}', m.pr).replaceAll('{{HEAD}}', m.head).replaceAll('{{MUST_FIX}}', list);
  const md = findingsFile.replace(/\.json$/, '.md');
  writeFileSync(md, body);
  const args = [join(ROOT, 'bin', 'queue.mjs'), 'resume', '--dispatch', impl, '--spec-file', md, '--subject', `Must-Fix from review of ${m.pr}`];
  if (rec.item) args.push('--item', String(rec.item));
  try {
    const out = execFileSync(process.execPath, args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
    console.log(`Sent to implementor ${impl}:\n${out.trim()}`);
  } catch (e) {
    warn(`could not send the findings to ${impl}: ${`${e.stdout || ''}${e.stderr || e.message || ''}`.trim().slice(0, 300)}; retry with queue.mjs resume --dispatch ${impl} --spec-file ${md} (never a new implementor)`);
  }
}

// ---------------------------------------------------------------- approval re-check (assemble + check)
function approvalProblems(approvalPath) {
  const p = [];
  const ap = readJson(approvalPath, null);
  if (!ap) return { problems: ['approval file missing or not JSON'] };
  if (resolve(dirname(approvalPath)) !== resolve(APPROVALS)) p.push('approval is not in GOD state/approvals');
  if (ap.verdict !== 'approve') p.push('approval verdict is not approve');
  const live = prLive(ap.pr || '');
  if (!live) p.push(`could not read ${ap.pr} from GitHub`);
  else {
    if (live.headRefOid !== ap.head) p.push(`PR head is now ${live.headRefOid}, not the reviewed head (no second review: the card shows both heads)`);
    if (live.baseRefOid !== ap.base) p.push(`stale approval: PR base is now ${live.baseRefOid}`);
  }
  for (const e of ap.evidence || []) {
    if (!existsSync(e.path) || sha256(e.path) !== e.sha256) p.push(`evidence ${e.label} changed or missing`);
  }
  if (ap.ui) {
    for (const s of ap.scenarios || []) for (const side of ['before', 'after']) {
      if (!(ap.evidence || []).some((e) => e.label === `${s.id}.${side}`)) p.push(`evidence ${s.id}.${side} missing from approval`);
    }
    if (!(ap.evidence || []).some((e) => e.label === 'flow')) p.push('flow graph missing from approval');
  }
  return { problems: p, approval: ap };
}

// ---------------------------------------------------------------- embedding (HTML artifacts)
// Orca's attachment preview serves HTML with CSP `img-src 'self' data:`, so a local path in <img src> renders blank.
// HTML artifacts therefore carry each verified evidence image as a data: URI. Markdown keeps paths.
const MAX_ARTIFACT_BYTES = Number(process.env.GOD_ARTIFACT_MAX_BYTES) || 50 * 1024 * 1024; // `orca bot item comment --file`: 50 MB each
const SIPS = process.env.GOD_SIPS || '/usr/bin/sips';
const MIME = { '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp', '.svg': 'image/svg+xml' };
const RASTER = new Set(['.png', '.jpg', '.jpeg', '.webp']);
const isHtml = (f) => /\.html?$/i.test(f);
const isJson = (f) => /\.json$/i.test(f);
// The head a software-factory review page (bin/ship review-page review) was built for: its invisible <meta name="pr-head">.
export const pageHead = (text) => /<meta\s+name=["']pr-head["']\s+content=["']([0-9a-f]{7,40})["']/i.exec(text)?.[1] || null;
// A data: URI needs a mime type (`data:image/png;base64,...`); minified JS such as `{data:null}` is not one.
const DATA_URI_RE = /data:[a-z]+\/[\w.+-]+(;[\w=.+-]+)*,[^"'\s)<>`]*/gi;
// CSS lives in <style> blocks and style="" attributes; url( inside <script> is JS, not an image load.
const cssOf = (text) => [
  ...[...text.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)].map((m) => m[1]),
  ...[...text.matchAll(/\sstyle\s*=\s*"([^"]*)"/gi)].map((m) => m[1]),
  ...[...text.matchAll(/\sstyle\s*=\s*'([^']*)'/gi)].map((m) => m[1]),
].join('\n');
const withoutScripts = (text) => text.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '');
const escHtml = (t) => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const unescHtml = (t) => t.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&amp;/g, '&');
const shaBuf = (b) => createHash('sha256').update(b).digest('hex');

// Reads stored evidence and re-hashes the exact bytes that will be embedded.
function evidenceBytes(e) {
  if (!existsSync(e.path)) return { error: `evidence ${e.label} missing at ${e.path}` };
  const bytes = readFileSync(e.path);
  if (shaBuf(bytes) !== e.sha256) return { error: `evidence ${e.label} bytes do not match the approval sha256` };
  return { bytes };
}

// Hash-linked downscale: `sips -Z <px>` of the approved bytes. sips output is deterministic, so `check` can redo it.
function derive(e, bytes, px, dir) {
  const ext = extname(e.path).toLowerCase();
  if (!RASTER.has(ext)) return { bytes, derivation: null };
  mkdirSync(join(dir, 'derived'), { recursive: true });
  const out = join(dir, 'derived', `${e.sha256}-sipsZ${px}.png`);
  try {
    execFileSync(SIPS, ['-Z', String(px), '-s', 'format', 'png', e.path, '--out', out], { stdio: 'pipe' });
  } catch (err) { return { error: `could not downscale ${e.label} with ${SIPS}: ${(err.stderr || err.message).toString().trim()}` }; }
  const d = readFileSync(out);
  return { bytes: d, mime: 'image/png', derivation: { method: 'sips -Z', maxPixels: px, tool: SIPS, sourceSha256: e.sha256, sha256: shaBuf(d), path: out } };
}

function redoDerivation(e, deriv) {
  const tmp = join(STATE_DIR, 'approvals', '.check-tmp');
  mkdirSync(tmp, { recursive: true });
  const out = join(tmp, `${process.pid}-${e.sha256}.png`);
  try {
    execFileSync(SIPS, ['-Z', String(deriv.maxPixels), '-s', 'format', 'png', e.path, '--out', out], { stdio: 'pipe' });
    return shaBuf(readFileSync(out));
  } catch { return null; }
}

function cmdAssemble(a) {
  if (!a.approval || !a.draft || !a.out) die('assemble needs --approval --draft --out [--downscale <max px>]');
  const { problems: apProblems, approval: ap } = approvalProblems(a.approval);
  if (apProblems.length) warn(apProblems);
  if (!ap) { console.log('Nothing assembled: the approval file could not be read.'); return; }
  const html = isHtml(a.out);
  const json = isJson(a.out);
  if (isHtml(a.draft) !== html || isJson(a.draft) !== json) die('draft and --out must be the same kind: both .json (screens.json), both .html or both .md');
  const px = a.downscale === undefined ? null : Number(a.downscale);
  if (px !== null && !(Number.isInteger(px) && px >= 64)) die('--downscale needs an integer of at least 64 (max pixels on the long side)');
  if (px !== null && !html) die('--downscale applies to HTML artifacts only');
  let text = readFileSync(a.draft, 'utf8');
  const p = [];
  if (html && new RegExp(DATA_URI_RE.source, 'i').test(text)) p.push('draft contains a data: URI; only reviewer evidence may be embedded, and assemble embeds it');
  const byLabel = Object.fromEntries((ap.evidence || []).map((e) => [e.label, e]));
  const dir = join(APPROVALS, keyOf(ap.pr, ap.head));
  const used = [];
  const images = []; // HTML only: one entry per embedded data URI, in document order
  const texts = [];  // HTML only: inlined non-image evidence
  text = text.replace(/\{\{evidence(-text)?:([\w.-]+)\}\}/g, (whole, asText, label) => {
    const e = byLabel[label];
    if (!e) { p.push(`draft asks for evidence ${label}, which the approval does not have`); return whole; }
    used.push(e);
    if (json) {
      // screens.json: the builder embeds pictures given relative to the page folder, so the verified copy sits beside --out.
      const r = evidenceBytes(e);
      if (r.error) { p.push(r.error); return whole; }
      if (asText) { texts.push({ label, sha256: e.sha256 }); return JSON.stringify(r.bytes.toString('utf8')).slice(1, -1); }
      const ext = extname(e.path).toLowerCase();
      if (!MIME[ext]) { p.push(`${label} (${ext || 'no extension'}) is not a picture; use {{evidence-text:${label}}}`); return whole; }
      const rel = `shots/${e.sha256}${ext}`;
      mkdirSync(join(dirname(resolve(a.out)), 'shots'), { recursive: true });
      copyFileSync(e.path, join(dirname(resolve(a.out)), rel));
      images.push({ label, sha256: e.sha256, path: rel });
      return rel;
    }
    if (!html) {
      if (asText) p.push(`{{evidence-text:${label}}} is for HTML drafts`);
      return e.path;
    }
    const r = evidenceBytes(e);
    if (r.error) { p.push(r.error); return whole; }
    const ext = extname(e.path).toLowerCase();
    if (asText) {
      if (MIME[ext] && ext !== '.svg') { p.push(`${label} is an image; use {{evidence:${label}}}`); return whole; }
      texts.push({ label, sha256: e.sha256 });
      return `<pre data-god-evidence="${escHtml(label)}">${escHtml(r.bytes.toString('utf8'))}</pre>`;
    }
    if (!MIME[ext]) { p.push(`${label} (${ext || 'no extension'}) is not an image; use {{evidence-text:${label}}} in HTML`); return whole; }
    let bytes = r.bytes; let mime = MIME[ext]; let derivation = null;
    if (px !== null) {
      const d = derive(e, bytes, px, dir);
      if (d.error) { p.push(d.error); return whole; }
      bytes = d.bytes; mime = d.mime || mime; derivation = d.derivation;
    }
    const uri = `data:${mime};base64,${bytes.toString('base64')}`;
    images.push({ label, sha256: e.sha256, embeddedSha256: shaBuf(bytes), bytes: bytes.length, mime, ...(derivation ? { derivation } : {}) });
    return uri;
  });
  // Owner 2026-12-04 (item 207): the page carries no verdict block; a leftover placeholder from an old draft is removed.
  text = text.replaceAll('{{review:block}}', '');
  if (html) p.push(...htmlImageProblems(text, images));
  else if (json) {
    try { JSON.parse(text); } catch (err) { p.push(`assembled screens.json is not JSON: ${err.message}`); }
  } else {
    const allowed = new Set((ap.evidence || []).map((e) => e.path));
    const refs = [...text.matchAll(/!\[[^\]]*\]\(([^)\s]+)[^)]*\)|<img[^>]*\ssrc=["']([^"']+)["']/g)].map((x) => x[1] || x[2]);
    for (const r of refs) if (!allowed.has(r)) p.push(`image ${r} is not reviewer evidence from the approval`);
  }
  // A screens.json carries the screen flow as Mermaid source, not the reviewer's flow picture, so only the pairs are counted there.
  p.push(...coverageProblems(ap, used.map((e) => e.label), { flow: !json }));
  if (p.length) warn(p);
  const size = Buffer.byteLength(text);
  if (size > MAX_ARTIFACT_BYTES) {
    const big = [...images].sort((x, y) => y.bytes - x.bytes).slice(0, 5).map((i) => `${i.label} ${i.bytes} B`).join(', ');
    warn([`artifact is ${size} B, over the ${MAX_ARTIFACT_BYTES} B attachment limit`, px === null ? 'rerun with --downscale <max px> for a recorded, hash-linked sips derivation' : `still over the limit at --downscale ${px}`, `largest images: ${big}`]);
  }
  writeFileSync(a.out, text);
  writeJson(`${a.out}.review.json`, {
    approval: resolve(a.approval), approvalSha256: sha256(a.approval), pr: ap.pr, head: ap.head, base: ap.base,
    reviewer: ap.reviewer, format: html ? 'html-embedded' : json ? 'screens-json' : 'markdown-paths',
    evidence: used.map(({ label, path, sha256: h }) => ({ label, path, sha256: h })),
    ...(html ? { images: images.map(({ bytes, ...i }) => ({ ...i, bytes })), texts, maxBytes: MAX_ARTIFACT_BYTES, bytes: size } : {}),
    ...(json ? { images, texts } : {}),
    artifactSha256: sha256(a.out),
  });
  console.log(`Assembled ${resolve(a.out)} (${size} B${html ? `, ${images.length} embedded images` : json ? `, ${images.length} pictures copied to shots/` : ''})`);
}

function coverageProblems(ap, labels, { flow = true } = {}) {
  const p = [];
  if (ap.ui) for (const s of ap.scenarios) for (const side of ['before', 'after']) {
    if (!labels.includes(`${s.id}.${side}`)) p.push(`artifact does not show ${s.id}.${side}`);
  }
  if (flow && ap.ui && !labels.includes('flow')) p.push('artifact does not show the reviewed flow graph');
  return p;
}

// Every image source in an HTML artifact must be one of the data URIs assemble embedded, in order.
function htmlImageProblems(text, images) {
  const p = [];
  if (/\ssrcset\s*=|<source[\s>]|<object[\s>]|<embed[\s>]|<iframe[\s>]/i.test(withoutScripts(text))) p.push('srcset, <source>, <object>, <embed> and <iframe> are not allowed in review artifacts');
  const refs = [
    ...[...withoutScripts(text).matchAll(/<img\b[^>]*?\ssrc\s*=\s*["']([^"']*)["']/gi)].map((m) => m[1]),
    ...[...withoutScripts(text).matchAll(/<image\b[^>]*?\s(?:xlink:)?href\s*=\s*["']([^"']*)["']/gi)].map((m) => m[1]),
    ...[...cssOf(text).matchAll(/url\(\s*["']?([^"')]+)["']?\s*\)/gi)].map((m) => m[1]),
  ];
  for (const r of refs) if (!/^data:/i.test(r)) p.push(`image ${r.slice(0, 80)} is not embedded reviewer evidence`);
  const uris = [...text.matchAll(DATA_URI_RE)].map((m) => m[0]);
  if (uris.length !== images.length) p.push(`artifact has ${uris.length} data: URIs, expected ${images.length} embedded evidence images`);
  return p;
}

// Re-derives every embedded image from the artifact bytes and checks it against the approval, not the sidecar alone.
function embeddedProblems(ap, side, text) {
  const p = [];
  const byLabel = Object.fromEntries((ap.evidence || []).map((e) => [e.label, e]));
  const listed = side.images || [];
  p.push(...htmlImageProblems(text, listed));
  const uris = [...text.matchAll(DATA_URI_RE)].map((m) => m[0]);
  uris.forEach((uri, i) => {
    const want = listed[i];
    const m = /^data:([\w.+-]+\/[\w.+-]+);base64,([A-Za-z0-9+/=]*)$/i.exec(uri);
    if (!want) { p.push(`data: URI #${i + 1} is not listed by assemble`); return; }
    if (!m) { p.push(`${want.label}: embedded image is not base64`); return; }
    const got = shaBuf(Buffer.from(m[2], 'base64'));
    const e = byLabel[want.label];
    if (!e) { p.push(`${want.label}: not evidence in this approval`); return; }
    if (want.sha256 !== e.sha256) { p.push(`${want.label}: sidecar sha256 differs from the approval`); return; }
    const src = evidenceBytes(e);
    if (src.error) { p.push(src.error); return; }
    if (!want.derivation) {
      if (got !== e.sha256) p.push(`${want.label}: embedded bytes do not match the approved evidence`);
      return;
    }
    const d = want.derivation;
    if (d.sourceSha256 !== e.sha256) { p.push(`${want.label}: derivation is not from the approved evidence`); return; }
    if (got !== d.sha256) { p.push(`${want.label}: embedded bytes do not match the recorded derivation`); return; }
    const redo = redoDerivation(e, d);
    if (redo === null) p.push(`${want.label}: could not redo the downscale to verify it`);
    else if (redo !== got) p.push(`${want.label}: embedded bytes are not the downscale of the approved evidence`);
  });
  for (const t of side.texts || []) {
    const e = byLabel[t.label];
    const re = new RegExp(`<pre data-god-evidence="${t.label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}">([\\s\\S]*?)</pre>`);
    const m = re.exec(text);
    if (!e || !m || shaBuf(Buffer.from(unescHtml(m[1]), 'utf8')) !== e.sha256) p.push(`${t.label}: inlined text does not match the approved evidence`);
  }
  const labels = [...listed.map((i) => i.label), ...(side.texts || []).map((t) => t.label)];
  p.push(...coverageProblems(ap, labels));
  if (Buffer.byteLength(text) > MAX_ARTIFACT_BYTES) p.push(`artifact is over the ${MAX_ARTIFACT_BYTES} B attachment limit`);
  return p;
}

export function checkArtifact(approvalPath, artifactPath) {
  // Owner 2026-12-04 (item 207): a stale head or base no longer stops the page checks; every problem is listed.
  const { problems, approval: ap } = approvalProblems(approvalPath);
  if (!ap) return problems;
  if (!existsSync(artifactPath)) return [...problems, 'artifact missing'];
  const p = [...problems];
  const text = readFileSync(artifactPath, 'utf8');
  const built = isHtml(artifactPath) ? pageHead(text) : null;
  if (built) {
    // A page built by software-factory `bin/ship review-page review`: two parts, Screens and System, and no verdict block.
    // The builder and Archify embed their own pictures, so only the head and the Screens pictures are checked here.
    if (built !== ap.head) p.push(`the page was built for head ${built.slice(0, 8)}, the review was at ${ap.head.slice(0, 8)} (show both on the card)`);
    p.push(...screensProblems(ap, dirname(resolve(artifactPath))));
    return p;
  }
  const side = readJson(`${artifactPath}.review.json`, null);
  if (!side) p.push('artifact is neither a bin/ship review page (no pr-head meta) nor built by review-gate.mjs assemble (no .review.json)');
  else {
    if (side.artifactSha256 !== sha256(artifactPath)) p.push('artifact changed after assembly');
    if (side.approvalSha256 !== sha256(approvalPath)) p.push('artifact was assembled from a different approval');
    if (isHtml(artifactPath)) {
      if (side.format !== 'html-embedded') p.push('HTML artifact was not assembled with embedded evidence');
      p.push(...embeddedProblems(ap, side, text));
    } else if (/data:image\//i.test(text)) p.push('markdown artifact contains a data: image');
  }
  return p;
}

// The Screens part's pictures (screens.json beside the page) against the reviewer's evidence, by hash. No screens.json means the
// PR changes no UI, which is only a problem when the review was a UI review.
function screensProblems(ap, dir) {
  const p = [];
  const file = join(dir, 'screens.json');
  const pictures = (ap.evidence || []).filter((e) => MIME[extname(e.path).toLowerCase()]);
  if (!existsSync(file)) {
    if (ap.ui) p.push('the review was a UI review but the page has no screens.json, so no Screens part');
    return p;
  }
  const screens = readJson(file, null);
  if (!screens) return ['screens.json beside the page is not JSON'];
  if (!pictures.length) return p; // no reviewer captures: the implementor's own captures are the evidence
  const known = new Map(pictures.map((e) => [e.sha256, e.label]));
  const shown = new Set();
  for (const pair of screens.pairs || []) for (const side of ['before', 'after']) {
    if (!pair[side]) continue;
    const f = isAbsolute(pair[side]) ? pair[side] : join(dir, pair[side]);
    if (!existsSync(f)) { p.push(`screens.json ${pair.scenario || '?'} ${side}: ${pair[side]} is missing`); continue; }
    const h = sha256(f);
    if (!known.has(h)) p.push(`screens.json ${pair.scenario || '?'} ${side}: ${pair[side]} is not the reviewer's evidence`);
    else shown.add(known.get(h));
  }
  if (ap.ui) for (const s of ap.scenarios || []) for (const side of ['before', 'after']) {
    if (!shown.has(`${s.id}.${side}`)) p.push(`the Screens part does not show the reviewer's ${s.id}.${side}`);
  }
  return p;
}

function cmdCheck(a) {
  if (!a.approval || !a.artifact) die('check needs --approval --artifact');
  const p = checkArtifact(a.approval, a.artifact);
  if (p.length) { warn(p); console.log('Checked with warnings (see above).'); }
  else console.log('OK: approval matches the live PR and the artifact.');
}

// ---------------------------------------------------------------- telemetry
// Orca: worker-show gives agent/model/effort (launch.requested/effective, projection.provider.model) and the
// worktree; it exposes no turn count or token usage. Pi writes per-message usage to its session JSONL, which
// is keyed by cwd, so the dispatch's own preamble (`--dispatch-id <ctx>`) finds the session file and the slice.
export function telemetry(dispatch) {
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
    const m = o.message || {};
    const text = JSON.stringify(m.content ?? '');
    if (m.role === 'user' && text.includes('--dispatch-id ctx_')) inSlice = text.includes(needle);
    if (!inSlice || o.type !== 'message' || m.role !== 'assistant') continue;
    turns++;
    if (m.provider && m.model) models.add(`${m.provider}/${m.model}`);
    const u = m.usage;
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
    // Orca records the launch request; Pi records what answered. Report both and do not pick one.
    out.notes.push(`model: Orca launch says ${out.model}, Pi session says ${[...models].join(', ')}`);
    out.model = `conflict (orca: ${out.model}; session: ${[...models].join(', ')})`;
  }
  if (usageMissing) out.notes.push(`peak context: ${usageMissing} assistant messages had no usage`);
  else out.peakContextTokens = peak;
  return out;
}

async function cmdTelemetry(a) {
  if (!a.dispatch) die('telemetry needs --dispatch');
  const t = telemetry(a.dispatch);
  if (a.record) {
    mkdirSync(STATE_DIR, { recursive: true });
    appendFileSync(join(STATE_DIR, 'worker-telemetry.jsonl'), JSON.stringify({ ...t, recordedAt: new Date().toISOString() }) + '\n');    // Owner 3 Dec: one line per step in state/step-tokens.jsonl (tokens per step plus the router's own). Never fails the record.
    try {
      const { record } = await import('./ops/step-tokens.mjs');
      record({ dispatch: a.dispatch, item: a.item, role: a.role, step: a.step, telemetry: t });
    } catch (e) { warn(`step-tokens: ${e.message}`); }
  }
  console.log(JSON.stringify(t, null, 2));
}

const [cmd, ...rest] = process.argv.slice(2);
const a = parseArgs(rest);
const cmds = { spec: cmdSpec, bind: cmdBind, verify: cmdVerify, assemble: cmdAssemble, check: cmdCheck, telemetry: cmdTelemetry };
if (import.meta.url === `file://${process.argv[1]}` || basename(process.argv[1] || '') === 'review-gate.mjs') {
  if (!cmds[cmd]) die('Usage: review-gate.mjs spec|bind|verify|assemble|check|telemetry ...', 2);
  cmds[cmd](a);
}
