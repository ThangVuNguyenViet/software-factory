#!/usr/bin/env node
// Keeps a PR a draft until it is reviewed (owner, 2026-11-12). A PR may be ready only when
//   1. the review status (ship.json review.context, default ship/reviewed) is success on its current head; the publish step posts it
//      only after it checked the review page stamped for that head. With --local, a valid local receipt from bin/ship-local for that
//      head (gate passed, signed on this machine, page unchanged; ship/receipt.mjs) counts the same, so GitHub need not be reachable;
//   2. bin/pr-ready says GitHub can merge it as it is (open, CLEAN). This gate calls it and never re-checks mergeability itself;
//   3. with --local (on the reviewing machine), the PR's review page is a registered artifact of the session that owns the PR and
//      carries, signed by ship/stamp.mjs on this machine, the head sha, the PR link, the local Merge link for that sha and the gate
//      passed on it (ship/check-local-review.mjs). It fails closed: a page that is missing, unregistered, hand-written, edited after
//      stamping or for another commit, or an Orchestrator that cannot be read, sends the PR back to draft, naming what is missing.
// Without GitHub Pro nothing blocks Merge or the Ready button, so a ready PR that fails any of them goes back to draft with a comment
// saying why, once SHIP_REVIEWED_ENFORCE=1. Until then (the default) it only comments, once per head, and changes no draft state:
// nothing on the default branch posts the review status yet, so enforcing now would send every ready PR to draft. With --promote a draft that passes all of them is marked ready, which is how a reviewed PR leaves draft.
//
//   node ship/ready-gate.mjs (--pr N | --all) [--repo OWNER/NAME] [--local [--project ID]] [--promote] [--dry-run]
//
// The Mac runs it without --local on every opened, pushed, reopened and ready_for_review PR: the reactor's bin/local-ci on-push, from the
// default branch's copy (ship.json localCi.onPush); no GitHub Actions since 2026-11-13. --all checks every open PR. Prints one {"pr","head","action","reason"} JSON line per PR; action is keep, draft,
// warn (draft, while enforcement is off) or ready. SHIP_GH replaces gh, SHIP_PR_READY bin/pr-ready, SHIP_AO the ao binary.
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { aoJson, registeredPage } from './check-local-review.mjs';
import { isMain, repoSlug, shipConfig } from './config.mjs';
import { receiptProblem } from './receipt.mjs';
import { sdlcProblem } from './sdlc.mjs';
import { draftComment, enforcing, getJson, ghCall, setDraft } from './github.mjs';

export { draftComment, enforcing };

const warnMarker = (head) => `<!-- ship-ready-gate:warn ${head} -->`;
/** The one comment a failing PR gets per head while enforcement is off. */
export const warnComment = (head, reason, context) => `${warnMarker(head)}\nNot ready to merge yet: ${reason}. This PR stays as it is for now; `
  + `once enforcement is on, a ready PR without \`${context}\` on its head \`${head}\` goes back to draft.`;

const prReadyPath = () => process.env.SHIP_PR_READY || join(dirname(fileURLToPath(import.meta.url)), '..', 'bin', 'pr-ready');

/**
 * What to do with a PR: keep, draft or ready, and why. `statuses` are the head's statuses, newest first, as GitHub lists them;
 * `local()` is the registered page check, {page, problem}, asked only with --local; `mergeable(page)` is bin/pr-ready's answer,
 * {ok, reason}. Each is asked only when the checks before it passed.
 */
export function readyVerdict({ draft, head, statuses, context, mergeable, local = null, promote = false, receipt = null, sdlc = null }) {
  const latest = statuses.find((status) => status.context === context);
  let problem = null;
  let page = null;
  // The local receipt (bin/ship-local) stands in for the GitHub status, so a billing-blocked Actions or an API outage never blocks a PR.
  const localWhy = receipt ? receipt() : 'no local receipt checked';
  if (latest?.state !== 'success' && localWhy) {
    problem = latest ? `\`${context}\` is ${latest.state} on ${head}, not success` : `no \`${context}\` on ${head}`;
    if (receipt) problem += `, and ${localWhy}`;
  }
  // Every stage of the SDLC before ready has its artifact (sdlc/sdlc.json): ticket, research, map, linked review page, ship command.
  if (!problem && sdlc) problem = sdlc();
  if (!problem && local) ({ page, problem } = local());
  if (!problem) {
    const answer = mergeable(page);
    if (!answer.ok) problem = answer.reason;
  }
  if (draft) return problem || !promote ? { action: 'keep', reason: problem ? `draft: ${problem}` : 'draft' } : { action: 'ready', reason: `reviewed at ${head}` };
  return problem ? { action: 'draft', reason: problem } : { action: 'keep', reason: `reviewed at ${head}` };
}

/** bin/pr-ready's answer as {ok, reason}. Anything but exit 0, a missing script included, is not ready. */
export function askPrReady(repo, number, page, run = execFileSync) {
  const bin = prReadyPath();
  if (run === execFileSync && !existsSync(bin)) return { ok: false, reason: `${bin} is missing, so whether it merges cleanly is unknown` };
  try {
    const said = run(bin, [repo, String(number), ...(page ? ['--page', page] : []), '--timeout', '30'], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
    return { ok: true, reason: String(said).trim() };
  } catch (problem) {
    const said = `${problem.stderr ?? ''}${problem.stdout ?? ''}`.trim().split('\n').pop();
    return { ok: false, reason: said || `bin/pr-ready exited ${problem.status}` };
  }
}

function gate(repo, pull, options, config) {
  const head = pull.head.sha;
  if (pull.state !== 'open') return { pr: pull.number, head, action: 'keep', reason: pull.merged_at ? 'merged' : pull.state };
  const statuses = getJson(`repos/${repo}/commits/${head}/statuses?per_page=100`);
  const local = options.local ? () => registeredPage({ repo, project: options.project, number: pull.number, head, ao: options.ao }) : null;
  const verdict = readyVerdict({
    draft: pull.draft, head, statuses, context: config.context, local, promote: options.promote,
    receipt: options.local ? () => receiptProblem(repo, pull.number, head) : null,
    mergeable: (page) => askPrReady(repo, pull.number, page),
    // The gate and the reviewed head are checked above, from the status or the local receipt.
    sdlc: () => sdlcProblem(repo, pull.number, 'ready', ['gate', 'reviewed']),
  });
  if (verdict.action === 'draft' && !options.enforce) {
    // Warn only until the publish step posts the review status on main: one comment per head, no draft change.
    const warned = { ...verdict, action: 'warn' };
    if (options.dry) return { pr: pull.number, head, ...warned };
    const comments = getJson(`repos/${repo}/issues/${pull.number}/comments?per_page=100`) ?? [];
    if (!comments.some((comment) => String(comment.body).includes(warnMarker(head)))) {
      ghCall(['api', '-X', 'POST', `repos/${repo}/issues/${pull.number}/comments`, '-f', `body=${warnComment(head, verdict.reason, config.context)}`]);
    }
    return { pr: pull.number, head, ...warned };
  }
  if (!options.dry && verdict.action === 'draft') {
    setDraft(pull.node_id, true);
    ghCall(['api', '-X', 'POST', `repos/${repo}/issues/${pull.number}/comments`, '-f', `body=${draftComment(head, verdict.reason, config.context)}`]);
  }
  if (!options.dry && verdict.action === 'ready') setDraft(pull.node_id, false);
  return { pr: pull.number, head, ...verdict };
}

function main(argv) {
  const value = (flag) => (argv.includes(flag) ? argv[argv.indexOf(flag) + 1] : undefined);
  if (!argv.includes('--pr') === !argv.includes('--all')) {
    console.error('usage: node ship/ready-gate.mjs (--pr N | --all) [--repo OWNER/NAME] [--local [--project ID]] [--promote] [--dry-run]');
    process.exit(2);
  }
  const root = execFileSync('git', ['rev-parse', '--show-toplevel'], { encoding: 'utf8' }).trim();
  const config = shipConfig(root);
  const repo = value('--repo') ?? repoSlug(execFileSync('git', ['remote', 'get-url', 'origin'], { encoding: 'utf8' }));
  if (!repo) throw new Error('name the repository with --repo OWNER/NAME: the origin remote is not on GitHub.');
  let listing;
  const options = {
    local: argv.includes('--local'), promote: argv.includes('--promote'), dry: argv.includes('--dry-run'), enforce: enforcing(),
    project: value('--project') ?? process.env.AO_PROJECT_ID ?? config.project,
    ao: (args) => (args[1] === 'ls' ? (listing ??= aoJson(args)) : aoJson(args)),
  };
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
