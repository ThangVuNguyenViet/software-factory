#!/usr/bin/env node
// Lists every open, ready PR that has no local review page for its head commit (owner, 2026-11-12: every PR has a local review
// page, a file on this machine built from the PR's head sha; nothing is hosted). Draft PRs are exempt.
//
//   node ship/check-local-review.mjs [--repo OWNER/NAME] [--warn]
//
// For each open non-draft PR it looks for the review page (ship.json review.report and review.page) in each worktree of this
// repository that has the PR's branch checked out, then in this checkout, and accepts it only when the page is stamped for the PR's
// head sha. One REST call lists the PRs. Prints one line per PR and exits 1 when a ready PR lacks a page (0 with --warn, which only
// flags it). SHIP_GH replaces the gh binary.
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { isMain, reportFolder, repoSlug, shipConfig } from './config.mjs';
import { pageProblem } from './stamp.mjs';
import { join } from 'node:path';

/** Each worktree's path by the branch it has checked out, from `git worktree list --porcelain`. */
export function worktreesByBranch(porcelain) {
  const found = {};
  let path = '';
  for (const line of porcelain.split('\n')) {
    if (line.startsWith('worktree ')) path = line.slice('worktree '.length);
    if (line.startsWith('branch refs/heads/')) (found[line.slice('branch refs/heads/'.length)] ??= []).push(path);
  }
  return found;
}

/**
 * The verdict for each PR: {number, head, draft, page, problem}. `pages(branch)` lists the page files to try, in order; `problem(file,
 * sha)` says why a file does not show `sha`, or null when it does. A draft is exempt and gets no problem.
 */
export function verdicts(prs, pages, problem = pageProblem) {
  return prs.map((pr) => {
    const verdict = { number: pr.number, head: pr.head, draft: Boolean(pr.draft), page: null, problem: null };
    if (verdict.draft) return verdict;
    const reasons = [];
    for (const file of pages(pr.branch)) {
      const why = problem(file, pr.head);
      if (!why) return { ...verdict, page: file };
      reasons.push(why);
    }
    return { ...verdict, problem: reasons.find((why) => !/is missing/.test(why)) ?? `no local review page for ${pr.head}` };
  });
}

/** The open PRs as {number, branch, head, draft}, from GitHub's REST list of pulls. */
export const fromRest = (pulls) => pulls.map((pull) => ({ number: pull.number, branch: pull.head.ref, head: pull.head.sha, draft: Boolean(pull.draft) }));

function main(argv) {
  const sh = (command, args, cwd) => execFileSync(command, args, { encoding: 'utf8', cwd }).trim();
  const root = sh('git', ['rev-parse', '--show-toplevel']);
  const config = shipConfig(root);
  const repo = argv.includes('--repo') ? argv[argv.indexOf('--repo') + 1] : repoSlug(sh('git', ['remote', 'get-url', 'origin']));
  if (!repo) throw new Error('name the repository with --repo OWNER/NAME: the origin remote is not on GitHub.');
  const pulls = JSON.parse(sh(process.env.SHIP_GH || 'gh', ['api', '-X', 'GET', `repos/${repo}/pulls?state=open&per_page=100`, '--paginate']));
  const worktrees = worktreesByBranch(sh('git', ['worktree', 'list', '--porcelain']));
  const gitdir = (checkout) => sh('git', ['rev-parse', '--absolute-git-dir'], checkout);
  const pages = (branch) => [...new Set([...(worktrees[branch] ?? []), root])]
    .filter((checkout) => existsSync(checkout))
    .map((checkout) => join(reportFolder(config, branch, checkout, gitdir(checkout)), config.page));
  const results = verdicts(fromRest(pulls), pages);
  for (const result of results) {
    const state = result.draft ? 'draft, exempt' : result.page ? `ok: ${result.page}` : `MISSING: ${result.problem}`;
    console.log(`#${result.number} ${String(result.head).slice(0, 9)} ${state}`);
  }
  const missing = results.filter((result) => result.problem);
  if (missing.length) {
    console.error(`${missing.length} ready PR(s) have no local review page for their head commit: ${missing.map((result) => `#${result.number}`).join(' ')}. `
      + `Build one with ${config.build} in the PR's worktree.`);
    if (!argv.includes('--warn')) process.exit(1);
  }
}

if (isMain(import.meta)) {
  try {
    main(process.argv.slice(2));
  } catch (error) {
    console.error(`check-local-review: ${error.message}`);
    process.exit(2);
  }
}
