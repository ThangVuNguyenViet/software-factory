// Re-checks an approval written by the privileged review gate, and builds or checks a review artifact from it.
// Read-only towards the gate state: approvals, evidence and rounds are only read here.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, extname, join, resolve } from 'node:path';
import { keyOf, readJson, sha256, shaBuf } from './io.mjs';
import { OPUS_EFFORT, REVIEWER_MODEL } from './policy.mjs';
import { emptyRounds, mergeReadyProblems } from './rounds.mjs';
import { VISUAL_CRITERIA, visualSummary } from './ui.mjs';

const GH = () => process.env.GOD_GH_COMMAND || 'gh';

export function prLive(pr) {
  const [repo, n] = (pr || '').split('#');
  try {
    return JSON.parse(execFileSync(GH(), ['pr', 'view', n, '--repo', repo, '--json', 'headRefOid,baseRefOid,url'], { encoding: 'utf8' }));
  } catch { return null; }
}

export function approvalProblems(stateDir, approvalPath) {
  const p = [];
  const approvals = join(stateDir, 'approvals');
  const ap = readJson(approvalPath, null);
  if (!ap) return { problems: ['approval file missing or not JSON'] };
  if (resolve(dirname(approvalPath)) !== resolve(approvals)) p.push('approval is not in the gate state approvals folder');
  if (ap.version !== 2) p.push('approval was not written by the v2 gate (no round or visual verdict); queue a fresh reviewer');
  if (ap.verdict !== 'approve') p.push('approval verdict is not approve');
  if (ap.reviewer?.model !== REVIEWER_MODEL || ap.reviewer?.effort !== OPUS_EFFORT) p.push('approval reviewer model/effort is wrong');
  const live = prLive(ap.pr);
  if (!live) p.push(`could not read ${ap.pr} from GitHub`);
  else {
    if (live.headRefOid !== ap.head) p.push(`stale approval: PR head is now ${live.headRefOid}, the approval covers ${ap.head}; a fresh reviewer must review it`);
    if (live.baseRefOid !== ap.base) p.push(`stale approval: PR base is now ${live.baseRefOid}`);
  }
  for (const e of ap.evidence || []) if (!existsSync(e.path) || sha256(e.path) !== e.sha256) p.push(`evidence ${e.label} changed or missing`);
  if (ap.ui) {
    for (const s of ap.scenarios || []) for (const side of ['before', 'after']) {
      if (!(ap.evidence || []).some((e) => e.label === `${s.id}.${side}`)) p.push(`evidence ${s.id}.${side} missing from approval`);
    }
    if (!(ap.evidence || []).some((e) => e.label === 'flow')) p.push('flow graph missing from approval');
    if (!ap.visual) p.push('UI approval has no visual verdict');
    else for (const c of VISUAL_CRITERIA) if (ap.visual[c]?.result !== 'pass') p.push(`UI approval visual ${c} is ${ap.visual[c]?.result ?? 'missing'}, not pass`);
    if ((ap.visual?.widths || []).length !== 3) p.push('UI approval visual verdict does not name three widths');
  }
  if (ap.version === 2) {
    const rounds = readJson(join(stateDir, 'rounds.json'), emptyRounds());
    p.push(...mergeReadyProblems(rounds.prs[ap.pr], { head: ap.head, approvalPath: resolve(approvalPath) }).map((x) => `not merge-ready: ${x}`));
  }
  return { problems: p, approval: ap };
}

export const blockMarker = (ap) => `<!-- god-review approval=${ap.manifestSha256} head=${ap.head} round=${ap.round} -->`;

const esc = (t) => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const unesc = (t) => t.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&amp;/g, '&');

function shouldFixLines(ap) {
  return (ap.shouldFix || []).map((s) => `${s.priority} ${s.where ? `${s.where}: ` : ''}${s.what}`);
}

export function reviewBlock(ap) {
  const rows = (ap.evidence || []).map((e) => `| ${e.label} | \`${e.sha256.slice(0, 12)}\` |`).join('\n');
  const sf = shouldFixLines(ap);
  return [
    blockMarker(ap),
    `**Independent review:** Approve · round ${ap.round} (${ap.kind}) · \`${ap.reviewer.model}\` · effort ${ap.reviewer.effort} · reviewer \`${ap.reviewer.dispatch}\``,
    `**Reviewed:** \`${ap.repo}\` #${ap.pr.split('#')[1]} · base \`${ap.base.slice(0, 8)}\` · head \`${ap.head.slice(0, 8)}\``,
    ap.ui ? `**UI:** ${ap.scenarios.map((s) => `${s.name} (${s.viewport.width}×${s.viewport.height})`).join(', ')} · goldens: ${ap.golden?.status}` : '',
    ap.ui ? `**Visual verdict:** ${visualSummary(ap.visual)}` : '',
    `**Should-Fix, filed after Merge:** ${sf.length ? `\n${sf.map((l) => `- ${l}`).join('\n')}` : 'none'}`,
    rows ? `\n| Evidence | sha256 |\n|---|---|\n${rows}` : '',
  ].filter(Boolean).join('\n');
}

export function reviewBlockHtml(ap) {
  const rows = (ap.evidence || []).map((e) => `<tr><td>${esc(e.label)}</td><td><code>${e.sha256.slice(0, 12)}</code></td></tr>`).join('');
  const sf = shouldFixLines(ap);
  return [
    blockMarker(ap),
    `<p><strong>Independent review:</strong> Approve · round ${ap.round} (${esc(ap.kind)}) · <code>${esc(ap.reviewer.model)}</code> · effort ${esc(ap.reviewer.effort)} · reviewer <code>${esc(ap.reviewer.dispatch)}</code></p>`,
    `<p><strong>Reviewed:</strong> <code>${esc(ap.repo)}</code> #${esc(ap.pr.split('#')[1])} · base <code>${ap.base.slice(0, 8)}</code> · head <code>${ap.head.slice(0, 8)}</code></p>`,
    ap.ui ? `<p><strong>UI:</strong> ${ap.scenarios.map((s) => `${esc(s.name)} (${s.viewport.width}×${s.viewport.height})`).join(', ')} · goldens: ${esc(String(ap.golden?.status))}</p>` : '',
    ap.ui ? `<p><strong>Visual verdict:</strong> ${esc(visualSummary(ap.visual))}</p>` : '',
    `<p><strong>Should-Fix, filed after Merge:</strong> ${sf.length ? '' : 'none'}</p>${sf.length ? `<ul>${sf.map((l) => `<li>${esc(l)}</li>`).join('')}</ul>` : ''}`,
    rows ? `<table><thead><tr><th>Evidence</th><th>sha256</th></tr></thead><tbody>${rows}</tbody></table>` : '',
  ].filter(Boolean).join('\n');
}

// ---------------------------------------------------------------- HTML embedding
// Orca's attachment preview serves HTML with CSP `img-src 'self' data:`, so a local path in <img src> renders blank.
// HTML artifacts carry each verified evidence image as a data: URI. Markdown keeps paths.
export const MAX_ARTIFACT_BYTES = () => Number(process.env.GOD_ARTIFACT_MAX_BYTES) || 50 * 1024 * 1024;
const SIPS = () => process.env.GOD_SIPS || '/usr/bin/sips';
export const MIME = { '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp', '.svg': 'image/svg+xml' };
const RASTER = new Set(['.png', '.jpg', '.jpeg', '.webp']);
export const isHtml = (f) => /\.html?$/i.test(f);
export const DATA_URI_RE = /data:[a-z]+\/[\w.+-]+(;[\w=.+-]+)*,[^"'\s)<>`]*/gi;
const cssOf = (text) => [
  ...[...text.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)].map((m) => m[1]),
  ...[...text.matchAll(/\sstyle\s*=\s*"([^"]*)"/gi)].map((m) => m[1]),
  ...[...text.matchAll(/\sstyle\s*=\s*'([^']*)'/gi)].map((m) => m[1]),
].join('\n');
const withoutScripts = (text) => text.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '');

export function evidenceBytes(e) {
  if (!existsSync(e.path)) return { error: `evidence ${e.label} missing at ${e.path}` };
  const bytes = readFileSync(e.path);
  if (shaBuf(bytes) !== e.sha256) return { error: `evidence ${e.label} bytes do not match the approval sha256` };
  return { bytes };
}

// Hash-linked downscale: `sips -Z <px>` of the approved bytes, written next to the artifact (never into the gate state).
export function derive(e, bytes, px, dir) {
  const ext = extname(e.path).toLowerCase();
  if (!RASTER.has(ext)) return { bytes, derivation: null };
  mkdirSync(dir, { recursive: true });
  const out = join(dir, `${e.sha256}-sipsZ${px}.png`);
  try {
    execFileSync(SIPS(), ['-Z', String(px), '-s', 'format', 'png', e.path, '--out', out], { stdio: 'pipe' });
  } catch (err) { return { error: `could not downscale ${e.label} with ${SIPS()}: ${(err.stderr || err.message).toString().trim()}` }; }
  const d = readFileSync(out);
  return { bytes: d, mime: 'image/png', derivation: { method: 'sips -Z', maxPixels: px, tool: SIPS(), sourceSha256: e.sha256, sha256: shaBuf(d), path: out } };
}

function redoDerivation(e, deriv, tmpDir) {
  mkdirSync(tmpDir, { recursive: true });
  const out = join(tmpDir, `${process.pid}-${e.sha256}.png`);
  try {
    execFileSync(SIPS(), ['-Z', String(deriv.maxPixels), '-s', 'format', 'png', e.path, '--out', out], { stdio: 'pipe' });
    return shaBuf(readFileSync(out));
  } catch { return null; }
}

export function coverageProblems(ap, labels) {
  const p = [];
  if (ap.ui) for (const s of ap.scenarios) for (const side of ['before', 'after']) {
    if (!labels.includes(`${s.id}.${side}`)) p.push(`artifact does not show ${s.id}.${side}`);
  }
  if (ap.ui && !labels.includes('flow')) p.push('artifact does not show the reviewed flow graph');
  return p;
}

export function htmlImageProblems(text, images) {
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

export function embeddedProblems(ap, side, text, tmpDir) {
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
    const redo = redoDerivation(e, d, tmpDir);
    if (redo === null) p.push(`${want.label}: could not redo the downscale to verify it`);
    else if (redo !== got) p.push(`${want.label}: embedded bytes are not the downscale of the approved evidence`);
  });
  for (const t of side.texts || []) {
    const e = byLabel[t.label];
    const re = new RegExp(`<pre data-god-evidence="${t.label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}">([\\s\\S]*?)</pre>`);
    const m = re.exec(text);
    if (!e || !m || shaBuf(Buffer.from(unesc(m[1]), 'utf8')) !== e.sha256) p.push(`${t.label}: inlined text does not match the approved evidence`);
  }
  const labels = [...listed.map((i) => i.label), ...(side.texts || []).map((t) => t.label)];
  p.push(...coverageProblems(ap, labels));
  if (Buffer.byteLength(text) > MAX_ARTIFACT_BYTES()) p.push(`artifact is over the ${MAX_ARTIFACT_BYTES()} B attachment limit`);
  return p;
}

export function checkArtifact(stateDir, approvalPath, artifactPath) {
  const { problems, approval: ap } = approvalProblems(stateDir, approvalPath);
  if (problems.length) return problems;
  if (!existsSync(artifactPath)) return ['artifact missing'];
  const side = readJson(`${artifactPath}.review.json`, null);
  const p = [];
  const text = readFileSync(artifactPath, 'utf8');
  if (!side) p.push('artifact was not built by assemble.mjs (no .review.json)');
  else {
    if (side.artifactSha256 !== sha256(artifactPath)) p.push('artifact changed after assembly');
    if (side.approvalSha256 !== sha256(approvalPath)) p.push('artifact was assembled from a different approval');
    if (isHtml(artifactPath)) {
      if (side.format !== 'html-embedded') p.push('HTML artifact was not assembled with embedded evidence');
      p.push(...embeddedProblems(ap, side, text, join(tmpdir(), 'god-gates-check')));
    } else if (/data:image\//i.test(text)) p.push('markdown artifact contains a data: image');
  }
  if (!text.includes(blockMarker(ap))) p.push('artifact lacks this approval\'s review block');
  return p;
}

export { esc as escHtml, keyOf };
