// Orchestrator, the default whenever AO_SESSION_ID is set: copies the review page and the images it links into this session's artifact folder, with
// the same relative paths so the links keep working, registers the copy with `ao artifact add`, and posts one
// `ao report --checkpoint --artifact` whose note carries the Merge link for this exact head, so the owner gets one clickable page with
// no model turn. Then the signed receipt beside the copy that ship/check-local-review.mjs requires. A page already inside the artifact
// folder is registered where it is. SHIP_AO replaces the ao binary; AO_ARTIFACT_DIR, else AO_DATA_DIR, names the folder.
// It is also the AO harness's page registry (pageRegistry below), which ship/check-local-review.mjs and ship/ready-gate.mjs --local ask
// through ship/publishers/index.mjs when AO is the harness in use.
import { execFileSync } from 'node:child_process';
import { copyFileSync, mkdirSync, rmSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, dirname, join, relative, resolve } from 'node:path';
import { pageProblem, reportProblem, writeReceipt } from '../stamp.mjs';

export const name = 'ao';
/** The harness this publisher belongs to (loop/scripts/harness.py names it the same). */
export const harness = 'ao';
// Inside a session it wins over every other publisher, unless the project asks for local.
export const applies = (env, requested = '') => Boolean(env.AO_SESSION_ID) && requested !== 'local';

/** The session's artifact folder: AO_ARTIFACT_DIR when set, else <AO_DATA_DIR>/artifacts/<AO_SESSION_ID>. */
export function artifactDir(env) {
  if (env.AO_ARTIFACT_DIR) return resolve(env.AO_ARTIFACT_DIR);
  return join(env.AO_DATA_DIR || join(env.HOME || homedir(), '.ao', 'data'), 'artifacts', env.AO_SESSION_ID);
}

const inside = (file, folder) => {
  const path = relative(folder, file);
  return path !== '' && !path.startsWith('..') && !path.startsWith('/');
};

/** Copies `page` and `files` into the artifact folder (or leaves a page already there) and returns where the page now is. */
export function place(page, files, env) {
  const artifacts = artifactDir(env);
  if (inside(page, artifacts)) return page;
  // One folder per report folder, so a later round replaces the same file.
  const folder = join(artifacts, 'ship-review', basename(dirname(page)));
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  const where = join(folder, basename(page));
  copyFileSync(page, where);
  for (const [link, source] of Object.entries(files)) {
    mkdirSync(dirname(join(folder, link)), { recursive: true });
    copyFileSync(source, join(folder, link));
  }
  return where;
}

export function publish({ page, files, commit, pr, merge, env, run }) {
  if (commit && !merge) throw new Error(`${page} has no Merge link for ${commit.slice(0, 9)}`);
  const where = place(page, files, env);
  const ao = env.SHIP_AO || 'ao';
  run(ao, ['artifact', 'add', where]);
  const note = commit ? `Review page for ${commit}${pr ? ` (${pr})` : ''}. Merge this commit: ${merge}` : `Review page: ${where}`;
  run(ao, ['report', '--checkpoint', '--artifact', where, ...(pr ? ['--pr-created', pr] : []), '--note', note]);
  if (commit) writeReceipt(where, { head: commit, session: env.AO_SESSION_ID, merge });
  return { done: true, where };
}

/** publish.mjs's line for a page this publisher placed. */
export const reported = () => 'reported';

// The page registry: a page counts only when it is a registered artifact of the session that owns the PR (`ao session ls --json` names
// the session by PR number in the project; `ao session get <id> --json` lists its artifactFiles) and it carries, for the PR's head, what
// ship/stamp.mjs writes and signs and the receipt this publisher wrote when it reported the page. Every failure fails closed: no project
// named, no session owns the PR, the session registered no page, or `ao` cannot be read. The project is --project, else AO_PROJECT_ID,
// else ship.json review.project.

/** Why the page cannot stand for the PR at `head`: its stamp (stamp.mjs), then whether this publisher reported it to the session. */
export const pageAndReportProblem = (file, head, where) => pageProblem(file, head, where) ?? reportProblem(file, head);

const artifactsDir = (env) => join(env.AO_DATA_DIR || join(env.HOME || homedir(), '.ao', 'data'), 'artifacts');

/** The ids of the sessions of `project` that own PR `number`, from `ao session ls --json`. */
export function owners(listing, project, number) {
  return (listing?.data ?? []).filter((session) => session.projectId === project && (session.prs ?? []).some((pr) => Number(pr.number) === Number(number))).map((session) => session.id);
}

/**
 * Finds the registered page of a PR. `ao(args)` returns parsed JSON of one ao call. Returns {page, problem}: page is the artifact
 * file stamped for `head`, problem says why there is none. Every failure is a problem, never a pass.
 */
export function registeredPage({ repo, project, number, head, ao, listing, problem = pageAndReportProblem, dir = artifactsDir(process.env) }) {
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

/** One ao call, parsed. */
export function aoJson(args, env = process.env) {
  return JSON.parse(execFileSync(env.SHIP_AO || 'ao', args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }));
}

/** The lookup ({repo, number, head}) => {page, problem} for one run: the session list is read once, whatever the number of PRs. */
export function pageRegistry({ env = process.env, project = null } = {}) {
  let listing;
  const ao = (args) => (args[1] === 'ls' ? (listing ??= aoJson(args, env)) : aoJson(args, env));
  const named = project ?? env.AO_PROJECT_ID ?? null;
  return ({ repo, number, head }) => registeredPage({ repo, project: named, number, head, ao, dir: artifactsDir(env) });
}
