// Orchestrator, the default whenever AO_SESSION_ID is set: copies the review page and the images it links into this session's artifact folder, with
// the same relative paths so the links keep working, registers the copy with `ao artifact add`, and posts one
// `ao report --checkpoint --artifact` whose note carries the Merge link for this exact head, so the owner gets one clickable page with
// no model turn. Then the signed receipt beside the copy that ship/check-local-review.mjs requires. A page already inside the artifact
// folder is registered where it is. SHIP_AO replaces the ao binary; AO_ARTIFACT_DIR, else AO_DATA_DIR, names the folder.
import { copyFileSync, mkdirSync, rmSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, dirname, join, relative, resolve } from 'node:path';
import { writeReceipt } from '../stamp.mjs';

export const name = 'ao';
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
