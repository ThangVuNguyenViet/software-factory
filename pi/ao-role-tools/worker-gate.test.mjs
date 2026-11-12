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

test('REPLAY hackathon-138: its first deliverable, a landing page in the artifact folder with no research, is blocked', () => {
  const { artifacts, guard } = world();
  const page = join(artifacts, 'carehub-landing-research.html');
  const blocked = guard(write(page));
  assert.equal(blocked?.block, true);
  assert.match(blocked.reason, /carehub-landing-research\.html is a UI page in the session artifact folder/u);
  assert.match(blocked.reason, /research\/<topic>\/references\.json does not exist/u);
  assert.ok(blocked.reason.includes(RESEARCH_PROCEDURE), 'names the procedure to run');
  // Built by a script and redirected, copied in, or registered as an artifact: blocked too.
  for (const command of [`python3 /tmp/lp138/build.py > ${page}`, `cp /tmp/lp138/out.html ${artifacts}/carehub-landing-en.html`,
    `ao artifact add ${page}`, `ao report --checkpoint --artifact ${page} --note landing`]) {
    assert.equal(guard(bash(command))?.block, true, command);
  }
});

test('with three studied references the same page is allowed', () => {
  const { artifacts, guard } = world();
  research(join(artifacts, 'research', 'landing'));
  assert.equal(guard(write(join(artifacts, 'carehub-landing-en.html'))), undefined);
  assert.equal(guard(bash(`ao artifact add ${artifacts}/carehub-landing-en.html`)), undefined);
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

test('workers use no nested subagents; bash_job is never blocked', () => {
  const { guard } = world();
  for (const toolName of ['task', 'Task', 'subagent', 'Agent']) assert.match(guard({ toolName, input: {} }).reason, /owner rule W1/u);
  assert.equal(guard({ toolName: 'bash_job', input: { action: 'wait' } }), undefined);
});

test('nested codemode calls are gated the same way', () => {
  const { artifacts, guard } = world();
  assert.equal(guard({ ...write(join(artifacts, 'x.html')), parentToolCallId: 'outer' })?.block, true);
});

test('orchestrator: ao spawn --mode tui is refused (owner rule O6)', () => {
  assert.match(commandBlockReason('ao spawn --mode tui --name x --prompt y'), /owner rule O6/u);
  assert.match(commandBlockReason('ao spawn --mode=tui --name x'), /owner rule O6/u);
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
