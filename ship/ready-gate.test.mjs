import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { ghCall } from './github.mjs';
import { receiptFile, receiptProblem, signature } from './receipt.mjs';
import { askPrReady, draftComment, enforcing, readyVerdict, warnComment } from './ready-gate.mjs';

const script = fileURLToPath(new URL('./ready-gate.mjs', import.meta.url));
const head = `2dea83aa1${'0'.repeat(31)}`;
const context = 'ship/reviewed';
const status = (state, name = context) => ({ context: name, state });
const clean = () => ({ ok: true, reason: 'CLEAN' });
const verdict = (overrides) => readyVerdict({ draft: false, head, statuses: [], context, mergeable: clean, ...overrides });

test('enforcement is off unless SHIP_REVIEWED_ENFORCE is 1, and the warning names the head and what is missing', () => {
  assert.equal(enforcing({}), false);
  assert.equal(enforcing({ SHIP_REVIEWED_ENFORCE: '0' }), false);
  assert.equal(enforcing({ SHIP_REVIEWED_ENFORCE: '1' }), true);
  const text = warnComment(head, 'no `ship/reviewed` on it', context);
  assert.ok(text.includes(head));
  assert.match(text, /stays as it is for now/);
});

test('a draft stays a draft unless --promote and it is reviewed and clean', () => {
  assert.equal(verdict({ draft: true, statuses: [status('success')] }).action, 'keep');
  assert.equal(verdict({ draft: true, statuses: [status('success')], promote: true }).action, 'ready');
  assert.equal(verdict({ draft: true, promote: true }).action, 'keep');
});

test('a ready PR whose head is reviewed and merges cleanly stays ready', () => {
  assert.deepEqual(verdict({ statuses: [status('success'), status('pending')] }), { action: 'keep', reason: `reviewed at ${head}` });
});

test('a ready PR with no review of its head goes back to draft, and bin/pr-ready is not asked', () => {
  let asked = false;
  const result = verdict({ statuses: [status('success', 'other/check')], local: () => { asked = true; return {}; }, mergeable: () => { asked = true; return clean(); } });
  assert.equal(result.action, 'draft');
  assert.match(result.reason, /no `ship\/reviewed` on 2dea83aa1/);
  assert.equal(asked, false);
});

test('a push after the review (newest status pending) sends it back to draft', () => {
  assert.match(verdict({ statuses: [status('pending'), status('success')] }).reason, /is pending on/);
});

test('a reviewed PR that bin/pr-ready says cannot merge goes back to draft with its reason', () => {
  const result = verdict({ statuses: [status('success')], mergeable: () => ({ ok: false, reason: 'PR 9 is DIRTY: it conflicts with its base' }) });
  assert.deepEqual(result, { action: 'draft', reason: 'PR 9 is DIRTY: it conflicts with its base' });
});

test('with --local, a page not registered for the head keeps the PR a draft, fails closed, and bin/pr-ready gets the page', () => {
  const pages = [];
  const mergeable = (page) => { pages.push(page); return clean(); };
  const missing = verdict({ statuses: [status('success')], local: () => ({ page: null, problem: 'session acme-5 registered no review page as an artifact' }), mergeable });
  assert.deepEqual(missing, { action: 'draft', reason: 'session acme-5 registered no review page as an artifact' });
  assert.equal(verdict({ draft: true, promote: true, statuses: [status('success')], local: () => ({ page: null, problem: 'no session' }), mergeable }).action, 'keep');
  assert.deepEqual(pages, [], 'bin/pr-ready is not asked once the page check failed');
  assert.equal(verdict({ statuses: [status('success')], local: () => ({ page: '/a/p.html', problem: null }), mergeable }).action, 'keep');
  assert.deepEqual(pages, ['/a/p.html']);
});

test('the status context comes from ship.json, not a fixed name', () => {
  assert.equal(verdict({ context: 'acme/reviewed', statuses: [status('success', 'acme/reviewed')] }).action, 'keep');
});

test('the comment names the head sha, the status and how the PR leaves draft', () => {
  const text = draftComment(head, 'no review', context);
  assert.ok(text.includes(head));
  assert.match(text, /`ship\/reviewed`/);
  assert.match(text, /registered on the reviewing machine/);
  assert.match(text, /publishing its review marks it ready again/);
  assert.doesNotMatch(text, /revert|scripts\/ship\/run\.sh/i);
});

test('bin/pr-ready is called with the repo, the PR and the local page, and its last line is the reason', () => {
  const calls = [];
  const ok = askPrReady('o/r', 9, '/w/review.html', (bin, args) => { calls.push(args); return 'PR 9 is ready: CLEAN at 2dea83aa1\n'; });
  assert.deepEqual(ok, { ok: true, reason: 'PR 9 is ready: CLEAN at 2dea83aa1' });
  assert.deepEqual(calls[0], ['o/r', '9', '--page', '/w/review.html', '--timeout', '30']);
  const failed = askPrReady('o/r', 9, null, () => { throw Object.assign(new Error('x'), { status: 1, stderr: 'PR 9 is BEHIND: rebase it\n' }); });
  assert.deepEqual(failed, { ok: false, reason: 'PR 9 is BEHIND: rebase it' });
});

test('a rate-limited gh call backs off and tries again; another failure is not retried', () => {
  const pauses = [];
  let calls = 0;
  const run = () => {
    calls += 1;
    if (calls < 3) throw Object.assign(new Error('gh failed'), { stderr: 'API rate limit exceeded for user' });
    return '{"ok":1}';
  };
  assert.equal(ghCall(['api', 'x'], { run, sleep: (s) => pauses.push(s) }), '{"ok":1}');
  assert.deepEqual(pauses, [15, 60]);
  assert.throws(() => ghCall(['api', 'x'], { run: () => { throw Object.assign(new Error('404'), { stderr: 'Not Found' }); }, sleep: () => {} }), /404/);
});

test('end to end with --all: reads through REST, drafts the unreviewed PR, comments, and leaves the rest', () => {
  const root = mkdtempSync(join(tmpdir(), 'ship-ready-gate-'));
  try {
    execFileSync('git', ['init', '-q', '-b', 'main'], { cwd: root });
    execFileSync('git', ['remote', 'add', 'origin', 'git@github.com:acme/widgets.git'], { cwd: root });
    writeFileSync(join(root, 'ship.json'), '{"review":{"context":"acme/reviewed"}}');
    const pulls = [
      { number: 1, node_id: 'PR_1', state: 'open', draft: false, head: { ref: 'a', sha: 'a'.repeat(40) } },
      { number: 2, node_id: 'PR_2', state: 'open', draft: false, head: { ref: 'b', sha: 'b'.repeat(40) } },
      { number: 3, node_id: 'PR_3', state: 'open', draft: true, head: { ref: 'c', sha: 'c'.repeat(40) } },
    ];
    const log = join(root, 'gh.log');
    const gh = join(root, 'gh');
    writeFileSync(gh, `#!/bin/sh
echo "$*" >> "${log}"
case "$*" in
  *"pulls?state=open"*) echo '${JSON.stringify(pulls)}' ;;
  *"pulls/2"*) echo '${JSON.stringify(pulls[1])}' ;;
  *"commits/${'a'.repeat(40)}/statuses"*) echo '[{"context":"acme/reviewed","state":"success"}]' ;;
  *statuses*) echo '[]' ;;
  *"-X GET"*comments*) echo '[]' ;;
  *) echo '{}' ;;
esac
`);
    const prReady = join(root, 'pr-ready');
    writeFileSync(prReady, `#!/bin/sh\necho "$*" >> "${join(root, 'pr-ready.log')}"\necho "PR $2 is ready: CLEAN"\n`);
    chmodSync(gh, 0o755);
    chmodSync(prReady, 0o755);
    const run = spawnSync(process.execPath, [script, '--all'], { cwd: root, encoding: 'utf8', env: { ...process.env, SHIP_GH: gh, SHIP_PR_READY: prReady, SDLC_CHECK: 'true', SHIP_REVIEWED_ENFORCE: '1' } });
    assert.equal(run.status, 0, run.stderr);
    const lines = run.stdout.trim().split('\n').map((line) => JSON.parse(line));
    assert.deepEqual(lines.map((line) => [line.pr, line.action]), [[1, 'keep'], [2, 'draft'], [3, 'keep']]);
    const calls = readFileSync(log, 'utf8');
    assert.match(calls, /api -X GET repos\/acme\/widgets\/pulls\?state=open/);
    assert.match(calls, /convertPullRequestToDraft.*id=PR_2/);
    assert.doesNotMatch(calls, /id=PR_1|id=PR_3|markPullRequestReady/);
    assert.match(calls, /repos\/acme\/widgets\/issues\/2\/comments -f body=Back to draft: no `acme\/reviewed` on b{40}/);
    assert.equal(readFileSync(join(root, 'pr-ready.log'), 'utf8').trim(), 'acme/widgets 1 --timeout 30');
    const dry = spawnSync(process.execPath, [script, '--pr', '2', '--dry-run'], { cwd: root, encoding: 'utf8', env: { ...process.env, SHIP_GH: gh, SHIP_PR_READY: prReady, SDLC_CHECK: 'true' } });
    assert.equal(dry.status, 0, dry.stderr);
    // Enforcement off (the default): the same PR gets one comment per head and stays ready.
    writeFileSync(log, '');
    const env = { ...process.env, SHIP_GH: gh, SHIP_PR_READY: prReady, SDLC_CHECK: 'true' };
    delete env.SHIP_REVIEWED_ENFORCE;
    const warned = spawnSync(process.execPath, [script, '--pr', '2'], { cwd: root, encoding: 'utf8', env });
    assert.equal(warned.status, 0, warned.stderr);
    assert.equal(JSON.parse(warned.stdout).action, 'warn');
    const calls2 = readFileSync(log, 'utf8');
    assert.doesNotMatch(calls2, /convertPullRequestToDraft|markPullRequestReady/);
    assert.match(calls2, /issues\/2\/comments -f body=<!-- ship-ready-gate:warn b{40} -->\nNot ready to merge yet: no `acme\/reviewed`/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('with no GitHub status, readyVerdict keeps a draft for a failed or other-head receipt and allows a passed receipt for the head', () => {
  const dir = mkdtempSync(join(tmpdir(), 'ship-ready-receipt-'));
  const saved = { SHIP_LEDGER_DIR: process.env.SHIP_LEDGER_DIR, SHIP_PAGE_KEY: process.env.SHIP_PAGE_KEY };
  process.env.SHIP_LEDGER_DIR = join(dir, 'ledger');
  process.env.SHIP_PAGE_KEY = join(dir, 'key');
  try {
    const key = 'k'.repeat(64);
    writeFileSync(process.env.SHIP_PAGE_KEY, key);
    const page = join(dir, 'review.html');
    writeFileSync(page, '<html>review</html>');
    const other = 'b'.repeat(40);
    // Writes a signed receipt for `forHead` at the path a PR at `atHead` is looked up by.
    const write = (gate, forHead = head, atHead = head) => {
      const body = { schema: 'ship-local-receipt/1', repo: 'o/r', pr: 9, head: forHead, page, pageSha256: createHash('sha256').update(readFileSync(page)).digest('hex'),
        merge: `http://127.0.0.1:1/merge?repo=o%2Fr&pr=9&sha=${forHead}`, gate, session: 's', reported: null, at: 'now' };
      const file = receiptFile('o/r', 9, atHead);
      mkdirSync(dirname(file), { recursive: true });
      writeFileSync(file, JSON.stringify({ ...body, sig: signature(key, body) }));
    };
    const judge = (draft = false) => readyVerdict({ draft, head, statuses: [], context, mergeable: clean, promote: true, receipt: () => receiptProblem('o/r', 9, head) });

    write({ state: 'failed', position: null, commit: head, steps: [] });
    assert.equal(judge().action, 'draft');
    assert.match(judge().reason, /the gate is failed on 2dea83aa1/);
    assert.equal(judge(true).action, 'keep', 'a draft with a failed gate stays a draft');

    write({ state: 'passed', position: null, commit: other, steps: [] }, other, head);
    assert.equal(judge().action, 'draft');
    assert.match(judge().reason, /is for o\/r#9@bbbbbbbbb/);

    write({ state: 'queued', position: 3, commit: null, steps: [] });
    assert.match(judge().reason, /the gate is queued \(position 3\)/);

    write({ state: 'passed', position: null, commit: head, steps: [] });
    assert.deepEqual(judge(), { action: 'keep', reason: `reviewed at ${head}` });
    assert.equal(judge(true).action, 'ready', 'a draft with a passed receipt for its head may be marked ready');
  } finally {
    for (const [name, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
    rmSync(dir, { recursive: true, force: true });
  }
});

test('a reviewed PR that skipped an SDLC stage is not promoted, and a ready one goes back to draft naming the stage (sf#162)', () => {
  const missing = () => 'PR 9 may not go ready: missing Linked ship review page for the head';
  const promoted = verdict({ draft: true, statuses: [status('success')], promote: true, sdlc: missing });
  assert.equal(promoted.action, 'keep');
  assert.match(promoted.reason, /Linked ship review page/);
  assert.equal(verdict({ statuses: [status('success')], sdlc: missing }).action, 'draft');
  assert.equal(verdict({ draft: true, statuses: [status('success')], promote: true, sdlc: () => null }).action, 'ready');
});

test('sdlcProblem fails closed when bin/sdlc-check cannot run', async () => {
  const { sdlcProblem } = await import('./sdlc.mjs');
  assert.equal(sdlcProblem('o/r', 9, 'ready', [], () => ''), null);
  const failing = () => { const error = new Error('x'); error.status = 1; error.stdout = 'PR 9 may not go ready: missing Ticket'; throw error; };
  assert.match(sdlcProblem('o/r', 9, 'ready', [], failing), /missing Ticket/);
  const absent = () => { const error = new Error('ENOENT'); error.code = 'ENOENT'; throw error; };
  assert.match(sdlcProblem('o/r', 9, 'ready', [], absent), /sdlc-check exited/);
});
