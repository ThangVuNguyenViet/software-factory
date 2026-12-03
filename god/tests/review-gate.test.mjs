// Review gate: migrated from GOD proposed/item-34 (spec, verify refusals, Orca provenance, assemble, needs-you, telemetry)
// and extended for item 68 (v2 manifest, uiCheck, visual verdict, stale head through check).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  ASSEMBLE, CHECK, GATE, HEAD, HEAD2, IMPL, NEEDS_YOU, PR, QUEUE, SPEC, approvedPath, buildSpec, launchReviewer, sandbox, sha, showJson, verify, writeManifest,
} from './helpers.mjs';

const UI_PATHS = ['src/components/Desk.tsx', 'src/engine.ts'];

// ---------------- spec ----------------

test('spec: v2 marker, PR link, ticket; UI section only when the diff is visible', () => {
  const s = sandbox();
  const { out } = buildSpec(s);
  const t = readFileSync(out, 'utf8');
  assert.match(t, new RegExp(`god-review-spec v2 pr=${PR} head=${HEAD} implementor=${IMPL} round=1 kind=full ui=no ui-source=diff mustfix=-`));
  assert.match(t, /github.com\/Braise-Lab\/nestle-vn\/pull\/323/);
  assert.doesNotMatch(t, /three named widths/);
  assert.match(t, /uiCheck/);
  s.setPaths(UI_PATHS);
  const ui = readFileSync(buildSpec(s).out, 'utf8');
  assert.match(ui, /ui=yes ui-source=diff/);
  assert.match(ui, /three named widths/);
  assert.match(ui, /Visible paths: src\/components\/Desk.tsx/);
});

test('spec: --ui and --no-ui override the diff and say so', () => {
  const s = sandbox({ paths: UI_PATHS });
  assert.match(readFileSync(buildSpec(s, { extra: ['--no-ui'] }).out, 'utf8'), /ui=no ui-source=flag[\s\S]*Set by hand \(--no-ui\); the diff said yes/);
  s.setPaths(['lib/x.py']);
  assert.match(readFileSync(buildSpec(s, { extra: ['--ui'] }).out, 'utf8'), /ui=yes ui-source=flag/);
});

test('spec: --paths-file replaces gh', () => {
  const s = sandbox();
  const pf = s.brief('paths.txt', 'web/pages/index.astro\n');
  assert.match(readFileSync(buildSpec(s, { extra: ['--paths-file', pf] }).out, 'utf8'), /ui=yes/);
});

test('spec: a short sha is still malformed; an --out under a temp directory is advisory (written, exit 0)', () => {
  const s = sandbox();
  assert.equal(s.run(SPEC, '--pr', PR, '--head', 'abc123', '--implementor-dispatch', IMPL, '--ticket', 't', '--out', join(s.briefs, 'x')).status, 1);
  const out = join(s.fakeTmp, 'x.md');
  const r = s.run(SPEC, '--pr', PR, '--head', HEAD, '--implementor-dispatch', IMPL, '--ticket', 't', '--out', out);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /ADVISORY \(not blocked\)[\s\S]*temporary directory/);
  assert.ok(existsSync(out));
});

// ---------------- verify: valid ----------------

test('verify: valid non-UI manifest -> v2 approval, round 1 approve', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  const r = verify(s, writeManifest(s, l, { shouldFix: [{ where: 'a.ts:3', what: 'rename', priority: 'P3' }] }));
  assert.equal(r.status, 0, r.stderr);
  const ap = JSON.parse(readFileSync(approvedPath(s), 'utf8'));
  assert.deepEqual([ap.version, ap.round, ap.kind, ap.ui, ap.implementor], [2, 1, 'full', false, IMPL]);
  assert.deepEqual(ap.shouldFix, [{ where: 'a.ts:3', what: 'rename', priority: 'P3' }]);
  assert.equal(s.readState('rounds.json').prs[PR].rounds[0].status, 'approve');
});

test('verify: valid UI manifest -> approval with evidence for three widths and the visual verdict', () => {
  const s = sandbox({ paths: UI_PATHS });
  const l = launchReviewer(s);
  const r = verify(s, writeManifest(s, l, { ui: true }));
  assert.equal(r.status, 0, r.stderr);
  const ap = JSON.parse(readFileSync(approvedPath(s), 'utf8'));
  assert.equal(ap.ui, true);
  assert.deepEqual(ap.visual.widths.map((w) => w.name), ['phone', 'tablet', 'desktop']);
  assert.equal(ap.evidence.length, 7);
  for (const e of ap.evidence) assert.equal(sha(readFileSync(e.path)), e.sha256);
});

test('verify: must-fix -> findings JSON and implementor brief, exit 3, no approval', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  const r = verify(s, writeManifest(s, l, { verdict: 'must-fix' }));
  assert.equal(r.status, 3, r.stderr);
  assert.match(r.stdout, new RegExp(`resume --dispatch ${IMPL}`));
  const md = readFileSync(join(s.state, 'findings', `Braise-Lab_nestle-vn_323_${HEAD}.md`), 'utf8');
  assert.match(md, new RegExp(`god-findings v1 pr=${PR} head=${HEAD} implementor=${IMPL} round=1`));
  assert.match(md, /`MF1` a.ts:1: x breaks/);
  assert.ok(!existsSync(approvedPath(s)));
});

// ---------------- verify: refusals ----------------

const uiRejects = [
  ['missing before screenshot', (m) => { m.ui.scenarios[0].before.path = 'evidence/nope.png'; }, /before: file missing/],
  ['missing flow graph', (m) => { delete m.ui.flowGraph; }, /flow: path missing/],
  ['flow graph without states', (m) => { m.ui.flowGraph.states = []; }, /flow graph: states missing/],
  ['hash mismatch', (m, w) => { writeFileSync(join(w, 'evidence', 's1-phone-after.png'), 'tampered'); }, /s1-phone.after: sha256 mismatch/],
  ['after captured at old head', (m) => { m.ui.scenarios[0].after.commit = HEAD2; }, /captured at/],
  ['before not at base', (m) => { m.ui.scenarios[0].before.commit = HEAD; }, /before: captured at/],
  ['no viewport', (m) => { delete m.ui.scenarios[0].viewport; }, /viewport/],
  ['no scenarios', (m) => { m.ui.scenarios = []; }, /no scenarios/],
  ['no attestation', (m) => { delete m.ui.attestation; }, /attestation missing/],
  ['attestation signed by implementor', (m) => { m.ui.attestation.reviewerDispatch = IMPL; }, /not signed by the reviewer/],
  ['attestation skips flow', (m) => { m.ui.attestation.inspected = m.ui.attestation.inspected.filter((x) => x !== 'flow'); }, /does not cover the flow/],
  ['golden missing but approve', (m) => { m.ui.golden.status = 'missing'; }, /golden coverage missing/],
  ['no golden status', (m) => { delete m.ui.golden; }, /golden coverage status missing/],
  // visual verdict (item 68)
  ['visual verdict missing', (m) => { delete m.ui.visual; }, /ui.visual missing/],
  ...['hierarchy', 'spacing', 'clipping', 'consistency', 'accessibility'].map((c) => [`visual ${c} missing`, (m) => { delete m.ui.visual[c]; }, new RegExp(`ui.visual.${c} missing`)]),
  ['visual note missing', (m) => { m.ui.visual.spacing.note = ''; }, /ui.visual.spacing.note missing/],
  ['visual result not pass/fail', (m) => { m.ui.visual.clipping.result = 'ok'; }, /clipping.result must be pass or fail/],
  ['two widths only', (m) => { m.ui.visual.widths.pop(); }, /exactly 3 widths/],
  ['width without a name', (m) => { m.ui.visual.widths[0].name = ''; }, /has no name/],
  ['width not captured', (m) => { m.ui.visual.widths[2].width = 1920; }, /no scenario was captured at desktop \(1920px\)/],
  ['visual fail with approve', (m) => { m.ui.visual.clipping = { result: 'fail', note: 'price cut at 390' }; }, /a visual fail is Must-Fix/],
];
for (const [name, mutate, re] of uiRejects) {
  test(`verify advises (and still approves): ${name}`, () => {
    const s = sandbox({ paths: UI_PATHS });
    const l = launchReviewer(s);
    const r = verify(s, writeManifest(s, l, { ui: true, mutate }));
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stderr, /ADVISORY \(not blocked\)/);
    assert.match(r.stderr, re);
    const ap = JSON.parse(readFileSync(approvedPath(s), 'utf8'));
    assert.ok(ap.advisories.some((x) => re.test(x)), JSON.stringify(ap.advisories));
    assert.equal(s.readState('rounds.json').prs[PR].rounds[0].status, 'approve');
  });
}

test('verify: a visual fail as Must-Fix with "visual" set is recorded as findings', () => {
  const s = sandbox({ paths: UI_PATHS });
  const l = launchReviewer(s);
  const r = verify(s, writeManifest(s, l, { ui: true, verdict: 'must-fix',
    mustFix: [{ id: 'MF1', where: 'Desk.tsx:40', what: 'price clipped at phone width', seen: 's1-phone after', visual: 'clipping' }],
    mutate: (m) => { m.ui.visual.clipping = { result: 'fail', note: 'price cut at 390' }; } }));
  assert.equal(r.status, 3, r.stderr);
  assert.match(readFileSync(join(s.state, 'findings', `Braise-Lab_nestle-vn_323_${HEAD}.md`), 'utf8'), /Visual: clipping/);
});

test('verify advises: a visual fail with no Must-Fix item naming it (the findings are still recorded)', () => {
  const s = sandbox({ paths: UI_PATHS });
  const l = launchReviewer(s);
  const r = verify(s, writeManifest(s, l, { ui: true, verdict: 'must-fix', mutate: (m) => { m.ui.visual.spacing = { result: 'fail', note: 'cramped' }; } }));
  assert.equal(r.status, 3);
  assert.match(r.stderr, /visual spacing failed but no Must-Fix item has "visual": "spacing"/);
});

// uiCheck: the reviewer confirms the diff-derived classification.
test('verify advises: uiCheck missing', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  const r = verify(s, writeManifest(s, l, { mutate: (m) => { delete m.uiCheck; } }));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /uiCheck missing/);
});

test('verify advises: uiCheck.derived disagrees with the spec', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  const r = verify(s, writeManifest(s, l, { uiCheck: { derived: 'yes', reviewer: 'no', why: 'x' } }));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /the spec classified the change as ui=no/);
});

test('verify: reviewer overturns a non-UI diff to UI -> the ui block and visual verdict are expected (advisory when missing)', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  const bad = verify(s, writeManifest(s, l, { uiCheck: { derived: 'no', reviewer: 'yes', why: 'engine output renders on the chart' } }));
  assert.equal(bad.status, 0, bad.stderr);
  assert.match(bad.stderr, /reviewer is yes but the manifest has no ui block/);
  const ok = verify(s, writeManifest(s, l, { ui: true, uiCheck: { derived: 'no', reviewer: 'yes', why: 'engine output renders on the chart' } }));
  assert.equal(ok.status, 0, ok.stderr);
  assert.equal(JSON.parse(readFileSync(approvedPath(s), 'utf8')).ui, true);
});

test('verify: reviewer overturns a UI diff to non-UI with a reason -> approval without UI evidence', () => {
  const s = sandbox({ paths: ['src/components/README.md.tsx'] });
  const l = launchReviewer(s);
  const r = verify(s, writeManifest(s, l, { uiCheck: { derived: 'yes', reviewer: 'no', why: 'only a type rename, nothing renders differently' } }));
  assert.equal(r.status, 0, r.stderr);
});

const rejects = [
  ['stale head', {}, (s) => s.setGh(HEAD2), /stale head/],
  ['stale base', {}, (s) => s.setGh(HEAD, '2'.repeat(40)), /stale base/],
  ['reviewer is not the queued one', { mutate: (m) => { m.reviewer.dispatch = 'ctx_888888888888'; } }, null, /is not the queued reviewer/],
  ['reviewer is the implementor', { mutate: (m) => { m.reviewer.dispatch = IMPL; } }, null, /not the queued reviewer/],
  ['repo mismatch', { mutate: (m) => { m.repo = 'Braise-Lab/other'; } }, null, /repo must match/],
  ['approve with must-fix items', { mutate: (m) => { m.mustFix = [{ id: 'A', where: 'x', what: 'y', seen: 'z' }]; } }, null, /approve with Must-Fix/],
  ['no checks', { mutate: (m) => { m.checks = []; } }, null, /checks/],
  ['v1 manifest', { mutate: (m) => { m.version = 1; } }, null, /version must be 2/],
  ['wrong round', { mutate: (m) => { m.round = 2; } }, null, /manifest.round is 2; the queued round is 1/],
  ['must-fix without id', { verdict: 'must-fix', mustFix: [{ where: 'a', what: 'b', seen: 'c' }] }, null, /id missing/],
  ['should-fix without priority', { shouldFix: [{ what: 'tidy' }] }, null, /priority must be one of P0, P1, P2, P3/],
  ['head not queued for review', { head: HEAD2 }, (s) => s.setGh(HEAD2), /no reviewer was queued/],
];
for (const [name, opts, before, re] of rejects) {
  // Advisory since 2026-12-03: the doubt is printed and the verdict recorded, except where there is no round to record against.
  const nothingToRecord = name === 'head not queued for review';
  test(`verify advises${nothingToRecord ? ' (and cannot record)' : ''}: ${name}`, () => {
    const s = sandbox();
    const l = launchReviewer(s);
    if (before) before(s);
    const r = verify(s, writeManifest(s, l, opts));
    assert.equal(r.status, nothingToRecord ? 1 : opts.verdict === 'must-fix' ? 3 : 0, r.stdout + r.stderr);
    assert.match(r.stderr, /ADVISORY \(not blocked\)/);
    assert.match(r.stderr, re);
    if (nothingToRecord) assert.match(r.stderr, /CANNOT RECORD/);
  });
}

const orcaRejects = [
  ['Sonnet reviewer per Orca', { model: 'claude-code/claude-sonnet-5-5' }, /reviewer model is/],
  ['high effort per Orca', { effort: 'high' }, /reviewer effort is high/],
  ['codex reviewer per Orca', { agent: 'codex' }, /reviewer agent is codex/],
  ['reused terminal per Orca', { reason: 'reused_terminal' }, /reused terminal/],
  ['implementor worktree per Orca', { worktree: '/wt/impl' }, /shared the implementor worktree/],
  ['reviewer still running', { outcome: 'in_progress', status: 'dispatched' }, /has not finished/],
];
for (const [name, show, re] of orcaRejects) {
  test(`verify advises (and still approves): ${name}`, () => {
    const s = sandbox();
    const l = launchReviewer(s);
    s.setShow(showJson(show));
    const r = verify(s, writeManifest(s, l));
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stderr, re);
  });
}

test('verify advises: Orca says Opus but the reviewer session answered with claude-code/default', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  const d = join(s.dir, 'sessions', '--wt-rev--');
  mkdirSync(d, { recursive: true });
  writeFileSync(join(d, 's.jsonl'), [
    { type: 'message', message: { role: 'user', content: `--dispatch-id ${l.ctx}` } },
    { type: 'message', message: { role: 'assistant', provider: 'claude-code', model: 'default', usage: { input: 1 } } },
  ].map((x) => JSON.stringify(x)).join('\n'));
  const r = verify(s, writeManifest(s, l));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /session answered with claude-code\/default/);
});

// ---------------- assemble / check / needs-you ----------------

const GOOD_MD = '# PR #323\n\n{{review:block}}\n';
const UI_MD = (ids) => `# PR #323\n\n{{review:block}}\n\n${ids.map((id) => `![b]({{evidence:${id}.before}}) ![a]({{evidence:${id}.after}})`).join('\n')}\n\n[flow]({{evidence:flow}})\n`;
const UI_IDS = ['s1-phone', 's1-tablet', 's1-desktop'];
const draft = (s, body, name = 'draft.md') => { const f = join(s.dir, name); writeFileSync(f, body); return f; };

function approvedUi(s, opts = {}) {
  const l = launchReviewer(s);
  const r = verify(s, writeManifest(s, l, { ui: true, ...opts }));
  assert.equal(r.status, 0, r.stderr);
  return approvedPath(s);
}

test('assemble: UI artifact lists round, visual verdict and Should-Fix; check passes', () => {
  const s = sandbox({ paths: UI_PATHS });
  const ap = approvedUi(s, { shouldFix: [{ where: 'Desk.tsx:9', what: 'align icon', priority: 'P2' }] });
  const out = join(s.dir, 'artifact.md');
  const r = s.run(ASSEMBLE, '--approval', ap, '--draft', draft(s, UI_MD(UI_IDS)), '--out', out);
  assert.equal(r.status, 0, r.stderr);
  const t = readFileSync(out, 'utf8');
  assert.match(t, /Approve · round 1 \(full\) · `claude-code\/claude-opus-5-5` · effort medium/);
  assert.match(t, /Visual verdict:\*\* hierarchy pass, spacing pass, clipping pass, consistency pass, accessibility pass at phone 390px, tablet 834px, desktop 1440px/);
  assert.match(t, /Should-Fix, filed after Merge:\*\* \n- P2 Desk.tsx:9: align icon/);
  assert.equal(s.run(CHECK, '--approval', ap, '--artifact', out).status, 0);
});

for (const [name, body, re] of [
  ['own screenshot', UI_MD(UI_IDS) + '\n![mine](/x/my-shot.png)\n', /not reviewer evidence/],
  ['html img of own capture', UI_MD(UI_IDS) + '\n<img src="shots/after.png">\n', /not reviewer evidence/],
  ['unknown evidence id', UI_MD(UI_IDS) + '\n{{evidence:s9.after}}\n', /does not have/],
  ['drops a width', UI_MD(['s1-phone', 's1-tablet']), /does not show s1-desktop.before/],
  ['drops the flow graph', UI_MD(UI_IDS).replace('[flow]({{evidence:flow}})', ''), /flow graph/],
  ['no review block', UI_MD(UI_IDS).replace('{{review:block}}', ''), /review:block/],
]) {
  test(`assemble advises (and still writes the artifact): ${name}`, () => {
    const s = sandbox({ paths: UI_PATHS });
    const ap = approvedUi(s);
    const out = join(s.dir, 'a.md');
    const r = s.run(ASSEMBLE, '--approval', ap, '--draft', draft(s, body), '--out', out);
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stderr, /ADVISORY \(not blocked\)/);
    assert.match(r.stderr, re);
    assert.ok(existsSync(out));
  });
}

test('assemble and check advise on a UI approval whose visual verdict was edited after verify (exit 0)', () => {
  const s = sandbox({ paths: UI_PATHS });
  const ap = approvedUi(s);
  const out = join(s.dir, 'a.md');
  assert.equal(s.run(ASSEMBLE, '--approval', ap, '--draft', draft(s, UI_MD(UI_IDS)), '--out', out).status, 0);
  const j = JSON.parse(readFileSync(ap, 'utf8'));
  delete j.visual.accessibility;
  writeFileSync(ap, JSON.stringify(j));
  const c = s.run(CHECK, '--approval', ap, '--artifact', out);
  assert.equal(c.status, 0, c.stderr);
  assert.match(c.stderr, /visual accessibility is missing/);
  assert.match(c.stdout, /NOT OK \(advisory\)/);
  const a = s.run(ASSEMBLE, '--approval', ap, '--draft', draft(s, UI_MD(UI_IDS)), '--out', join(s.dir, 'b.md'));
  assert.match(a.stderr, /visual accessibility is missing/);
});

test('stale head: assemble and check advise (exit 0) once the PR head moves after approval', () => {
  const s = sandbox();
  launchReviewer(s);
  assert.equal(verify(s, writeManifest(s, { ctx: s.readState('rounds.json').prs[PR].rounds[0].reviewerDispatch, round: 1, kind: 'full' })).status, 0);
  const ap = approvedPath(s);
  const out = join(s.dir, 'a.md');
  assert.equal(s.run(ASSEMBLE, '--approval', ap, '--draft', draft(s, GOOD_MD), '--out', out).status, 0);
  s.setGh(HEAD2);
  const c = s.run(CHECK, '--approval', ap, '--artifact', out);
  assert.equal(c.status, 0, c.stderr);
  assert.match(c.stderr, new RegExp(`stale approval: PR head is now ${HEAD2}`));
  assert.match(s.run(ASSEMBLE, '--approval', ap, '--draft', draft(s, GOOD_MD), '--out', join(s.dir, 'b.md')).stderr, /stale approval/);
});

test('assemble advises: approval copied outside the gate state', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  verify(s, writeManifest(s, l));
  const fake = join(s.dir, 'approval.json');
  writeFileSync(fake, readFileSync(approvedPath(s)));
  assert.match(s.run(ASSEMBLE, '--approval', fake, '--draft', draft(s, GOOD_MD), '--out', join(s.dir, 'a.md')).stderr, /not in the gate state/);
});

test('assemble advises: a v1 approval from the old gate', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  verify(s, writeManifest(s, l));
  const j = JSON.parse(readFileSync(approvedPath(s), 'utf8'));
  j.version = 1;
  writeFileSync(approvedPath(s), JSON.stringify(j));
  assert.match(s.run(ASSEMBLE, '--approval', approvedPath(s), '--draft', draft(s, GOOD_MD), '--out', join(s.dir, 'a.md')).stderr, /not written by the v2 gate/);
});

test('assemble advises: stored evidence swapped after verify', () => {
  const s = sandbox({ paths: UI_PATHS });
  const ap = approvedUi(s);
  writeFileSync(JSON.parse(readFileSync(ap, 'utf8')).evidence[0].path, 'swapped');
  assert.match(s.run(ASSEMBLE, '--approval', ap, '--draft', draft(s, UI_MD(UI_IDS)), '--out', join(s.dir, 'a.md')).stderr, /changed or missing/);
});

function assembled(s) {
  const l = launchReviewer(s);
  assert.equal(verify(s, writeManifest(s, l)).status, 0);
  const out = join(s.dir, 'artifact.md');
  assert.equal(s.run(ASSEMBLE, '--approval', approvedPath(s), '--draft', draft(s, GOOD_MD), '--out', out).status, 0);
  return { ap: approvedPath(s), out };
}
const card = (s, ...extra) => s.run(NEEDS_YOU, '--item', '34', '--ask', 'Merge #323?', '--option', 'Merge', '--option', 'Send back', ...extra);

test('needs-you: valid approval + assembled artifact sets the card', () => {
  const s = sandbox();
  const { ap, out } = assembled(s);
  const r = card(s, '--file', out, '--approval', ap);
  assert.equal(r.status, 0, r.stderr);
  assert.match(s.callText(), /bot item set 34 --status needs-you/);
});

test('needs-you advises: no approval (the card is set anyway)', () => {
  const s = sandbox();
  const { out } = assembled(s);
  const r = card(s, '--file', out);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /would normally carry --approval/);
  assert.match(s.callText(), /bot item set 34 --status needs-you/);
});

test('needs-you advises: artifact edited after assembly', () => {
  const s = sandbox();
  const { ap, out } = assembled(s);
  appendFileSync(out, '\n![x](/x/other.png)\n');
  const r = card(s, '--file', out, '--approval', ap);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /changed after assembly/);
});

test('needs-you advises: hand-written artifact with copied block', () => {
  const s = sandbox();
  const { ap, out } = assembled(s);
  const hand = join(s.dir, 'hand.md');
  writeFileSync(hand, readFileSync(out));
  assert.match(card(s, '--file', hand, '--approval', ap).stderr, /not built by assemble/);
});

test('stale head: needs-you advises after the head moves (the PR is not shown merge-ready) and sets the card anyway', () => {
  const s = sandbox();
  const { ap, out } = assembled(s);
  s.setGh(HEAD2);
  const r = card(s, '--file', out, '--approval', ap);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /not shown merge-ready[\s\S]*stale approval/);
  assert.match(r.stderr, /card is put on the item anyway/);
  assert.match(s.callText(), /bot item set 34 --status needs-you/);
});

test('needs-you: --no-pr card for an item with no reviewed PR keeps the old behaviour', () => {
  const s = sandbox();
  const page = join(s.dir, 'page.md');
  writeFileSync(page, '# plan');
  assert.equal(s.run(NEEDS_YOU, '--item', '77', '--ask', 'Go?', '--no-pr', '--file', page).status, 0);
});

test('needs-you advises: --no-pr on an item whose PR is under review', () => {
  const s = sandbox();
  launchReviewer(s);
  const page = join(s.dir, 'page.md');
  writeFileSync(page, '# plan');
  const r = s.run(NEEDS_YOU, '--item', '34', '--ask', 'Merge?', '--no-pr', '--file', page);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /reviewed PR Braise-Lab\/nestle-vn#323/);
});

// ---------------- telemetry ----------------

function piSession(s, worktree, lines) {
  const d = join(s.dir, 'sessions', `--${worktree.replace(/^\//, '').replace(/\//g, '-')}--`);
  mkdirSync(d, { recursive: true });
  writeFileSync(join(d, '2026-11-27T15-00-00-000Z_x.jsonl'), lines.map((l) => JSON.stringify(l)).join('\n') + '\n');
}
const user = (t) => ({ type: 'message', message: { role: 'user', content: [{ type: 'text', text: t }] } });
const asst = (usage) => ({ type: 'message', message: { role: 'assistant', provider: 'claude-code', model: 'claude-opus-5-5', ...(usage ? { usage } : {}) } });
const REV = 'ctx_222222222222';

test('telemetry: turns and peak context from the dispatch slice of the Pi session only', () => {
  const s = sandbox();
  piSession(s, '/wt/rev', [
    user('earlier task --dispatch-id ctx_000000000000'), asst({ input: 1, cacheRead: 900000, cacheWrite: 0 }),
    user(`review task --dispatch-id ${REV}`), asst({ input: 10, cacheRead: 1000, cacheWrite: 500 }), asst({ input: 5, cacheRead: 3000, cacheWrite: 0 }),
    user('next task --dispatch-id ctx_333333333333'), asst({ input: 1, cacheRead: 800000, cacheWrite: 0 }),
  ]);
  const t = JSON.parse(s.gate('telemetry', '--dispatch', REV).stdout);
  assert.deepEqual([t.model, t.effort, t.turns, t.peakContextTokens], ['claude-code/claude-opus-5-5', 'medium', 2, 3005]);
});

test('telemetry: unavailable when no session names the dispatch; --record appends', () => {
  const s = sandbox();
  const t = JSON.parse(s.gate('telemetry', '--dispatch', REV, '--record').stdout);
  assert.equal(t.turns, 'unavailable');
  assert.ok(existsSync(join(s.state, 'worker-telemetry.jsonl')));
});

test('telemetry: peak context unavailable when some usage is missing', () => {
  const s = sandbox();
  piSession(s, '/wt/rev', [user(`--dispatch-id ${REV}`), asst({ input: 1, cacheRead: 2, cacheWrite: 3 }), asst(null)]);
  const t = JSON.parse(s.gate('telemetry', '--dispatch', REV).stdout);
  assert.equal(t.turns, 2);
  assert.equal(t.peakContextTokens, 'unavailable');
});

// ---------------- state directory trust boundary ----------------

test('privileged commands warn about a state directory inside a skill folder and go on', () => {
  const s = sandbox();
  const bad = join(s.dir, '.agents', 'skills', 'god-review-gates', 'state');
  const env = { ...s.env, GOD_STATE_DIR: bad };
  for (const [bin, cmd] of [[QUEUE, 'status'], [GATE, 'rounds']]) {
    const r = spawnSync('node', [bin, cmd], { env, encoding: 'utf8' });
    assert.equal(r.status, 0, cmd + r.stderr);
    assert.match(r.stderr, /ADVISORY[\s\S]*inside a shared skill directory/);
  }
});

test('state directory comes from GOD_GATES_CONFIG when GOD_STATE_DIR is unset', () => {
  const s = sandbox();
  const cfg = join(s.dir, 'config.json');
  const st = join(s.dir, 'cfg-state');
  writeFileSync(cfg, JSON.stringify({ stateDir: st }));
  const env = { ...s.env, GOD_GATES_CONFIG: cfg };
  delete env.GOD_STATE_DIR;
  const r = spawnSync('node', [QUEUE, 'enqueue', '--item', '5', '--spec-file', s.brief()], { env, encoding: 'utf8' });
  assert.equal(r.status, 0, r.stderr);
  assert.ok(existsSync(join(st, 'spawn-log.json')));
});
