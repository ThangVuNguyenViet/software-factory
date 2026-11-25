import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { guardWorkerCall } from './worker-gate.mjs';
import { RESEARCH_PROCEDURE, referenceProblems } from './references.mjs';
import { commandBlockReason } from './policy.mjs';
import { research } from './fixtures.mjs';

/** A repository with ship.json ui.globs, and an AO data folder with this session's artifact folder. */
function world({ globs = ['apps/*/src/screens/**', 'landing/**/*.{html,tsx,css}'] } = {}) {
  const base = mkdtempSync(join(tmpdir(), 'worker-gate-'));
  const repo = join(base, 'repo');
  mkdirSync(join(repo, '.git'), { recursive: true });
  writeFileSync(join(repo, 'ship.json'), JSON.stringify({ steps: [], ui: { globs } }));
  const env = { AO_SESSION_ID: 'hackathon-138', AO_DATA_DIR: join(base, 'ao') };
  const artifacts = join(base, 'ao', 'artifacts', 'hackathon-138');
  mkdirSync(artifacts, { recursive: true });
  return { repo, artifacts, guard: (event) => guardWorkerCall(event, { cwd: repo, env }) };
}

const write = (path) => ({ toolName: 'write', input: { path, content: '<html></html>' } });
const bash = (command) => ({ toolName: 'bash', input: { command } });

test('REPLAY hackathon-138: its first deliverable, a landing page in the artifact folder with no research, is blocked when written', () => {
  const { artifacts, guard } = world();
  const page = join(artifacts, 'carehub-landing-research.html');
  const blocked = guard(write(page));
  assert.equal(blocked?.block, true);
  assert.match(blocked.reason, /carehub-landing-research\.html is a UI page in the session artifact folder/u);
  assert.match(blocked.reason, /research\/<topic>\/references\.json does not exist/u);
  assert.match(blocked.reason, /at least 3 real products/u);
  assert.ok(blocked.reason.includes(RESEARCH_PROCEDURE), 'names the procedure to run');
  // Built by a script and redirected, or copied in: blocked too.
  for (const command of [`python3 /tmp/lp138/build.py > ${page}`, `cp /tmp/lp138/out.html ${artifacts}/carehub-landing-en.html`]) {
    assert.equal(guard(bash(command))?.block, true, command);
  }
});

test('REPLAY hackathon-138: the same landing page written in the app directory (ship.json ui.globs) is still blocked', () => {
  const { guard } = world();
  const blocked = guard(write('landing/carehub/index.html'));
  assert.equal(blocked?.block, true);
  assert.match(blocked.reason, /landing\/carehub\/index\.html is a UI file \(ship\.json ui\.globs: landing/u);
  // A marker does not exempt product UI: only pages in the session artifact folder can be owner-reading pages.
  const marked = { toolName: 'write', input: { path: 'landing/carehub/index.html', content: '<meta name="explainer" content="x">' } };
  assert.equal(guard(marked)?.block, true);
  assert.equal(guard(bash('cat /tmp/lp138/out.html > landing/carehub/index.html'))?.block, true);
});

test('viewing a built file is never gated: ao preview, ao render, ao artifact add, ao report --artifact need no references.json', () => {
  const { repo, artifacts, guard } = world();
  const page = join(artifacts, 'carehub-landing-en.html');
  writeFileSync(page, '<html><body>landing</body></html>');
  for (const command of [
    `ao preview ${page}`, `ao preview ${page} 2>&1 | tail -3`, `ao render ${page}`, `ao render --check ${page}`,
    `ao artifact add ${page}`, `ao report --checkpoint --artifact ${page} --note landing`, `ao report --done --artifact=${page} --note x`,
    `ao preview ${join(repo, 'landing/index.html')}`,
  ]) assert.equal(guard(bash(command)), undefined, command);
});

test('REPLAY nestle-vn-11 and nestle-vn-12: an explainer or walkthrough in the artifact folder with no references.json passes', () => {
  const { artifacts, guard } = world();
  // The exact commands the gate refused on 2026-11-12.
  const explainer = join(artifacts, 'sales-1-explainer.html');
  const walkthrough = join(artifacts, 'sales-1-walkthrough', 'walkthrough.html');
  assert.equal(guard(bash(`ao preview ${explainer} 2>&1 | tail -3; ao report --done --note "fixed" --artifact ${explainer}`)), undefined);
  assert.equal(guard(bash(`ao report --done --artifact ${walkthrough} --note "Walkthrough done"`)), undefined);
  // Writing them is exempt by file name (ship.json ui.explainers adds patterns) ...
  for (const path of [explainer, walkthrough, join(artifacts, 'weekly-report.html')]) assert.equal(guard(write(path)), undefined, path);
  // ... or by the page marker, whatever the name.
  for (const head of ['<meta name="review-page" content="owner review">', '<meta name="explainer" content="owner reading">', '<style data-review-shared>\n:root{}</style>']) {
    assert.equal(guard({ toolName: 'write', input: { path: join(artifacts, 'sales-1.html'), content: `<!doctype html>${head}<main></main>` } }), undefined, head);
  }
  // An edit reads the page on disk; a cp reads its source.
  const marked = join(artifacts, 'brief.html');
  writeFileSync(marked, '<meta name="explainer" content="owner reading"><p>x</p>');
  assert.equal(guard({ toolName: 'edit', input: { path: marked } }), undefined);
  assert.equal(guard(bash(`cp ${marked} ${artifacts}/brief-v2.html`)), undefined);
  assert.equal(guard(write(join(artifacts, 'sales-1.html')))?.block, true, 'an unmarked, unnamed page is still UI');
});

test('ship.json ui.explainers adds owner-reading file names', () => {
  const base = world();
  writeFileSync(join(base.repo, 'ship.json'), JSON.stringify({ steps: [], ui: { globs: [], explainers: ['briefs/**/*.html'] } }));
  assert.equal(base.guard(write(join(base.artifacts, 'briefs', 'sales-1.html'))), undefined);
  assert.equal(base.guard(write(join(base.artifacts, 'sales-1.html')))?.block, true);
});

test('generated review and explainer pages carry the marker', async () => {
  const { hasPageMarker } = await import('./references.mjs');
  const { build } = await import('../../review/review-page.mjs');
  const { renderPage } = await import('../../explainer/render-explainer.mjs');
  const { readFileSync } = await import('node:fs');
  const page = build({ title: 'T', body: '<p>x</p>' });
  assert.match(page, /<meta name="review-page"/u);
  const explainer = renderPage(JSON.parse(readFileSync(new URL('../../explainer/examples/sc-4.json', import.meta.url), 'utf8')));
  assert.match(explainer, /<meta name="explainer"/u);
  assert.ok(hasPageMarker(page) && hasPageMarker(explainer));
  assert.equal(hasPageMarker('<html><style>:root{}</style></html>'), false);
});

test('with three studied references the same page is allowed', () => {
  const { artifacts, guard } = world();
  research(join(artifacts, 'research', 'landing'));
  assert.equal(guard(write(join(artifacts, 'carehub-landing-en.html'))), undefined);
  assert.equal(guard(bash(`python3 build.py > ${artifacts}/carehub-landing-en.html`)), undefined);
});

test('ship.json ui.globs gate repository files; other files stay free', () => {
  const { repo, artifacts, guard } = world();
  assert.equal(guard(write('apps/web/src/screens/home.tsx'))?.block, true);
  assert.match(guard({ toolName: 'edit', input: { path: join(repo, 'landing/index.html') } }).reason, /ship\.json ui\.globs: landing/u);
  for (const path of ['apps/web/src/api/client.ts', 'README.md', 'landing/notes.md', 'apps/web/src/screens/home.test.tsx']) assert.equal(guard(write(path)), undefined, path);
  for (const path of ['review.html', 'ship-review.html', 'notes.md', 'research/landing/page.html']) assert.equal(guard(write(join(artifacts, path))), undefined, path);
  research(join(artifacts, 'research'));
  assert.equal(guard(write('apps/web/src/screens/home.tsx')), undefined);
});

test('a project without ui.globs gates only session artifact pages', () => {
  const { artifacts, guard } = world({ globs: [] });
  assert.equal(guard(write('apps/web/src/screens/home.tsx')), undefined);
  assert.equal(guard(write(join(artifacts, 'page.html')))?.block, true);
});

test('references need a url, a screenshot that exists, one-line takeaway and avoid, at least three', () => {
  const { artifacts } = world();
  const at = (name) => join(artifacts, 'research', name);
  assert.match(referenceProblems(research(at('two'), 2))[0], /2 complete reference\(s\); at least 3/u);
  assert.match(referenceProblems(research(at('nourl'), 3, { url: 'example.com' })).join(), /source url/u);
  assert.match(referenceProblems(research(at('noshot'), 3, { screenshot: 'shots/missing.png' })).join(), /screenshot file that exists/u);
  assert.match(referenceProblems(research(at('noavoid'), 3, { avoid: '' })).join(), /one-line "avoid"/u);
  assert.match(referenceProblems(research(at('twolines'), 3, { takeaway: 'a\nb' })).join(), /one-line "takeaway"/u);
  assert.deepEqual(referenceProblems(research(at('good'), 3)), []);
});

test('an incomplete references.json is named in the block reason', () => {
  const { artifacts, guard } = world();
  research(join(artifacts, 'research', 'landing'), 1);
  assert.match(guard(write(join(artifacts, 'page.html'))).reason, /1 complete reference\(s\); at least 3/u);
});

test('workers never merge and never force push without a pinned lease', () => {
  const { guard } = world();
  for (const command of [
    'gh pr merge 12 --squash', 'ao pr merge 12 --url x', 'git push origin HEAD:main', 'git push origin feature:refs/heads/master',
    'gh api -X PUT repos/o/r/pulls/12/merge', 'git push --force origin feature', 'git push -f', 'git push origin +feature',
    'git push --force-with-lease origin feature', 'git push --force-with-lease=feature origin feature', 'git -C . push -f origin x',
    'git fetch && git push --force origin x',
  ]) assert.equal(guard(bash(command))?.block, true, command);
  for (const command of [
    'git push origin ao/x/root', 'git push -u origin HEAD', 'git push --force-with-lease=ao/x:0123abcd origin ao/x',
    'gh pr view 12', 'gh pr create --title t --body b', 'npm test',
  ]) assert.equal(guard(bash(command)), undefined, command);
});

// libexec/ship_review.py starts the one review; this gate refuses a second one.
test('one code review per head: no --rerun and no second reviewer agent (W12)', () => {
  const { guard } = world();
  for (const command of [
    'ao review trigger --rerun', 'ao review trigger --pr https://github.com/o/r/pull/7 --rerun 2>&1 | tail -1',
    'ao review trigger software-factory-24 --pr u --harness claude-code', 'ao review restart --agent=codex', 'ao review execute --rerun',
  ]) assert.match(guard(bash(command))?.reason ?? '', /One code review per head \(owner rule W12\)/, command);
  for (const command of ['ao review ls --json', 'ao review trigger --pr https://github.com/o/r/pull/7 --effort medium', 'ao review cancel']) {
    assert.equal(guard(bash(command)), undefined, command);
  }
});

test('workers use no nested subagents; bash_job is never blocked', () => {
  const { guard } = world();
  for (const toolName of ['task', 'Task', 'subagent', 'Agent']) assert.match(guard({ toolName, input: {} }).reason, /owner rule W1/u);
  assert.equal(guard({ toolName: 'bash_job', input: { action: 'wait' } }), undefined);
});

test('nested codemode calls are gated the same way', () => {
  const { artifacts, guard } = world();
  assert.equal(guard({ ...write(join(artifacts, 'x.html')), parentToolCallId: 'outer' })?.block, true);
});

test('orchestrator: ao spawn --mode tui is refused (owner rule O7)', () => {
  assert.match(commandBlockReason('ao spawn --mode tui --name x --prompt y'), /owner rule O7/u);
  assert.match(commandBlockReason('ao spawn --mode=tui --name x'), /owner rule O7/u);
  assert.equal(commandBlockReason('ao spawn --mode chat --name x --prompt y'), undefined);
  assert.equal(commandBlockReason('ao spawn --name x --prompt "build the tui screen"'), undefined);
});

test('the glob fallback for older Node agrees with path.matchesGlob', async () => {
  const path = await import('node:path');
  const { globMatch } = await import('./references.mjs');
  const cases = [
    ['apps/web/src/screens/home.tsx', 'apps/*/src/screens/**'], ['apps/web/src/screens/a/b.tsx', 'apps/*/src/screens/**'],
    ['apps/web/src/api.ts', 'apps/*/src/screens/**'], ['landing/index.html', 'landing/**/*.{html,tsx,css}'],
    ['landing/x/y.css', 'landing/**/*.{html,tsx,css}'], ['landing/notes.md', 'landing/**/*.{html,tsx,css}'],
    ['review.html', 'review*.html'], ['a/review.html', '**/review*.html'], ['web/site.css', 'web/**/*.css'], ['a.b.html', 'a.b.html'], ['axb.html', 'a.b.html'],
  ];
  assert.deepEqual(cases.map(([file, glob]) => globMatch(file, glob, null)), cases.map(([file, glob]) => path.matchesGlob(file, glob)));
});

test('--force-if-includes is harmless beside a pinned lease and refused alone', () => {
  const { guard } = world();
  assert.equal(guard(bash('git push --force-with-lease=ao/x:0123abcd --force-if-includes origin ao/x')), undefined);
  assert.equal(guard(bash('git push --force-if-includes origin ao/x'))?.block, true);
});

test('W11: a report that calls Actions billing or hosted CI a blocker is refused; a report of CI not run is not', () => {
  const { guard } = world();
  for (const command of [
    'ao report --stuck --note "GitHub Actions billing is blocking the PR"',
    'ao report --needs-input --note "CI is red: recent account payments have failed"',
    'ao report --checkpoint --note "Blocked: spending limit on Actions, cannot merge"',
    'ao report "blocker: hosted CI failed on billing"',
  ]) {
    const answer = guard(bash(command));
    assert.equal(answer?.block, true, command);
    assert.match(answer.reason, /W11/u);
    assert.match(answer.reason, /CI not run/u);
  }
  for (const command of [
    'ao report --checkpoint --note "Local gate passed on 7875ed3; CI not run"',
    'ao report --done --note "PR 140 ready; local receipt signed"',
    'ao report --stuck --note "the gate fails: test_pr_ready, 2 failures"',
  ]) assert.equal(guard(bash(command)), undefined, command);
});

test('a small edit of an existing UI file goes through without research; a new UI file is big and is blocked (owner, 2026-11-26)', () => {
  const { repo, guard } = world();
  mkdirSync(join(repo, 'landing', 'carehub'), { recursive: true });
  writeFileSync(join(repo, 'landing', 'carehub', 'index.html'), '<html></html>');
  assert.equal(guard(write('landing/carehub/index.html')), undefined);
  assert.equal(guard(write('landing/carehub/new.html'))?.block, true);
});
