// HTML artifacts embed verified evidence as data: URIs (Orca preview CSP: img-src 'self' data:).
// Migrated from GOD proposed/item-34 tests/embed.test.mjs onto the v2 gate (three widths per scenario, visual verdict).
// Fake orca + gh, temp state; real /usr/bin/sips for the downscale derivation. No live calls.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { ASSEMBLE, CHECK, NEEDS_YOU, approvedPath, launchReviewer, png, sandbox as baseSandbox, sha, verify, writeManifest } from './helpers.mjs';

const sandbox = (env = {}) => {
  const s = baseSandbox({ paths: ['web/src/Desk.tsx'], env });
  const priv = s.gate;
  s.gate = (cmd, ...a) => (cmd === 'assemble' ? s.run(ASSEMBLE, ...a) : cmd === 'check' ? s.run(CHECK, ...a) : priv(cmd, ...a));
  const calls = s.callText;
  s.calls = calls;
  return s;
};

// One scenario at three widths (six images) and a .md flow graph.
const IDS = ['s1-phone', 's1-tablet', 's1-desktop'];
function approve(s, { w = 64, h = 48 } = {}) {
  const l = launchReviewer(s);
  const f = writeManifest(s, l, { ui: true, imgs: { w, h }, mutate: (m, wt) => {
    const flow = 'Today -> Review -> Send <x> & "y"\n';
    writeFileSync(join(wt, 'evidence', 'flow.md'), flow);
    Object.assign(m.ui.flowGraph, { path: 'evidence/flow.md', sha256: sha(Buffer.from(flow)) });
  } });
  const r = verify(s, f);
  assert.equal(r.status, 0, r.stderr);
  return approvedPath(s);
}

const HTML_DRAFT = `<!doctype html><html><body>
{{review:block}}
${IDS.map((id) => `<figure><img alt="${id} before" src="{{evidence:${id}.before}}"><img alt="${id} after" src="{{evidence:${id}.after}}"></figure>`).join('\n')}
{{evidence-text:flow}}
</body></html>
`;
const MD_DRAFT = `{{review:block}}\n${IDS.map((id) => `![b]({{evidence:${id}.before}}) ![a]({{evidence:${id}.after}})`).join(' ')} [f]({{evidence:flow}})\n`;
const LABELS = IDS.flatMap((id) => [`${id}.before`, `${id}.after`]);
const draft = (s, body, name = 'draft.html') => { const f = join(s.dir, name); writeFileSync(f, body); return f; };
const outFile = (s) => join(s.dir, 'artifact.html');
const sidecar = (out) => JSON.parse(readFileSync(`${out}.review.json`, 'utf8'));
// Forger who edits the artifact and rewrites the sidecar's artifact hash so only the embedded-bytes check can catch it.
function forge(out, edit) {
  const t = edit(readFileSync(out, 'utf8'));
  writeFileSync(out, t);
  const sc = sidecar(out);
  sc.artifactSha256 = sha(Buffer.from(t));
  writeFileSync(`${out}.review.json`, JSON.stringify(sc));
}
const uris = (t) => [...t.matchAll(/data:image\/png;base64,[A-Za-z0-9+/=]+/g)].map((m) => m[0]);

// ---------------- valid embed ----------------

test('embed: HTML artifact carries every verified image as a data: URI, no local paths, check passes', () => {
  const s = sandbox();
  const ap = approve(s);
  const out = outFile(s);
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', out);
  assert.equal(r.status, 0, r.stderr);
  const t = readFileSync(out, 'utf8');
  assert.equal(uris(t).length, 6);
  assert.doesNotMatch(t, /state\/approvals|\/tmp\/|file:/);
  assert.match(t, /<pre data-god-evidence="flow">Today -&gt; Review -&gt; Send &lt;x&gt; &amp; &quot;y&quot;/);
  assert.match(t, /Independent review:<\/strong> Approve · round 1 \(full\) · <code>claude-code\/claude-opus-5-5<\/code>/);
  const sc = sidecar(out);
  assert.equal(sc.format, 'html-embedded');
  const evid = Object.fromEntries(JSON.parse(readFileSync(ap, 'utf8')).evidence.map((e) => [e.label, e.sha256]));
  assert.deepEqual(sc.images.map((i) => i.label), LABELS);
  for (const i of sc.images) { assert.equal(i.sha256, evid[i.label]); assert.equal(i.embeddedSha256, i.sha256); }
  uris(t).forEach((u, k) => assert.equal(sha(Buffer.from(u.split(',')[1], 'base64')), sc.images[k].sha256));
  assert.equal(s.gate('check', '--approval', ap, '--artifact', out).status, 0);
  const card = s.run(NEEDS_YOU, '--item', '25', '--ask', 'Merge #323?', '--option', 'Merge', '--file', out, '--approval', ap);
  assert.equal(card.status, 0, card.stderr);
  assert.match(s.calls(), /bot item set 25 --status needs-you/);
});

test('embed: markdown drafts keep file paths (no data: URIs)', () => {
  const s = sandbox();
  const ap = approve(s);
  const out = join(s.dir, 'artifact.md');
  assert.equal(s.gate('assemble', '--approval', ap, '--draft', draft(s, MD_DRAFT, 'd.md'), '--out', out).status, 0);
  const t = readFileSync(out, 'utf8');
  assert.doesNotMatch(t, /data:/);
  assert.match(t, /state\/approvals\/.*\.png/);
  assert.equal(sidecar(out).format, 'markdown-paths');
  assert.equal(s.gate('check', '--approval', ap, '--artifact', out).status, 0);
});

// ---------------- swapped bytes ----------------

test('swapped: stored evidence replaced before assembly is advised against (exit 0)', () => {
  const s = sandbox();
  const ap = approve(s);
  const e = JSON.parse(readFileSync(ap, 'utf8')).evidence.find((x) => x.label === 's1-phone.after');
  writeFileSync(e.path, png(64, 48, 999));
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', outFile(s));
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /s1-phone.after changed or missing|s1-phone.after bytes do not match/);
});

test('swapped: two approved images exchanged inside the artifact are advised against by check', () => {
  const s = sandbox();
  const ap = approve(s);
  const out = outFile(s);
  assert.equal(s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', out).status, 0);
  forge(out, (t) => { const [a, b] = uris(t); return t.replace(a, '@@A@@').replace(b, a).replace('@@A@@', b); });
  const r = s.gate('check', '--approval', ap, '--artifact', out);
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /s1-phone.before: embedded bytes do not match the approved evidence/);
});

test('swapped: a foreign image replacing an embedded one, with the sidecar relabelled, is advised against (exit 0)', () => {
  const s = sandbox();
  const ap = approve(s);
  const out = outFile(s);
  assert.equal(s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', out).status, 0);
  const foreign = png(64, 48, 4242);
  forge(out, (t) => t.replace(uris(t)[3], `data:image/png;base64,${foreign.toString('base64')}`));
  const sc = sidecar(out);
  sc.images[3].sha256 = sha(foreign); sc.images[3].embeddedSha256 = sha(foreign);
  writeFileSync(`${out}.review.json`, JSON.stringify(sc));
  const r = s.gate('check', '--approval', ap, '--artifact', out);
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /s1-tablet.after: sidecar sha256 differs from the approval/);
});

// ---------------- foreign data URI ----------------

test('foreign data: URI in the draft is advised against at assembly', () => {
  const s = sandbox();
  const ap = approve(s);
  const body = HTML_DRAFT.replace('</body>', `<img src="data:image/png;base64,${png(8, 8, 1).toString('base64')}"></body>`);
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, body), '--out', outFile(s));
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /draft contains a data: URI/);
});

test('foreign data: URI added after assembly (CSS url, sidecar rehashed) is advised against by check', () => {
  const s = sandbox();
  const ap = approve(s);
  const out = outFile(s);
  assert.equal(s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', out).status, 0);
  forge(out, (t) => t.replace('<body>', `<body><div style="background:url(data:image/gif;base64,R0lGODlhAQABAAAAACw=)"></div>`));
  const r = s.gate('check', '--approval', ap, '--artifact', out);
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /7 data: URIs, expected 6/);
});

test('a local path or remote URL image in an HTML draft is advised against (exit 0)', () => {
  const s = sandbox();
  const ap = approve(s);
  for (const src of ['/Users/x/shot.png', 'https://example.com/a.png']) {
    const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT.replace('</body>', `<img src="${src}"></body>`)), '--out', outFile(s));
    assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
    assert.match(r.stderr, /is not embedded reviewer evidence/);
  }
});

test('the hand-made data-URI copy (#323 incident) is advised against by check', () => {
  const s = sandbox();
  const ap = approve(s);
  const md = join(s.dir, 'artifact.md');
  assert.equal(s.gate('assemble', '--approval', ap, '--draft', draft(s, MD_DRAFT, 'd.md'), '--out', md).status, 0);
  const hand = join(s.dir, 'hand.html');
  let t = readFileSync(md, 'utf8');
  for (const e of JSON.parse(readFileSync(ap, 'utf8')).evidence) t = t.replace(e.path, `data:image/png;base64,${readFileSync(e.path).toString('base64')}`);
  writeFileSync(hand, t);
  const r = s.gate('check', '--approval', ap, '--artifact', hand);
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /not built by assemble/);
});

// ---------------- missing scenario ----------------

test('missing scenario: an HTML draft without s1-desktop.after is advised against (exit 0)', () => {
  const s = sandbox();
  const ap = approve(s);
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT.replace('<img alt="s1-desktop after" src="{{evidence:s1-desktop.after}}">', '')), '--out', outFile(s));
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /does not show s1-desktop.after/);
});

test('missing scenario: an embedded image removed after assembly is advised against by check', () => {
  const s = sandbox();
  const ap = approve(s);
  const out = outFile(s);
  assert.equal(s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', out).status, 0);
  forge(out, (t) => t.replace(/<img alt="s1-desktop after" src="data:[^"]+">/, ''));
  const sc = sidecar(out);
  sc.images = sc.images.filter((i) => i.label !== 's1-desktop.after');
  sc.artifactSha256 = sha(readFileSync(out));
  writeFileSync(`${out}.review.json`, JSON.stringify(sc));
  const r = s.gate('check', '--approval', ap, '--artifact', out);
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /does not show s1-desktop.after/);
});

test('missing scenario: the flow graph must be inlined too', () => {
  const s = sandbox();
  const ap = approve(s);
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT.replace('{{evidence-text:flow}}', '')), '--out', outFile(s));
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /reviewed flow graph/);
});

// ---------------- oversize ----------------

test('oversize: over the limit is advised, every scenario kept, and the limit reported', () => {
  const s = sandbox({ GOD_ARTIFACT_MAX_BYTES: '100000' });
  const ap = approve(s, { w: 200, h: 150 });
  const out = outFile(s);
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', out);
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /over the 100000 B attachment limit; no scenario was dropped/);
  assert.match(r.stderr, /--downscale/);
  assert.equal(existsSync(out), true); // advisory: the artifact is still written
});

test('oversize: --downscale embeds a recorded, hash-linked sips derivation that check redoes', () => {
  const s = sandbox({ GOD_ARTIFACT_MAX_BYTES: '100000' });
  const ap = approve(s, { w: 200, h: 150 });
  const out = outFile(s);
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', out, '--downscale', '64');
  assert.equal(r.status, 0, r.stderr);
  const sc = sidecar(out);
  assert.equal(sc.images.length, 6);
  for (const i of sc.images) {
    assert.equal(i.derivation.method, 'sips -Z');
    assert.equal(i.derivation.maxPixels, 64);
    assert.equal(i.derivation.sourceSha256, i.sha256);
    assert.equal(i.embeddedSha256, i.derivation.sha256);
    assert.notEqual(i.embeddedSha256, i.sha256);
  }
  assert.ok(sc.bytes <= 100000);
  const c = s.gate('check', '--approval', ap, '--artifact', out);
  assert.equal(c.status, 0, c.stderr);
});

test('oversize: a derived image swapped for another (sidecar rewritten to match) is advised against (exit 0)', () => {
  const s = sandbox({ GOD_ARTIFACT_MAX_BYTES: '100000' });
  const ap = approve(s, { w: 200, h: 150 });
  const out = outFile(s);
  assert.equal(s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', out, '--downscale', '64').status, 0);
  const fake = png(64, 48, 777);
  forge(out, (t) => t.replace(uris(t)[0], `data:image/png;base64,${fake.toString('base64')}`));
  const sc = sidecar(out);
  sc.images[0].embeddedSha256 = sha(fake); sc.images[0].derivation.sha256 = sha(fake);
  writeFileSync(`${out}.review.json`, JSON.stringify(sc));
  const r = s.gate('check', '--approval', ap, '--artifact', out);
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /s1-phone.before: embedded bytes are not the downscale of the approved evidence/);
});

test('oversize: still too large after --downscale is advised with the limit, not dropped', () => {
  const s = sandbox({ GOD_ARTIFACT_MAX_BYTES: '3000' });
  const ap = approve(s, { w: 200, h: 150 });
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, HTML_DRAFT), '--out', outFile(s), '--downscale', '64');
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /still over the limit at --downscale 64/);
});

// ---------------- real Vite/React bundles ----------------

const BUNDLE = '<script type="module">var Ce={pending:!1,data:null};function x(e){return`data`in e?e.data:null}const s=`url(`;'
  + `const img=[${LABELS.map((l) => `"{{evidence:${l}}}"`).join(',')}];`
  + 'const t=`<img srcset="a 1x">`;</script>';

test('bundle: minified JS (data:null, `url(`, srcset in strings) is not mistaken for images; placeholders in JS embed and check', () => {
  const s = sandbox();
  const ap = approve(s);
  const out = outFile(s);
  const body = `<!doctype html><html><body>{{review:block}}{{evidence-text:flow}}${BUNDLE}</body></html>`;
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, body), '--out', out);
  assert.equal(r.status, 0, r.stderr);
  assert.equal(uris(readFileSync(out, 'utf8')).length, 6);
  assert.equal(s.gate('check', '--approval', ap, '--artifact', out).status, 0);
});

test('bundle: a foreign data: image inside a script string is still advised against', () => {
  const s = sandbox();
  const ap = approve(s);
  const body = `<!doctype html><html><body>{{review:block}}{{evidence-text:flow}}${BUNDLE.replace('</script>', `const f="data:image/png;base64,${png(4, 4, 3).toString('base64')}";</script>`)}</body></html>`;
  const r = s.gate('assemble', '--approval', ap, '--draft', draft(s, body), '--out', outFile(s));
  assert.equal(r.status, 0, r.stderr); // advisory since 2026-12-03
  assert.match(r.stderr, /draft contains a data: URI/);
});
