#!/usr/bin/env node
// Lists every open, ready PR that links no published review page for its head commit, and fails on one (owner, 2026-11-13: every PR
// for review links its published review page; this overrides 2026-11-12's "nothing is hosted"). Drafts are exempt.
//
//   node ship/check-local-review.mjs [--repo OWNER/NAME] [--project ID] [--warn] [--to-draft]
//
// The review-link block bin/ship-publish writes at the top of the description (ship/review-link.mjs), naming the head sha, is the
// review from any harness. Without it the PR fails; the lines below say what else is checked, to name what is missing.
// A valid local receipt from bin/ship-local for the head (ship/receipt.mjs) counts first, with no Orchestrator or GitHub call beyond the
// PR list. Otherwise a page counts only when it is a registered artifact of the Orchestrator session that owns the PR (`ao session ls --json` names the
// session by PR number in the project; `ao session get <id> --json` lists its artifactFiles) and it carries, for the PR's head sha,
// what ship/stamp.mjs writes and signs: the head sha, the PR link, the local Merge link for that sha and the gate passed on it, and
// ship/publish.mjs reported it to that session's thread with the Merge link (its signed receipt, PAGE.reported.json). A hand-written,
// later edited or unreported page fails. Anything else fails closed too: no session owns the PR, the session registered no page, or
// `ao` cannot be read. The failure names the missing element. The project is --project, else AO_PROJECT_ID, else ship.json review.project.
//
// One REST call lists the PRs. Prints one line per PR and exits 1 when a ready PR lacks a page (0 with --warn, which only flags it).
// --to-draft turns each such PR back into a draft with a comment saying why: CI cannot see this machine's files, so this is the half
// of the rule that ship/ready-gate.mjs in CI cannot do. It acts only with SHIP_REVIEWED_ENFORCE=1, like the ready gate. SHIP_GH replaces gh, SHIP_AO the ao binary; AO_DATA_DIR is AO's data folder.
import { execFileSync } from 'node:child_process';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { isMain, repoSlug, shipConfig } from './config.mjs';
import { draftComment, enforcing, ghCall, setDraft } from './github.mjs';
import { receiptFile, receiptProblem } from './receipt.mjs';
import { linkedPage, linkProblem } from './review-link.mjs';
import { pageProblem, reportProblem } from './stamp.mjs';

/** Why the page cannot stand for the PR at `head`: its stamp (stamp.mjs), then whether ship/publish.mjs reported it to the session. */
export const pageAndReportProblem = (file, head, where) => pageProblem(file, head, where) ?? reportProblem(file, head);

const artifactsDir = () => join(process.env.AO_DATA_DIR || join(homedir(), '.ao', 'data'), 'artifacts');

/** The open PRs as {number, branch, head, draft, nodeId}, from GitHub's REST list of pulls. */
export const fromRest = (pulls) => pulls.map((pull) => ({ number: pull.number, branch: pull.head.ref, head: pull.head.sha, draft: Boolean(pull.draft), nodeId: pull.node_id, body: pull.body ?? '' }));

/** The ids of the sessions of `project` that own PR `number`, from `ao session ls --json`. */
export function owners(listing, project, number) {
  return (listing?.data ?? []).filter((session) => session.projectId === project && (session.prs ?? []).some((pr) => Number(pr.number) === Number(number))).map((session) => session.id);
}

/**
 * Finds the registered page of a PR. `ao(args)` returns parsed JSON of one ao call. Returns {page, problem}: page is the artifact
 * file stamped for `head`, problem says why there is none. Every failure is a problem, never a pass.
 */
export function registeredPage({ repo, project, number, head, ao, listing, problem = pageAndReportProblem, dir = artifactsDir() }) {
  if (!project) return { page: null, problem: 'no Orchestrator project is named (--project, AO_PROJECT_ID or ship.json review.project)' };
  let sessions;
  try {
    sessions = owners(listing ?? ao(['session', 'ls', '--json']), project, number);
  } catch (error) {
    return { page: null, problem: `Orchestrator's sessions could not be read (${String(error.message).split('\n')[0]})` };
  }
  if (!sessions.length) return { page: null, problem: `no ${project} session owns PR ${number}, so no page is registered for it` };
  const reasons = [];
  for (const id of sessions) {
    let files;
    try {
      files = ao(['session', 'get', id, '--json'])?.session?.artifactFiles ?? [];
    } catch (error) {
      reasons.push(`session ${id} could not be read (${String(error.message).split('\n')[0]})`);
      continue;
    }
    const pages = files.filter((file) => file.kind === 'html' || /\.html?$/.test(file.path)).map((file) => join(dir, id, file.path));
    if (!pages.length) reasons.push(`session ${id} registered no review page as an artifact`);
    for (const page of pages) {
      const why = problem(page, head, { repo, pr: number });
      if (!why) return { page, problem: null };
      reasons.push(why);
    }
  }
  return { page: null, problem: reasons.find((why) => !/is missing|registered no review page/.test(why)) ?? reasons[0] };
}

/** The verdict for each PR: {number, head, draft, page, problem}. `find(pr)` is registeredPage for that PR. Drafts are exempt. */
export function verdicts(prs, find) {
  return prs.map((pr) => {
    const verdict = { number: pr.number, head: pr.head, draft: pr.draft, nodeId: pr.nodeId, page: null, problem: null };
    return pr.draft ? verdict : { ...verdict, ...find(pr) };
  });
}

/** Turns each ready PR that has a problem back into a draft and comments why. Returns the PR numbers it moved. */
export function toDraft(results, repo, context, call = ghCall) {
  const moved = [];
  for (const result of results.filter((item) => item.problem)) {
    setDraft(result.nodeId, true, call);
    call(['api', '-X', 'POST', `repos/${repo}/issues/${result.number}/comments`, '-f',
      `body=${draftComment(result.head, `this machine has no registered review page for it (${result.problem})`, context)}`]);
    moved.push(result.number);
  }
  return moved;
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
  return strictLink ? { page: null, problem: `${missing} (run bin/ship-publish --pr ${pr.number} --commit ${pr.head} --page <page>)` } : other;
}

/** One ao call, parsed. */
export function aoJson(args) {
  return JSON.parse(execFileSync(process.env.SHIP_AO || 'ao', args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }));
}

function main(argv) {
  const value = (flag) => (argv.includes(flag) ? argv[argv.indexOf(flag) + 1] : undefined);
  const root = execFileSync('git', ['rev-parse', '--show-toplevel'], { encoding: 'utf8' }).trim();
  const config = shipConfig(root);
  const repo = value('--repo') ?? repoSlug(execFileSync('git', ['remote', 'get-url', 'origin'], { encoding: 'utf8' }));
  if (!repo) throw new Error('name the repository with --repo OWNER/NAME: the origin remote is not on GitHub.');
  const project = value('--project') ?? process.env.AO_PROJECT_ID ?? config.project;
  const prs = fromRest(JSON.parse(ghCall(['api', '-X', 'GET', `repos/${repo}/pulls?state=open&per_page=100`, '--paginate'])));
  let listing;
  const ao = (args) => (args[1] === 'ls' ? (listing ??= aoJson(args)) : aoJson(args));
  // The owner reviews from the published page (owner, 2026-11-13), so a ready PR needs the review-link block bin/ship-publish writes,
  // naming its head, whatever harness published it. A PR without one is judged as before: a valid local receipt (bin/ship-local), else
  // a page registered in an Orchestrator session; a PR that passes only those is listed with what is missing.
  const results = verdicts(prs, (pr) => linkedVerdict(pr, () => (receiptProblem(repo, pr.number, pr.head) === null
    ? { page: receiptFile(repo, pr.number, pr.head), problem: null }
    : registeredPage({ repo, project, number: pr.number, head: pr.head, ao }))));
  for (const result of results) {
    const state = result.draft ? 'draft, exempt' : result.page ? `ok: ${result.page}` : `MISSING: ${result.problem}`;
    console.log(`#${result.number} ${String(result.head).slice(0, 9)} ${state}`);
  }
  const missing = results.filter((result) => result.problem);
  if (!missing.length) return;
  if (argv.includes('--to-draft') && !enforcing()) {
    console.error('SHIP_REVIEWED_ENFORCE is not 1, so --to-draft only lists them; no PR changes state.');
    if (!argv.includes('--warn')) process.exit(1);
    return;
  }
  if (argv.includes('--to-draft')) {
    const moved = toDraft(missing, repo, config.context);
    console.error(`Back to draft, with a comment on each: ${moved.map((number) => `#${number}`).join(' ')}.`);
    return;
  }
  console.error(`${missing.length} ready PR(s) link no published review page for their head commit: ${missing.map((result) => `#${result.number}`).join(' ')}. `
    + `Build one with ${config.build}, stamp it with node ship/stamp.mjs --report <report> --page <page>, and publish it with bin/ship-publish --pr <n> --commit <head> --page <page>, which links it on the PR from any harness.`);
  if (!argv.includes('--warn')) process.exit(1);
}

if (isMain(import.meta)) {
  try {
    main(process.argv.slice(2));
  } catch (error) {
    console.error(`check-local-review: ${String(error.stderr || error.message).trim()}`);
    process.exit(2);
  }
}
