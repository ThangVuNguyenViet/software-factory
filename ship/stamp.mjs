#!/usr/bin/env node
// What a review page must show before its PR may be ready, and the one script that writes it (owner, 2026-11-12).
//
//   node ship/stamp.mjs --report DIR --page FILE
//
// Run after `bin/ship gate` passed and `bin/ship request-approval --pr N` wrote DIR/request.json and DIR/approval.md on the PR head.
// It writes into FILE (the HTML page the owner reads; any body, hand-written or built) a block of facts taken from those files, and
// signs the page:
//   - the full head sha the page shows (request.json),
//   - the PR link (https://github.com/<owner>/<name>/pull/<n>),
//   - the local Merge link for that exact sha (libexec/ship-local writes it to merge-link.txt),
//   - the gate state: passed on that sha (gate.json), with its steps.
// The signature is an HMAC over the whole page with a key kept only on this machine (SHIP_PAGE_KEY, default ~/.dsh/state/ship-page.key,
// made on first use with mode 0600, outside every repository, never committed; a key file inside a git checkout is refused). With no
// key, every page fails the check with a message saying so: nothing passes unverified), in <meta name="ship-review" content="commit=SHA sig=HEX">. So a hand-written page, or a page edited after it was
// stamped, fails pageProblem. Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): when the gate did
// not pass on that sha it stamps the page with the gate's real state (failed) and warns, and a pageProblem on the stamped page is a
// warning too; only a missing Merge link still stops it (the stamp cannot name the PR without one).
// --gate-state queued|running|failed (libexec/ship-local, before and after the gate) stamps the page with that state and, when queued, its
// place in the machine queue, so the owner has the page while the gate waits; such a page never passes pageProblem until the gate
// passes and the page is stamped again. The Merge link comes from merge-link.txt (libexec/ship-local) or approval.md (request-approval). Only this
// repository's bin/ship request-approval writes that link, so a page made with an older copy of ship cannot be stamped.
// Stamping again replaces the block and the signature, so a rebuilt page is stamped the same way.
import { spawnSync } from 'node:child_process';
import { createHmac, randomBytes } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';
import { isMain } from './config.mjs';

const BLOCK = /\n?<section data-ship-facts>[\s\S]*?<\/section>\n?/;
const STAMP = /<meta name="ship-review" content="commit=([0-9a-f]{40}) sig=([0-9a-f]{64})">\n?/;
const keyFile = () => process.env.SHIP_PAGE_KEY || join(homedir(), '.dsh', 'state', 'ship-page.key');
const escape = (text) => String(text).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);

/** This machine's page key; made (0600) on first use when `create`. */
function pageKey(create) {
  const file = keyFile();
  const inRepo = spawnSync('git', ['-C', dirname(file), 'rev-parse', '--show-toplevel'], { encoding: 'utf8' });
  if (inRepo.status === 0 && existsSync(dirname(file))) throw new Error(`the page key ${file} is inside the git checkout ${inRepo.stdout.trim()}; keep it outside every repository`);
  if (!existsSync(file)) {
    if (!create) return null;
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, randomBytes(32).toString('hex'), { mode: 0o600 });
  }
  return readFileSync(file, 'utf8').trim();
}

const sign = (key, commit, text) => createHmac('sha256', key).update(`${commit}\0${text.replace(STAMP, '')}`).digest('hex');

/** Every commit the page says it shows: the stamp's, and the plain ones bin/ship pr-ready also reads. */
export function pageCommits(text) {
  const patterns = [/<meta\s+name="ship-review"\s+content="commit=([0-9a-f]{7,40})/g, /<meta\s+name="pr-head"\s+content="([0-9a-f]{7,40})"/g, /data-head-sha="([0-9a-f]{7,40})"/g, /^Commit `([0-9a-f]{7,40})`/gm];
  return [...new Set(patterns.flatMap((pattern) => [...text.matchAll(pattern)].map((match) => match[1])))];
}

/** The Merge links of a page: {repo, pr, sha} of each http://127.0.0.1:<port>/merge?... link. */
export function mergeLinks(text) {
  return [...text.matchAll(/https?:\/\/(?:127\.0\.0\.1|localhost):\d+\/merge\?([^"'\s<>)]+)/g)].map(([, query]) => {
    const params = new URLSearchParams(query.replaceAll('&amp;', '&'));
    return { repo: params.get('repo'), pr: params.get('pr'), sha: params.get('sha') };
  });
}

/**
 * Why the page at `file` may not stand for PR `pr` of `repo` at `head`, naming the first missing element; null when it may.
 * `repo` and `pr` may be omitted to check only the commit, the gate and the signature.
 */
export function pageProblem(file, head, { repo, pr } = {}) {
  if (!existsSync(file)) return `${file} is missing`;
  const text = readFileSync(file, 'utf8');
  const short = String(head).slice(0, 9);
  const other = pageCommits(text).find((sha) => !String(head).startsWith(sha));
  if (other) return `${file} shows commit ${other.slice(0, 9)}, not ${short}; build it again`;
  if (!text.includes(head)) return `${file} lacks the head sha ${head}`;
  if (repo && pr && !text.includes(`https://github.com/${repo}/pull/${pr}`)) return `${file} lacks the PR link https://github.com/${repo}/pull/${pr}`;
  const links = mergeLinks(text);
  if (!links.some((link) => link.sha === head && (!repo || link.repo === repo) && (!pr || String(link.pr) === String(pr)))) {
    return `${file} lacks the Merge link for ${short}${links.length ? ` (its Merge link is for ${String(links[0].sha).slice(0, 9)})` : ''}`;
  }
  const gate = text.match(/<section data-ship-facts>[\s\S]*?data-gate="([a-z]+)" data-gate-commit="([0-9a-f]{40})"/);
  if (!gate) return `${file} lacks the gate state`;
  if (gate[1] !== 'passed' || gate[2] !== head) return `${file} shows the gate ${gate[1]} on ${gate[2].slice(0, 9)}, not passed on ${short}`;
  const stamp = text.match(STAMP);
  const key = pageKey(false);
  if (!key) return `this machine has no page key at ${keyFile()}, so no page can be verified; stamp a page with ship/stamp.mjs to make it`;
  if (!stamp || stamp[1] !== head || stamp[2] !== sign(key, head, text)) {
    return `${file} is not stamped by ship/stamp.mjs on this machine, or was changed after it was stamped`;
  }
  return null;
}

/** The states of the one code review a head gets, as the receipt and the page name them. */
export const REVIEW_STATES = ['skipped', 'started', 'running', 'approved', 'changes_requested', 'failed'];

/** The facts block the page carries. */
export function factsBlock({ commit, prUrl, merge, gate, gateState = 'passed', gatePosition = null, reviewState = null, reviewText = null }) {
  const steps = (gate?.steps ?? []).filter((step) => !step.skipped && !step.notAffected).map((step) => step.step);
  const gateText = {
    passed: gate?.markdownOnly ? 'passed: only Markdown changed, so no test ran' : `passed${steps.length ? ` (${steps.join(', ')})` : ''}`,
    failed: `failed${steps.length ? ` (${steps.join(', ')})` : ''}; not passed on this commit`,
    queued: `queued${gatePosition ? `, position ${gatePosition} in this Mac's gate queue` : ''}; this page is posted again when it ends`,
    running: 'running; this page is posted again when it ends',
  }[gateState];
  return `<section data-ship-facts>
<h2>Merge</h2>
<p>This page shows commit <code data-head-sha="${commit}">${commit}</code>. Pull request: <a href="${escape(prUrl)}">${escape(prUrl)}</a>.</p>
<p>Gate: <span data-gate="${gateState}" data-gate-commit="${commit}">${escape(gateText)}</span> on <code>${commit.slice(0, 9)}</code>.</p>
${reviewState ? `<p>Code review: <span data-review="${escape(reviewState)}">${escape(reviewText ?? reviewState)}</span>.</p>\n` : ''}<p><a href="${escape(merge)}">Merge this commit</a>: it opens a confirm page on this Mac and merges only <code>${commit.slice(0, 9)}</code>.</p>
</section>`;
}

/** The page with its facts block and signature in place of any earlier ones. */
export function stamped(text, facts, commit, key) {
  let body = text.replace(STAMP, '').replace(BLOCK, '\n');
  body = /<\/body>/i.test(body) ? body.replace(/<\/body>/i, `${facts}\n</body>`) : `${body.trimEnd()}\n${facts}\n`;
  const meta = (sig) => `<meta name="ship-review" content="commit=${commit} sig=${sig}">\n`;
  const at = body.search(/<head[^>]*>/i);
  const place = (sig) => (at >= 0 ? body.replace(/<head[^>]*>/i, (open) => `${open}\n${meta(sig)}`) : `${meta(sig)}${body}`);
  return place(sign(key, commit, place('0'.repeat(64))));
}

/** What to stamp, from bin/ship's report folder, or throws why the page may not be stamped. */
export function factsFrom(report, gateState = 'passed') {
  const read = (name) => (existsSync(join(report, name)) ? readFileSync(join(report, name), 'utf8') : '');
  const request = JSON.parse(read('request.json') || 'null');
  if (!request?.commit || !request.pr) throw new Error(`${report}/request.json names no commit and PR; run bin/ship request-approval --pr N first.`);
  const gate = JSON.parse(read('gate.json') || 'null');
  if (gateState === 'passed' && (!gate?.ok || gate.staticOnly || gate.unrunnable || gate.commit !== request.commit)) {
    console.error(`stamp: warning (advisory): the gate has not passed on ${request.commit.slice(0, 9)} (${report}/gate.json); the page says so.`);
    gateState = 'failed';
  }
  const merge = read('merge-link.txt').trim() || (read('approval.md').match(/\]\((https?:\/\/(?:127\.0\.0\.1|localhost):\d+\/merge\?[^)\s]+)\)/) ?? [])[1];
  const link = merge && mergeLinks(merge)[0];
  if (!link || link.sha !== request.commit || !link.repo) {
    throw new Error(`${report}/approval.md has no Merge link for ${request.commit.slice(0, 9)}; libexec/ship-local (bin/ship --pr ${request.pr} --page FILE) writes it.`);
  }
  return { commit: request.commit, merge, gate: gate?.commit === request.commit ? gate : null, prUrl: `https://github.com/${link.repo}/pull/${link.pr}`, gateState };
}

async function main(argv) {
  const value = (flag) => (argv.includes(flag) ? argv[argv.indexOf(flag) + 1] : undefined);
  const report = value('--report');
  const page = value('--page');
  if (!report || !page) {
    console.error('usage: node ship/stamp.mjs --report DIR --page FILE [--gate-state passed|failed|queued|running] [--gate-position N] [--review-state STATE --review-text TEXT]');
    process.exit(2);
  }
  if (!existsSync(page)) throw new Error(`${page} is missing; write or build the page first.`);
  const gateState = value('--gate-state') ?? 'passed';
  if (!['passed', 'failed', 'queued', 'running'].includes(gateState)) throw new Error(`--gate-state is passed, failed, queued or running, not ${gateState}`);
  const reviewState = value('--review-state') ?? null;
  if (reviewState && !REVIEW_STATES.includes(reviewState)) throw new Error(`--review-state is one of ${REVIEW_STATES.join(', ')}, not ${reviewState}`);
  const facts = { ...factsFrom(report, gateState), gatePosition: value('--gate-position') ?? null, reviewState, reviewText: value('--review-text') ?? null };
  writeFileSync(page, stamped(readFileSync(page, 'utf8'), factsBlock(facts), facts.commit, pageKey(true)));
  const link = mergeLinks(facts.merge)[0];
  const problem = pageProblem(page, facts.commit, link);
  // A page for a gate that has not passed yet is stamped and posted, but never counts as reviewed (pageProblem names the gate).
  if (problem && !(facts.gateState !== 'passed' && /shows the gate/.test(problem))) console.error(`stamp: warning (advisory): ${problem}`);
  console.log(JSON.stringify({ page, commit: facts.commit, pr: facts.prUrl, merge: facts.merge}));
}

if (isMain(import.meta)) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(`stamp: ${error.message}`);
    process.exit(1);
  });
}
