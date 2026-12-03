#!/usr/bin/env node
// Builds a review artifact from an approval written by the privileged review gate.
//
//   assemble.mjs --approval <state>/approvals/<key>.json --draft <draft.md|html> --out <artifact.md|html> [--downscale <max px>]
//
// The draft carries {{review:block}}, {{evidence:<scenario>.before}}, {{evidence:<scenario>.after}}, {{evidence:flow}}
// and, in HTML, {{evidence-text:<label>}}. Only reviewer evidence from the approval can appear; any other image is refused.
// The review block lists the round, the visual verdict (UI) and the remaining Should-Fix items with their priority.
// Refused: an approval that is stale, outside the gate state, not v2, without a passing visual verdict on a UI PR,
// or not the approval of the PR's last counted round. Writes <out>.review.json with hashes; never writes the gate state.
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, extname, join, resolve } from 'node:path';
import { die, parseArgs, sha256, shaBuf, stateDir, warn, writeJson } from './lib/io.mjs';
import {
  DATA_URI_RE, MAX_ARTIFACT_BYTES, MIME, approvalProblems, coverageProblems, derive, escHtml, evidenceBytes, htmlImageProblems,
  isHtml, reviewBlock, reviewBlockHtml,
} from './lib/approval.mjs';

const a = parseArgs(process.argv.slice(2));
if (!a.approval || !a.draft || !a.out) die('assemble needs --approval --draft --out [--downscale <max px>]', 2);
const { problems, approval: ap } = approvalProblems(stateDir(), a.approval);
if (!ap) die(problems); // nothing to build from: the approval file is missing or not JSON
if (problems.length) warn(problems);
const html = isHtml(a.out);
if (isHtml(a.draft) !== html) die('draft and --out must both be .html or both be .md');
const px = a.downscale === undefined ? null : Number(a.downscale);
if (px !== null && !(Number.isInteger(px) && px >= 64)) die('--downscale needs an integer of at least 64 (max pixels on the long side)');
if (px !== null && !html) die('--downscale applies to HTML artifacts only');
let text = readFileSync(a.draft, 'utf8');
const p = [];
if (html && new RegExp(DATA_URI_RE.source, 'i').test(text)) p.push('draft contains a data: URI; only reviewer evidence may be embedded, and assemble embeds it');
const byLabel = Object.fromEntries((ap.evidence || []).map((e) => [e.label, e]));
const derivedDir = join(dirname(resolve(a.out)), `${a.out.split('/').pop()}.derived`);
const used = []; const images = []; const texts = [];
text = text.replace(/\{\{evidence(-text)?:([\w.-]+)\}\}/g, (whole, asText, label) => {
  const e = byLabel[label];
  if (!e) { p.push(`draft asks for evidence ${label}, which the approval does not have`); return whole; }
  used.push(e);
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
    const d = derive(e, bytes, px, derivedDir);
    if (d.error) { p.push(d.error); return whole; }
    bytes = d.bytes; mime = d.mime || mime; derivation = d.derivation;
  }
  images.push({ label, sha256: e.sha256, embeddedSha256: shaBuf(bytes), bytes: bytes.length, mime, ...(derivation ? { derivation } : {}) });
  return `data:${mime};base64,${bytes.toString('base64')}`;
});
if (!text.includes('{{review:block}}')) p.push('draft has no {{review:block}} placeholder');
text = text.replace('{{review:block}}', html ? reviewBlockHtml(ap) : reviewBlock(ap));
if (html) p.push(...htmlImageProblems(text, images));
else {
  const allowed = new Set((ap.evidence || []).map((e) => e.path));
  const refs = [...text.matchAll(/!\[[^\]]*\]\(([^)\s]+)[^)]*\)|<img[^>]*\ssrc=["']([^"']+)["']/g)].map((x) => x[1] || x[2]);
  for (const r of refs) if (!allowed.has(r)) p.push(`image ${r} is not reviewer evidence from the approval`);
}
p.push(...coverageProblems(ap, used.map((e) => e.label)));
if (p.length) warn(p);
const size = Buffer.byteLength(text);
if (size > MAX_ARTIFACT_BYTES()) {
  // advisory (the limit is Orca's attachment limit): the artifact is still written
  const big = [...images].sort((x, y) => y.bytes - x.bytes).slice(0, 5).map((i) => `${i.label} ${i.bytes} B`).join(', ');
  warn([`artifact is ${size} B, over the ${MAX_ARTIFACT_BYTES()} B attachment limit; no scenario was dropped`,
    px === null ? 'rerun with --downscale <max px> for a recorded, hash-linked sips derivation' : `still over the limit at --downscale ${px}; lower it or split the artifact`,
    `largest images: ${big}`]);
}
writeFileSync(a.out, text);
writeJson(`${a.out}.review.json`, {
  approval: resolve(a.approval), approvalSha256: sha256(a.approval), pr: ap.pr, head: ap.head, base: ap.base, round: ap.round,
  reviewer: ap.reviewer, format: html ? 'html-embedded' : 'markdown-paths', shouldFix: ap.shouldFix || [],
  evidence: used.map(({ label, path, sha256: h }) => ({ label, path, sha256: h })),
  ...(html ? { images, texts, maxBytes: MAX_ARTIFACT_BYTES(), bytes: size } : {}),
  artifactSha256: sha256(a.out),
});
console.log(`Assembled ${resolve(a.out)} (${size} B${html ? `, ${images.length} embedded images` : ''}); Should-Fix listed: ${(ap.shouldFix || []).length}`);
