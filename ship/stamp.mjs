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
//   - the local Merge link for that exact sha (bin/ship merge-button link, which request-approval put in approval.md),
//   - the gate state: passed on that sha (gate.json), with its steps.
// The signature is an HMAC over the whole page with a key kept only on this machine (SHIP_PAGE_KEY, default ~/.dsh/state/ship-page.key,
// made on first use with mode 0600, outside every repository, never committed; a key file inside a git checkout is refused). With no
// key, every page fails the check with a message saying so: nothing passes unverified), in <meta name="ship-review" content="commit=SHA sig=HEX">. So a hand-written page, or a page edited after it was
// stamped, fails pageProblem. It refuses to stamp when the gate did not pass on that sha or there is no Merge link.
// --gate-state queued|running|failed (libexec/ship-local, before and after the gate) stamps the page with that state and, when queued, its
// place in the machine queue, so the owner has the page while the gate waits; such a page never passes pageProblem until the gate
// passes and the page is stamped again. The Merge link comes from merge-link.txt (libexec/ship-local) or approval.md (request-approval). Only this
// repository's bin/ship request-approval writes that link, so a page made with an older copy of ship cannot be stamped.
// It asks the Merge link's address whether the merge-button server answers (bin/ship merge-button serve, kept running by launchd). When it
// does not, the page says so in a loud line above the link, rather than linking to a dead address in silence; the server is the owner's
// to start (it merges as their account), so this never starts it.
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

/** The receipt ship/publish.mjs writes beside a page once it reported it to the worker's session: FILE.reported.json. */
export const receiptPath = (file) => `${file}.reported.json`;

/** A signed receipt that `file` (as it is now) was registered and reported to `session` with `merge`, the Merge link for `head`. */
export function writeReceipt(file, { head, session, merge }) {
  const key = pageKey(false);
  if (!key) throw new Error(`this machine has no page key at ${keyFile()}`);
  const page = createHmac('sha256', key).update(readFileSync(file)).digest('hex');
  const body = { head, session, merge, page, at: new Date().toISOString() };
  writeFileSync(receiptPath(file), `${JSON.stringify({ ...body, sig: receiptSig(key, body) }, null, 1)}\n`);
}

const receiptSig = (key, { head, session, merge, page }) => createHmac('sha256', key).update(`receipt\0${head}\0${session}\0${merge}\0${page}`).digest('hex');

/** Why `file` was not registered and reported to a session for `head` by ship/publish.mjs, or null when it was. */
export function reportProblem(file, head) {
  const where = receiptPath(file);
  if (!existsSync(where)) return `${file} was not reported to its session (no ${where}); run node ship/publish.mjs, which reports it`;
  let receipt;
  try {
    receipt = JSON.parse(readFileSync(where, 'utf8'));
  } catch {
    return `${where} is not a receipt ship/publish.mjs wrote`;
  }
  const key = pageKey(false);
  if (!key) return `this machine has no page key at ${keyFile()}, so no report can be verified`;
  if (receipt.sig !== receiptSig(key, receipt)) return `${where} is not a receipt ship/publish.mjs wrote on this machine`;
  if (receipt.head !== head) return `${file} was reported for ${String(receipt.head).slice(0, 9)}, not ${String(head).slice(0, 9)}; publish it again`;
  if (receipt.page !== createHmac('sha256', key).update(readFileSync(file)).digest('hex')) return `${file} changed after it was reported; publish it again`;
  if (!mergeLinks(receipt.merge).some((link) => link.sha === head)) return `${where} reported no Merge link for ${String(head).slice(0, 9)}`;
  return null;
}

/** The states of the one code review a head gets (libexec/ship_review.py), as the receipt and the page name them. */
export const REVIEW_STATES = ['skipped', 'started', 'running', 'approved', 'changes_requested', 'failed'];

/** The facts block the page carries. */
export function factsBlock({ commit, prUrl, merge, gate, serverUp = true, gateState = 'passed', gatePosition = null, reviewState = null, reviewText = null }) {
  const steps = (gate?.steps ?? []).filter((step) => !step.skipped && !step.notAffected).map((step) => step.step);
  const gateText = {
    passed: gate?.markdownOnly ? 'passed: only Markdown changed, so no test ran' : `passed${steps.length ? ` (${steps.join(', ')})` : ''}`,
    failed: `failed${steps.length ? ` (${steps.join(', ')})` : ''}; this commit must not merge`,
    queued: `queued${gatePosition ? `, position ${gatePosition} in this Mac's gate queue` : ''}; this page is posted again when it ends`,
    running: 'running; this page is posted again when it ends',
  }[gateState];
  return `<section data-ship-facts>
<h2>Merge</h2>
<p>This page shows commit <code data-head-sha="${commit}">${commit}</code>. Pull request: <a href="${escape(prUrl)}">${escape(prUrl)}</a>.</p>
<p>Gate: <span data-gate="${gateState}" data-gate-commit="${commit}">${escape(gateText)}</span> on <code>${commit.slice(0, 9)}</code>.</p>
${reviewState ? `<p>Code review: <span data-review="${escape(reviewState)}">${escape(reviewText ?? reviewState)}</span>.</p>\n` : ''}${serverUp ? '' : `<p data-merge-server="down"><strong>The Merge button server is not answering at ${escape(new URL(merge).host)}. Start it on this Mac (bin/ship merge-button serve) before you press Merge.</strong></p>\n`}<p><a href="${escape(merge)}">Merge this commit</a>: it opens a confirm page on this Mac and merges only <code>${commit.slice(0, 9)}</code>.</p>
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
    throw new Error(`the gate has not passed on ${request.commit.slice(0, 9)} (${report}/gate.json); run bin/ship gate on the PR head first.`);
  }
  const merge = read('merge-link.txt').trim() || (read('approval.md').match(/\]\((https?:\/\/(?:127\.0\.0\.1|localhost):\d+\/merge\?[^)\s]+)\)/) ?? [])[1];
  const link = merge && mergeLinks(merge)[0];
  if (!link || link.sha !== request.commit || !link.repo) {
    throw new Error(`${report}/approval.md has no Merge link for ${request.commit.slice(0, 9)}; bin/ship request-approval --pr ${request.pr} writes it (bin/ship merge-button link).`);
  }
  return { commit: request.commit, merge, gate: gate?.commit === request.commit ? gate : null, prUrl: `https://github.com/${link.repo}/pull/${link.pr}`, gateState };
}

/** Whether the merge-button server answers at the link's address within two seconds. */
export async function serverAnswers(link, fetcher = fetch) {
  try {
    const url = new URL(link);
    await fetcher(`${url.protocol}//${url.host}/`, { signal: AbortSignal.timeout(2000) });
    return true;
  } catch {
    return false;
  }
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
  facts.serverUp = await serverAnswers(facts.merge);
  if (!facts.serverUp) console.error(`stamp: the Merge button server is not answering at ${new URL(facts.merge).host}; the page says so.`);
  writeFileSync(page, stamped(readFileSync(page, 'utf8'), factsBlock(facts), facts.commit, pageKey(true)));
  const link = mergeLinks(facts.merge)[0];
  const problem = pageProblem(page, facts.commit, link);
  // A page for a gate that has not passed yet is stamped and posted, but never counts as reviewed (pageProblem names the gate).
  if (problem && !(gateState !== 'passed' && /shows the gate/.test(problem))) throw new Error(problem);
  console.log(JSON.stringify({ page, commit: facts.commit, pr: facts.prUrl, merge: facts.merge, mergeServer: facts.serverUp ? 'answering' : 'not answering' }));
}

if (isMain(import.meta)) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(`stamp: ${error.message}`);
    process.exit(1);
  });
}
