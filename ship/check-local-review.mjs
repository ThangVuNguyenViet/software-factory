#!/usr/bin/env node
// Lists every open, ready PR that links no published review page for its head commit (owner, 2026-11-13: every PR
// for review links its published review page; this overrides 2026-11-12's "nothing is hosted"). No PR is ever a draft (owner, 2026-11-15), so every open PR is checked.
// Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): it only lists them and always exits 0; --warn is accepted and is now the default.
//
//   node ship/check-local-review.mjs [--repo OWNER/NAME] [--warn]
//
// The review-link block bin/ship publish --record writes at the top of the description (ship/review-link.mjs), naming the head sha, is the
// review from any harness. Without it the PR is flagged; the lines below say what else is checked, to name what is missing.
// A valid local receipt from libexec/ship-local for the head (ship/receipt.mjs) counts when the description has no such block, with no
// harness or GitHub call beyond the PR list. The line names the missing element. The page itself opens beside the run in Pane
// (`runpane panels open`), and `bin/ship publish --record` writes its link into the PR.
//
// One REST call lists the PRs. Prints one line per PR, flagging a ready PR that lacks a page, and exits 0.
// It changes no PR. SHIP_GH replaces gh.
import { execFileSync } from 'node:child_process';
import { isMain, repoSlug, shipConfig } from './config.mjs';
import { ghCall } from './github.mjs';
import { receiptFile, receiptProblem } from './receipt.mjs';
import { linkedPage, linkProblem } from './review-link.mjs';

/** The open PRs as {number, branch, head, draft, nodeId}, from GitHub's REST list of pulls. */
export const fromRest = (pulls) => pulls.map((pull) => ({ number: pull.number, branch: pull.head.ref, head: pull.head.sha, draft: Boolean(pull.draft), nodeId: pull.node_id, body: pull.body ?? '' }));

/** The verdict for each open PR, draft or not: {number, head, page, problem}. `find(pr)` judges the PR without a linked page. */
export function verdicts(prs, find) {
  return prs.map((pr) => ({ number: pr.number, head: pr.head, nodeId: pr.nodeId, page: null, problem: null, ...find(pr) }));
}

/**
 * A ready PR's verdict from its description first: the published review page it links for its head is the review, from any harness.
 * Without one, `fallback()` (receipt or registered page) decides, and a pass there still reports the missing link as the problem
 * unless `strictLink` is false.
 */
export function linkedVerdict(pr, fallback, strictLink = true) {
  const missing = linkProblem(pr.body, pr.head);
  if (!missing) return { page: linkedPage(pr.body).link, problem: null };
  const other = fallback();
  if (other.problem) return { page: null, problem: `${missing}; ${other.problem}` };
  return strictLink ? { page: null, problem: `${missing} (open the page with runpane panels open, then run bin/ship publish --record --pr ${pr.number} --commit ${pr.head} --link <page url>)` } : other;
}

function main(argv) {
  const value = (flag) => (argv.includes(flag) ? argv[argv.indexOf(flag) + 1] : undefined);
  const root = execFileSync('git', ['rev-parse', '--show-toplevel'], { encoding: 'utf8' }).trim();
  const config = shipConfig(root);
  const repo = value('--repo') ?? repoSlug(execFileSync('git', ['remote', 'get-url', 'origin'], { encoding: 'utf8' }));
  if (!repo) throw new Error('name the repository with --repo OWNER/NAME: the origin remote is not on GitHub.');
  const prs = fromRest(JSON.parse(ghCall(['api', '-X', 'GET', `repos/${repo}/pulls?state=open&per_page=100`, '--paginate'])));
  // The owner reviews from the page the PR links (owner, 2026-11-13), so a ready PR needs the review-link block bin/ship publish --record
  // writes, naming its head. A PR without one is judged by its local receipt (libexec/ship-local); a PR that passes only that is listed
  // with what is missing.
  const results = verdicts(prs, (pr) => linkedVerdict(pr, () => {
    const problem = receiptProblem(repo, pr.number, pr.head);
    return problem === null ? { page: receiptFile(repo, pr.number, pr.head), problem: null } : { page: null, problem };
  }));
  for (const result of results) {
    const state = result.page ? `ok: ${result.page}` : `MISSING: ${result.problem}`;
    console.log(`#${result.number} ${String(result.head).slice(0, 9)} ${state}`);
  }
  const missing = results.filter((result) => result.problem);
  if (!missing.length) return;
  console.error(`${missing.length} open PR(s) link no published review page for their head commit: ${missing.map((result) => `#${result.number}`).join(' ')}. `
    + `Build one with ${config.build}, open it with runpane panels open, and link it with bin/ship publish --record --pr <n> --commit <head> --link <page url>.`);
  // Advisory: the list above is the whole result.
}

if (isMain(import.meta)) {
  try {
    main(process.argv.slice(2));
  } catch (error) {
    console.error(`check-local-review: ${String(error.stderr || error.message).trim()}`);
    process.exit(2);
  }
}
