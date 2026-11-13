import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { afterEach, beforeEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { choose, PUBLISHERS, publishWith } from './publishers/index.mjs';
import { factsBlock, stamped } from './stamp.mjs';

const script = fileURLToPath(new URL('./publish.mjs', import.meta.url));
// This test's own harness must not choose for it.
const { AO_SESSION_ID, CLAUDECODE, SHIP_PUBLISHER, AO_ARTIFACT_DIR, SHIP_AO, PI_SESSION_ID, ...cleanEnv } = process.env;
let work;
let page;

/** A fake `ao` on PATH that logs each call to calls.log and exits with `exit`. */
function fakeAo(exit = 0) {
  const bin = join(work, 'bin');
  mkdirSync(bin, { recursive: true });
  writeFileSync(join(bin, 'ao'), `#!/bin/sh\nprintf '%s\\n' "$*" >> "${join(work, 'calls.log')}"\n${exit ? 'echo "ao: refused" >&2\n' : ''}exit ${exit}\n`);
  chmodSync(join(bin, 'ao'), 0o755);
  return { ...cleanEnv, PATH: `${bin}:${process.env.PATH}`, AO_SESSION_ID: 'acme-4', AO_DATA_DIR: join(work, 'ao-data') };
}
const calls = () => (existsSync(join(work, 'calls.log')) ? readFileSync(join(work, 'calls.log'), 'utf8').trim().split('\n') : []);
/** `node ship/publish.mjs --page FILE --publish-only`, run outside any checkout so no ship.json chooses. */
const publishOnly = (env, file = page) => spawnSync(process.execPath, [script, '--page', file, '--publish-only'], { cwd: work, encoding: 'utf8', env });

beforeEach(() => {
  work = mkdtempSync(join(tmpdir(), 'ship-publishers-'));
  const report = join(work, 'report/ship-feature');
  mkdirSync(join(report, 'pairs'), { recursive: true });
  writeFileSync(join(report, 'pairs/home-before.png'), 'before');
  writeFileSync(join(report, 'pairs/home-after.png'), 'after');
  page = join(report, 'page.html');
  writeFileSync(page, '<img src="pairs/home-before.png"><img src=\'pairs/home-after.png\'><a href="https://github.com/o/r/pull/1">PR</a><a href="../elsewhere.html">x</a><script src="https://cdn.example/m.js"></script>');
});
afterEach(() => rmSync(work, { recursive: true, force: true }));

test('the chooser recognises each harness by its own environment: ao, Claude Code, Pi, else local; ao still wins inside its session', () => {
  const name = (env, requested) => choose(env, requested).name;
  assert.equal(name({ AO_SESSION_ID: 'acme-4' }), 'ao');
  assert.equal(name({}), 'local');
  assert.equal(name({ CLAUDECODE: '1' }), 'claude-artifact', 'a Claude Code session publishes through its own tool, not by hand');
  assert.equal(name({ PI_SESSION_ID: 'p-1' }), 'pi');
  assert.equal(name({ CLAUDECODE: '1' }, 'local'), 'local', 'a project may ask for local');
  assert.equal(name({ CLAUDECODE: '1' }, 'claude-artifact'), 'claude-artifact');
  assert.equal(name({ SHIP_PUBLISHER: 'claude-artifact', CLAUDECODE: '1' }), 'claude-artifact', 'SHIP_PUBLISHER asks too');
  assert.equal(name({ AO_SESSION_ID: 'acme-4', CLAUDECODE: '1' }, 'claude-artifact'), 'ao', 'ao beats claude-artifact');
  assert.equal(name({ AO_SESSION_ID: 'acme-4' }, 'local'), 'local', 'a project may ask for local');
  assert.equal(PUBLISHERS.at(-1).name, 'local', 'local is the last fallback');
});

test('a later publisher joins the chooser with no change to its callers', () => {
  const later = { name: 'later', applies: (env) => env.LATER === '1', publish: ({ page: where }) => ({ done: true, where: `later:${where}` }) };
  const all = [PUBLISHERS[0], later, ...PUBLISHERS.slice(1)];
  const { publisher, result } = publishWith({ page, env: { LATER: '1' }, all, warn: () => {} });
  assert.equal(publisher, 'later');
  assert.deepEqual(result, { done: true, where: `later:${page}` });
});

test('ao copies the page and the images it links into the session artifact folder with working links, and registers it with ao artifact add', () => {
  const run = publishOnly(fakeAo());
  assert.equal(run.status, 0, run.stderr);
  const where = join(work, 'ao-data/artifacts/acme-4/ship-review/ship-feature/page.html');
  assert.deepEqual(JSON.parse(run.stdout), { done: true, where });
  const copied = readFileSync(where, 'utf8');
  assert.equal(copied, readFileSync(page, 'utf8'));
  const links = [...copied.matchAll(/src=["'](pairs\/[^"']+)["']/g)].map((match) => match[1]);
  assert.deepEqual(links, ['pairs/home-before.png', 'pairs/home-after.png']);
  for (const link of links) assert.equal(readFileSync(join(dirname(where), link), 'utf8'), readFileSync(join(dirname(page), link), 'utf8'), link);
  assert.ok(!existsSync(join(work, 'ao-data/artifacts/acme-4/ship-review/elsewhere.html')), 'nothing outside the page folder is copied');
  assert.deepEqual(calls(), [`artifact add ${where}`, `report --checkpoint --artifact ${where} --note Review page: ${where}`]);
});

test('the return shapes are exact for each publisher, with the Claude tool mocked', () => {
  const images = join(dirname(page), 'pairs');
  const files = { 'pairs/home-before.png': join(images, 'home-before.png'), 'pairs/home-after.png': join(images, 'home-after.png') };
  const quiet = { warn: () => {} };
  assert.deepEqual(publishWith({ page, env: cleanEnv, ...quiet }).result, { done: true, where: page });
  assert.deepEqual(publishWith({ page: join(work, 'gone.html'), env: cleanEnv, ...quiet }).result, { done: false, tool: null, files: {}, capabilities: {} });
  const claude = publishWith({ page, env: { ...cleanEnv, CLAUDECODE: '1' }, requested: 'claude-artifact', ...quiet });
  assert.equal(claude.publisher, 'claude-artifact');
  assert.deepEqual(claude.result, { done: false, tool: 'Artifact', file_path: page, files, capabilities: {} });
  const pi = publishWith({ page, env: { ...cleanEnv, PI_SESSION_ID: 'p-1' }, ...quiet });
  assert.equal(pi.publisher, 'pi');
  assert.deepEqual(pi.result, { done: true, where: page, link: `file://${page}` });
  assert.match(claude.reported, /call the Artifact tool with file_path .*page\.html/);
  const ran = [];
  const ao = publishWith({ page, env: { ...cleanEnv, AO_SESSION_ID: 'acme-4', AO_ARTIFACT_DIR: join(work, 'artifacts') }, run: (...args) => ran.push(args), ...quiet });
  assert.deepEqual(ao.result, { done: true, where: join(work, 'artifacts/ship-review/ship-feature/page.html') });
  assert.equal(ran[0][0], 'ao');
});

test('a failed publish does not fail the run: ao refused, or the Claude tool missing, leaves the page where it was built', () => {
  const refused = publishOnly(fakeAo(1));
  assert.equal(refused.status, 0, refused.stderr);
  assert.deepEqual(JSON.parse(refused.stdout), { done: true, where: page });
  assert.match(refused.stderr, /ao could not publish the page \(.*\); the next publisher takes it/);

  const missing = publishOnly({ ...cleanEnv, SHIP_PUBLISHER: 'claude-artifact' });
  assert.equal(missing.status, 0, missing.stderr);
  assert.deepEqual(JSON.parse(missing.stdout), { done: true, where: page });
  assert.match(missing.stderr, /claude-artifact could not publish the page \(Claude Code's Artifact tool is not available here/);
});

test('a full publish whose ao call fails still edits the PR, posts the status and exits 0', () => {
  const commit = 'd5e9beb061ae109f1c49cef51f7ca44c83a074de';
  const root = join(work, 'repo');
  mkdirSync(join(root, 'report'), { recursive: true });
  const git = (...args) => execFileSync('git', args, { cwd: root, encoding: 'utf8' });
  git('init', '-q', '-b', 'main');
  git('remote', 'add', 'origin', 'git@github.com:acme/widgets.git');
  writeFileSync(join(root, 'report/request.json'), JSON.stringify({ pr: 7, commit }));
  writeFileSync(join(work, 'key'), 'k'.repeat(64));
  const merge = `http://127.0.0.1:1/merge?repo=acme%2Fwidgets&pr=7&sha=${commit}`;
  writeFileSync(join(root, 'page.html'), stamped('<html><head></head><body><h1>Review</h1></body></html>',
    factsBlock({ commit, prUrl: 'https://github.com/acme/widgets/pull/7', merge, gate: { ok: true, commit } }), commit, 'k'.repeat(64)));
  // Answers both the old and the REST shape of a PR, so this test holds across either GitHub call.
  writeFileSync(join(root, 'gh'), `#!/bin/sh\necho "$@" >> "${join(root, 'gh.log')}"\necho '{"body":"","headRefOid":"${commit}","head":{"sha":"${commit}"},"state":"OPEN"}'\n`);
  chmodSync(join(root, 'gh'), 0o755);
  const env = { ...fakeAo(1), SHIP_GH: join(root, 'gh'), SHIP_PAGE_KEY: join(work, 'key') };
  const run = spawnSync(process.execPath, [script, '--report', join(root, 'report'), '--page', join(root, 'page.html')], { cwd: root, encoding: 'utf8', env });
  assert.equal(run.status, 0, run.stderr);
  const out = JSON.parse(run.stdout);
  assert.equal(out.status, 'success');
  assert.match(out.reported, /^not reported: ao failed/);
  assert.match(readFileSync(join(root, 'gh.log'), 'utf8'), /statuses\//);
});
