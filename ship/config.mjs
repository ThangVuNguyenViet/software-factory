// The project's ship settings, read from the `review` block of its ship.json. Every ship script in this folder takes its paths and
// names from here, so one copy serves every project and none of them names a project.
//
//   "review": {
//     "report": "{gitdir}/ship-report-files",    where a checkout keeps a branch's report folder: {gitdir} is the checkout's git
//                                                directory (where `bin/ship path` puts it), {branch} the branch as a slug; a
//                                                relative path is inside the checkout
//     "page": "review.html",                     the local review page inside that folder
//     "context": "ship/reviewed",                the commit status that says a review page shows that commit
//     "assets": "review-assets",                 the branch that holds the review images; it never merges
//     "build": "<command>",                      what builds the page, named in messages that ask for a new one
//     "procedure": ["<path>", ...]               the files the ship procedure runs or reads, scanned by provider-neutral.mjs
//   }
//
// Every key is optional; the defaults are below.
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

export const DEFAULTS = Object.freeze({
  report: '{gitdir}/ship-report-files',
  page: 'review.html',
  context: 'ship/reviewed',
  assets: 'review-assets',
  build: "the project's ship procedure",
  procedure: [],
});

/** The `review` block of `root`/ship.json with the defaults filled in. A missing ship.json gives the defaults. */
export function shipConfig(root = process.cwd()) {
  const file = join(root, 'ship.json');
  const review = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')).review ?? {} : {};
  for (const key of Object.keys(review)) {
    if (!(key in DEFAULTS)) throw new Error(`${file}: review.${key} is not a ship setting; the settings are ${Object.keys(DEFAULTS).join(', ')}.`);
  }
  if (review.procedure !== undefined && !(Array.isArray(review.procedure) && review.procedure.every((path) => typeof path === 'string'))) {
    throw new Error(`${file}: review.procedure must be a list of paths.`);
  }
  return { ...DEFAULTS, ...review };
}

/** A branch name as one path segment: every run of other characters becomes a dash. */
export const branchSlug = (branch) => branch.replace(/[^a-zA-Z0-9]+/g, '-').replace(/^-+|-+$/g, '');

/** The report folder of `branch` in the checkout at `checkout`, whose git directory is `gitdir`. */
export function reportFolder(config, branch, checkout = '', gitdir = join(checkout, '.git')) {
  const path = config.report.replaceAll('{branch}', branchSlug(branch));
  return path.includes('{gitdir}') ? path.replaceAll('{gitdir}', gitdir) : join(checkout, path);
}

/** owner/name of a GitHub remote URL, or null when it is not GitHub. */
export function repoSlug(url) {
  const match = String(url).trim().match(/^(?:git@github\.com:|ssh:\/\/git@github\.com\/|https:\/\/github\.com\/)([\w.-]+\/[\w.-]+?)(?:\.git)?\/?$/);
  return match ? match[1] : null;
}

/** Whether this module was run as a script rather than imported. */
export const isMain = (meta) => Boolean(process.argv[1]) && meta.url === new URL(`file://${process.argv[1]}`).href;
