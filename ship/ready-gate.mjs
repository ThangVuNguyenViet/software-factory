#!/usr/bin/env node
// No PR is ever a draft (owner, 2026-11-15: "I NEVER WANT ANY PR TO BE IN DRAFT"). On every push this gate marks a draft PR ready and
// checks whether a ready PR may merge as it is:
//   1. the review status (ship.json review.context, default ship/reviewed) is success on its current head; the publish step posts it
//      only after it checked the review page stamped for that head. With --local, a valid local receipt from libexec/ship-local for that
//      head (gate passed, signed on this machine, page unchanged; ship/receipt.mjs) counts the same, so GitHub need not be reachable;
//   2. every SDLC stage before review has its artifact (bin/sdlc check --gate ready);
//   3. with --local (on the reviewing machine), the PR's review page is registered and stamped for the head (ship/check-local-review.mjs);
//   4. bin/ship pr-ready says GitHub can merge it as it is (open, CLEAN). This gate calls it and never re-checks mergeability itself.
// A PR that fails one gets one comment per head naming what is missing; it never changes draft state except to leave draft.
//
//   node ship/ready-gate.mjs (--pr N | --all) [--repo OWNER/NAME] [--local [--project ID]] [--dry-run]
//
// The Mac runs it without --local on every opened, pushed, reopened and ready_for_review PR: the reactor's bin/ship local-ci on-push, from the
// default branch's copy (ship.json localCi.onPush); no GitHub Actions since 2026-11-13. --all checks every open PR. Prints one
// {"pr","head","action","reason"} JSON line per PR; action is keep, warn (something is missing) or ready (a draft marked ready).
// SHIP_GH replaces gh, SHIP_PR_READY bin/ship pr-ready, SHIP_AO the ao binary.
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { aoJson, registeredPage } from './check-local-review.mjs';
import { isMain, repoSlug, shipConfig } from './config.mjs';
import { receiptProblem } from './receipt.mjs';
import { sdlcProblem } from './sdlc.mjs';
import { getJson, ghCall, setDraft } from './github.mjs';

const warnMarker = (head) => `<!-- ship-ready-gate:warn ${head} -->`;
/** The one comment a PR that still lacks something gets per head. */
export const warnComment = (head, reason, context) => `${warnMarker(head)}\nNot ready to merge yet: ${reason}. `
  + `It stays open for review (no PR is ever a draft); publishing its review posts \`${context}\` on the head \`${head}\`.`;

const prReadyPath = () => process.env.SHIP_PR_READY || join(dirname(fileURLToPath(import.meta.url)), '..', 'libexec', 'pr-ready');

/**
 * What to do with a PR: keep, warn or ready, and why. A draft is always marked ready (owner, 2026-11-15), whatever it still lacks. `statuses` are the head's statuses, newest first, as GitHub lists them;
 * `local()` is the registered page check, {page, problem}, asked only with --local; `mergeable(page)` is bin/ship pr-ready's answer,
 * {ok, reason}. Each is asked only when the checks before it passed.
 */
export function readyVerdict({ draft, head, statuses, context, mergeable, local = null, receipt = null, sdlc = null }) {
  const latest = statuses.find((status) => status.context === context);
  let problem = null;
  let page = null;
  // The local receipt (libexec/ship-local) stands in for the GitHub status, so a billing-blocked Actions or an API outage never blocks a PR.
  const localWhy = receipt ? receipt() : 'no local receipt checked';
  if (latest?.state !== 'success' && localWhy) {
    problem = latest ? `\`${context}\` is ${latest.state} on ${head}, not success` : `no \`${context}\` on ${head}`;
    if (receipt) problem += `, and ${localWhy}`;
  }
  // Every stage of the SDLC before ready has its artifact (sdlc/sdlc.json): ticket, research, map, linked review page, ship command.
  if (!problem && sdlc) problem = sdlc();
  if (!problem && local) ({ page, problem } = local());
  // bin/ship pr-ready refuses any draft, so a draft is only asked once it is marked ready (the next push or --all run).
  if (!problem && !draft) {
    const answer = mergeable(page);
    if (!answer.ok) problem = answer.reason;
  }
  if (draft) return problem ? { action: 'ready', reason: `no PR is a draft; still missing: ${problem}`, missing: problem } : { action: 'ready', reason: `reviewed at ${head}` };
  return problem ? { action: 'warn', reason: problem } : { action: 'keep', reason: `reviewed at ${head}` };
}

/** bin/ship pr-ready's answer as {ok, reason}. Anything but exit 0, a missing script included, is not ready. */
export function askPrReady(repo, number, page, run = execFileSync) {
  const bin = prReadyPath();
  if (run === execFileSync && !existsSync(bin)) return { ok: false, reason: `${bin} is missing, so whether it merges cleanly is unknown` };
  try {
    const said = run(bin, [repo, String(number), ...(page ? ['--page', page] : []), '--timeout', '30'], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
    return { ok: true, reason: String(said).trim() };
  } catch (problem) {
    const said = `${problem.stderr ?? ''}${problem.stdout ?? ''}`.trim().split('\n').pop();
    return { ok: false, reason: said || `bin/ship pr-ready exited ${problem.status}` };
  }
}

function gate(repo, pull, options, config) {
  const head = pull.head.sha;
  if (pull.state !== 'open') return { pr: pull.number, head, action: 'keep', reason: pull.merged_at ? 'merged' : pull.state };
  const statuses = getJson(`repos/${repo}/commits/${head}/statuses?per_page=100`);
  const local = options.local ? () => registeredPage({ repo, project: options.project, number: pull.number, head, ao: options.ao }) : null;
  const verdict = readyVerdict({
    draft: pull.draft, head, statuses, context: config.context, local,
    receipt: options.local ? () => receiptProblem(repo, pull.number, head) : null,
    mergeable: (page) => askPrReady(repo, pull.number, page),
    // The gate and the reviewed head are checked above, from the status or the local receipt.
    sdlc: () => sdlcProblem(repo, pull.number, 'ready', ['gate', 'reviewed']),
  });
  if (options.dry) return { pr: pull.number, head, ...verdict };
  if (verdict.action === 'ready') setDraft(pull.node_id, false);
  const problem = verdict.action === 'warn' ? verdict.reason : verdict.missing;
  if (problem) {
    // One comment per head naming what is missing; the PR stays open for review.
    const comments = getJson(`repos/${repo}/issues/${pull.number}/comments?per_page=100`) ?? [];
    if (!comments.some((comment) => String(comment.body).includes(warnMarker(head)))) {
      ghCall(['api', '-X', 'POST', `repos/${repo}/issues/${pull.number}/comments`, '-f', `body=${warnComment(head, problem, config.context)}`]);
    }
  }
  return { pr: pull.number, head, ...verdict };
}

function main(argv) {
  const value = (flag) => (argv.includes(flag) ? argv[argv.indexOf(flag) + 1] : undefined);
  if (!argv.includes('--pr') === !argv.includes('--all')) {
    console.error('usage: node ship/ready-gate.mjs (--pr N | --all) [--repo OWNER/NAME] [--local [--project ID]] [--dry-run]');
    process.exit(2);
  }
  const root = execFileSync('git', ['rev-parse', '--show-toplevel'], { encoding: 'utf8' }).trim();
  const config = shipConfig(root);
  const repo = value('--repo') ?? repoSlug(execFileSync('git', ['remote', 'get-url', 'origin'], { encoding: 'utf8' }));
  if (!repo) throw new Error('name the repository with --repo OWNER/NAME: the origin remote is not on GitHub.');
  let listing;
  const options = {
    local: argv.includes('--local'), dry: argv.includes('--dry-run'),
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
