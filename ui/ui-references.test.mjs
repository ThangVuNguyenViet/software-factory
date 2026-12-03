// ui-references.mjs (run as bin/ship ui-references): a PR that touches ship.json ui.globs fails unless it commits a references.json and cites each url in its description.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { research } from './fixtures.mjs';

const CHECK = join(dirname(fileURLToPath(import.meta.url)), 'ui-references.mjs');

function repo(ui = { globs: ['apps/*/src/**/*.{tsx,css}'] }) {
  const dir = mkdtempSync(join(tmpdir(), 'ui-references-'));
  const git = (...words) => execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'core.hooksPath=/dev/null', ...words], { cwd: dir });
  git('init', '-q', '-b', 'main');
  writeFileSync(join(dir, 'ship.json'), JSON.stringify({ steps: [], ui }));
  git('add', '.');
  git('commit', '-q', '-m', 'base');
  git('branch', 'base');
  const put = (path, text = 'x') => { mkdirSync(dirname(join(dir, path)), { recursive: true }); writeFileSync(join(dir, path), text); };
  const commit = () => { git('add', '-A'); git('commit', '-q', '-m', 'change'); };
  const run = (body) => {
    const bodyFile = join(dir, '..', `${Math.random()}.md`);
    if (body !== undefined) writeFileSync(bodyFile, body);
    return spawnSync(process.execPath, [CHECK, '--base', 'base', ...(body === undefined ? [] : ['--body', bodyFile])], {
      cwd: dir, encoding: 'utf8', env: { ...process.env, GITHUB_EVENT_PATH: '', GH: '/nonexistent' },
    });
  };
  return { dir, put, commit, run, git: (...w) => git(...w) };
}

const CITED = 'References: https://example0.com/ https://example1.com/ https://example2.com/';

test('REPLAY: a landing-page PR with no references fails, naming the procedure', () => {
  const r = repo();
  r.put('apps/landing/src/Hero.tsx', 'export const Hero = () => null');
  r.commit();
  const result = r.run('Adds the landing page hero.');
  assert.equal(result.status, 0); // advisory since 2026-12-03 (owner): a warning, never a failure
  assert.match(result.stderr, /warning \(advisory/u);
  assert.match(result.stderr, /big UI change \(it adds the UI file apps\/landing\/src\/Hero\.tsx\)/u);
  assert.match(result.stderr, /No references\.json under docs\/research\/ui\//u);
  assert.match(result.stderr, /procedures\/ui-research/u);
});

test('with three committed references cited in the description it passes', () => {
  const r = repo();
  r.put('apps/landing/src/Hero.tsx');
  research(join(r.dir, 'docs/research/ui/landing'));
  r.commit();
  const result = r.run(CITED);
  assert.equal(result.status, 0, result.stderr);
  assert.doesNotMatch(result.stderr, /warning/u);
  assert.match(result.stdout, /3 studied references, each cited/u);
});

test('a reference the description does not cite fails', () => {
  const r = repo();
  r.put('apps/landing/src/Hero.tsx');
  research(join(r.dir, 'docs/research/ui/landing'));
  r.commit();
  const result = r.run('References: https://example0.com/');
  assert.equal(result.status, 0); // advisory since 2026-12-03 (owner): a warning, never a failure
  assert.match(result.stderr, /warning \(advisory/u);
  assert.match(result.stderr, /does not cite: https:\/\/example1\.com\/, https:\/\/example2\.com\//u);
});

test('too few or incomplete references fail', () => {
  const r = repo();
  r.put('apps/landing/src/Hero.tsx');
  research(join(r.dir, 'docs/research/ui/landing'), 2);
  r.commit();
  assert.match(r.run(CITED).stderr, /2 complete reference\(s\); at least 3/u);
});

test('before a PR exists the file is checked and the description is not', () => {
  const r = repo();
  r.put('apps/landing/src/Hero.tsx');
  research(join(r.dir, 'docs/research/ui/landing'));
  r.commit();
  const result = r.run(undefined);
  assert.equal(result.status, 0, result.stderr);
  assert.doesNotMatch(result.stderr, /warning/u);
  assert.match(result.stdout, /no PR yet/u);
});

test('screenshots must be committed, not only on this disk', () => {
  const r = repo();
  r.put('apps/landing/src/Hero.tsx');
  research(join(r.dir, 'docs/research/ui/landing'));
  writeFileSync(join(r.dir, '.gitignore'), 'shots/\n');
  r.commit();
  const result = r.run(CITED);
  assert.equal(result.status, 0); // advisory since 2026-12-03 (owner): a warning, never a failure
  assert.match(result.stderr, /warning \(advisory/u);
  assert.match(result.stderr, /screenshots not committed: shots\/0\.png/u);
});

test('non-UI changes, tests and projects without ui.globs pass', () => {
  const r = repo();
  r.put('apps/landing/src/api.ts');
  r.put('apps/landing/src/Hero.test.tsx');
  r.commit();
  assert.doesNotMatch(r.run('').stderr, /warning/u);
  const none = repo({});
  none.put('apps/landing/src/Hero.tsx');
  none.commit();
  assert.match(none.run('').stdout, /no ui\.globs/u);
});

test('ship.json ui.research moves the folder', () => {
  const r = repo({ globs: ['web/**/*.css'], research: 'design/refs' });
  r.put('web/site.css');
  research(join(r.dir, 'design/refs'));
  r.commit();
  assert.doesNotMatch(r.run(CITED).stderr, /warning/u);
});

// Owner, 2026-11-26: research and references are for BIG UI work only; big is code (ship.json ui.big), never a judgement.
const lines = (n) => Array.from({ length: n }, (_, i) => `line ${i}`).join('\n');

function withExisting(ui, files) {
  const r = repo(ui);
  for (const [path, text] of Object.entries(files)) r.put(path, text);
  r.commit();
  r.git('branch', '-f', 'base');
  return r;
}

test('a small edit (1 existing UI file, 20 lines) passes with no references', () => {
  const r = withExisting(undefined, { 'apps/landing/src/Hero.tsx': 'a\n' });
  r.put('apps/landing/src/Hero.tsx', lines(20));
  r.commit();
  const result = r.run('Tweaks the hero.');
  assert.equal(result.status, 0, result.stderr);
  assert.doesNotMatch(result.stderr, /warning/u);
  assert.match(result.stdout, /small UI change/u);
});

test('a new UI file fails without references', () => {
  const r = repo();
  r.put('apps/landing/src/New.tsx', 'x');
  r.commit();
  const result = r.run('Adds a screen.');
  assert.equal(result.status, 0); // advisory since 2026-12-03 (owner): a warning, never a failure
  assert.match(result.stderr, /warning \(advisory/u);
  assert.match(result.stderr, /adds the UI file apps\/landing\/src\/New\.tsx/u);
});

test('4 changed UI files fail, 3 pass', () => {
  const files = Object.fromEntries([1, 2, 3, 4].map((i) => [`apps/landing/src/F${i}.tsx`, 'a']));
  const r = withExisting(undefined, files);
  for (const i of [1, 2, 3]) r.put(`apps/landing/src/F${i}.tsx`, 'b');
  r.commit();
  assert.doesNotMatch(r.run('x').stderr, /warning/u);
  r.put('apps/landing/src/F4.tsx', 'b');
  r.commit();
  const result = r.run('x');
  assert.equal(result.status, 0); // advisory since 2026-12-03 (owner): a warning, never a failure
  assert.match(result.stderr, /warning \(advisory/u);
  assert.match(result.stderr, /changes 4 UI files/u);
});

test('150 changed lines fail, 149 pass', () => {
  const r = withExisting(undefined, { 'apps/landing/src/Hero.tsx': 'a' });
  r.put('apps/landing/src/Hero.tsx', lines(148));
  r.commit();
  assert.doesNotMatch(r.run('x').stderr, /warning/u, 'one deleted and 148 added lines are 149');
  r.put('apps/landing/src/Hero.tsx', lines(149));
  r.commit();
  const result = r.run('x');
  assert.equal(result.status, 0); // advisory since 2026-12-03 (owner): a warning, never a failure
  assert.match(result.stderr, /warning \(advisory/u);
  assert.match(result.stderr, /changes 150 lines/u);
});

test('the thresholds are read from ship.json ui.big', () => {
  const ui = { globs: ['apps/*/src/**/*.{tsx,css}'], big: { newFiles: false, files: 2, lines: 10 } };
  const r = withExisting(ui, { 'apps/landing/src/A.tsx': 'a', 'apps/landing/src/B.tsx': 'a' });
  r.put('apps/landing/src/New.tsx', 'x');
  r.commit();
  assert.doesNotMatch(r.run('x').stderr, /warning/u, 'newFiles false: a new file alone is small');
  r.put('apps/landing/src/A.tsx', 'b');
  r.commit();
  assert.match(r.run('x').stderr, /warning \(advisory/u, 'two UI files meet files: 2');
});
