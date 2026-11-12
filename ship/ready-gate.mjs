#!/usr/bin/env node
// Keeps a PR a draft until it is reviewed (owner, 2026-11-12). A PR may be ready only when
//   1. the review status (ship.json review.context, default ship/reviewed) is success on its current head: ship/publish.mjs posts it
//      only after it checked the local page stamped for that head;
//   2. bin/pr-ready says GitHub can merge it as it is (open, CLEAN): this gate calls it and never re-implements it;
//   3. with --local, the PR's local review page on this machine shows that head (passed to bin/pr-ready as --page).
// Without GitHub Pro nothing blocks Merge or the Ready button, so a ready PR that fails any of them goes back to draft with a comment
// saying why. With --promote a draft that passes all of them is marked ready, which is how a reviewed PR leaves draft.
//
//   node ship/ready-gate.mjs (--pr N | --all) [--repo OWNER/NAME] [--local] [--promote] [--dry-run]
//
// --all reads the open PRs with one REST call. Prints one {"pr","head","action","reason"} JSON line per PR; action is keep, draft or
// ready. Reads go through REST (`gh api -X GET`) and back off when GitHub says the rate limit is hit; moving a PR between draft and
// ready is one GraphQL mutation, since REST has none. SHIP_GH replaces gh, SHIP_PR_READY bin/pr-ready.
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { worktreesByBranch } from './check-local-review.mjs';
import { isMain, reportFolder, repoSlug, shipConfig } from './config.mjs';

const prReadyPath = () => process.env.SHIP_PR_READY || join(dirname(fileURLToPath(import.meta.url)), '..', 'bin', 'pr-ready');
const BACKOFF_SECONDS = [15, 60, 240];

/** The comment that says why a PR went back to draft. */
export const draftComment = (head, reason, context) => `Back to draft: ${reason}. This PR stays a draft until \`${context}\` shows its head \`${head}\` `
  + 'and it merges cleanly; publishing its review marks it ready again.';

/**
 * What to do with a PR: keep, draft or ready, and why. `statuses` are the head's statuses, newest first, as GitHub lists them;
 * `mergeable` is bin/pr-ready's answer, {ok, reason}, asked only when the status is success.
 */
export function readyVerdict({ draft, head, statuses, context, mergeable, promote = false }) {
  const latest = statuses.find((status) => status.context === context);
  let problem = null;
  if (latest?.state !== 'success') problem = latest ? `\`${context}\` is ${latest.state} on ${head}, not success` : `no \`${context}\` on ${head}`;
  else if (!mergeable().ok) problem = mergeable().reason;
  if (draft) return problem || !promote ? { action: 'keep', reason: problem ? `draft: ${problem}` : 'draft' } : { action: 'ready', reason: `reviewed at ${head}` };
  return problem ? { action: 'draft', reason: problem } : { action: 'keep', reason: `reviewed at ${head}` };
}

/** bin/pr-ready's answer as {ok, reason}. A PR that GitHub could not read (exit 2) is not counted ready. */
export function askPrReady(repo, number, page, run = execFileSync) {
  const bin = prReadyPath();
  if (run === execFileSync && !existsSync(bin)) return { ok: false, reason: `${bin} is missing, so mergeability is unknown` };
  try {
    const said = run(bin, [repo, String(number), ...(page ? ['--page', page] : []), '--timeout', '30'], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
    return { ok: true, reason: String(said).trim() };
  } catch (problem) {
    const said = `${problem.stderr ?? ''}${problem.stdout ?? ''}`.trim().split('\n').pop();
    return { ok: false, reason: said || `bin/pr-ready exited ${problem.status}` };
  }
}

/** One gh call, retried after a pause while GitHub says the rate limit is hit. */
export function ghCall(args, { input, run = execFileSync, sleep = (s) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, s * 1000) } = {}) {
  for (let attempt = 0; ; attempt += 1) {
    try {
      return String(run(process.env.SHIP_GH || 'gh', args, { encoding: 'utf8', input, stdio: ['pipe', 'pipe', 'pipe'] })).trim();
    } catch (problem) {
      const said = `${problem.stderr ?? ''}${problem.message ?? ''}`;
      if (!/rate limit|secondary rate|HTTP 429/i.test(said) || attempt >= BACKOFF_SECONDS.length) throw problem;
      sleep(BACKOFF_SECONDS[attempt]);
    }
  }
}

const getJson = (path) => JSON.parse(ghCall(['api', '-X', 'GET', path]) || 'null');

function setDraft(pull, draft) {
  const mutation = draft ? 'convertPullRequestToDraft' : 'markPullRequestReadyForReview';
  ghCall(['api', 'graphql', '-f', `query=mutation($id: ID!) { ${mutation}(input: {pullRequestId: $id}) { clientMutationId } }`, '-f', `id=${pull.node_id}`]);
}

function localPage(config, branch) {
  const git = (args, cwd) => execFileSync('git', args, { encoding: 'utf8', cwd }).trim();
  const checkouts = [...(worktreesByBranch(git(['worktree', 'list', '--porcelain']))[branch] ?? []), git(['rev-parse', '--show-toplevel'])];
  const pages = checkouts.filter(existsSync).map((checkout) => join(reportFolder(config, branch, checkout, git(['rev-parse', '--absolute-git-dir'], checkout)), config.page));
  return pages.find(existsSync) ?? pages[0];
}

function gate(repo, pull, options, config) {
  const head = pull.head.sha;
  if (pull.state !== 'open') return { pr: pull.number, head, action: 'keep', reason: pull.merged_at ? 'merged' : pull.state };
  const statuses = getJson(`repos/${repo}/commits/${head}/statuses?per_page=100`);
  let answer;
  const mergeable = () => (answer ??= askPrReady(repo, pull.number, options.local ? localPage(config, pull.head.ref) : null));
  const verdict = readyVerdict({ draft: pull.draft, head, statuses, context: config.context, mergeable, promote: options.promote });
  if (!options.dry && verdict.action === 'draft') {
    setDraft(pull, true);
    ghCall(['api', '-X', 'POST', `repos/${repo}/issues/${pull.number}/comments`, '-f', `body=${draftComment(head, verdict.reason, config.context)}`]);
  }
  if (!options.dry && verdict.action === 'ready') setDraft(pull, false);
  return { pr: pull.number, head, ...verdict };
}

function main(argv) {
  const value = (flag) => (argv.includes(flag) ? argv[argv.indexOf(flag) + 1] : undefined);
  if (!argv.includes('--pr') === !argv.includes('--all')) {
    console.error('usage: node ship/ready-gate.mjs (--pr N | --all) [--repo OWNER/NAME] [--local] [--promote] [--dry-run]');
    process.exit(2);
  }
  const root = execFileSync('git', ['rev-parse', '--show-toplevel'], { encoding: 'utf8' }).trim();
  const config = shipConfig(root);
  const repo = value('--repo') ?? repoSlug(execFileSync('git', ['remote', 'get-url', 'origin'], { encoding: 'utf8' }));
  if (!repo) throw new Error('name the repository with --repo OWNER/NAME: the origin remote is not on GitHub.');
  const options = { local: argv.includes('--local'), promote: argv.includes('--promote'), dry: argv.includes('--dry-run') };
  const pulls = argv.includes('--all') ? getJson(`repos/${repo}/pulls?state=open&per_page=100`) : [getJson(`repos/${repo}/pulls/${value('--pr')}`)];
  for (const pull of pulls) console.log(JSON.stringify(gate(repo, pull, options, config)));
}

if (isMain(import.meta)) {
  try {
    main(process.argv.slice(2));
  } catch (error) {
    console.error(`ready-gate: ${String(error.stderr || error.message).trim()}`);
    process.exit(1);
  }
}
