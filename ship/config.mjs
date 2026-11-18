// The project's ship settings, read from the `review` block of its ship.json. Every ship script in this folder takes its names from
// here, so one copy serves every project and none of them names a project.
//
//   "review": {
//     "context": "ship/reviewed",     the commit status that says the review page shows that commit
//     "project": "<id>",              the harness project whose sessions register the review pages (its publisher may read its own)
//     "build": "<command>",           what builds the page, named in messages that ask for a new one
//     "publisher": "<name>",          the ship/publishers/ adapter to ask for; SHIP_PUBLISHER wins. Empty: the session's, else local
//     "skip": ["*.md", ...],          files whose change needs no code review (libexec/ship_review.py DEFAULT_SKIP when absent)
//     "effort": "medium",             the code reviewer's effort for this project's one review per head
//     "merge": "<command>",           the terminal command that merges only the reviewed commit, with {pr}, {commit}, {repo}, {root}
//                                     (the main checkout) and {factory} (software-factory's), so it runs from any folder; shown on the PR
//     "proseWords": 300,              the most words of prose a ship review page may carry (review/review-page.mjs)
//     "leadWords": 60,                the most words of prose before its first diagram or picture
//   }
//
// Every key is optional; the defaults are below. A misspelt key fails, so a setting is never silently ignored.
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

export const DEFAULTS = Object.freeze({
  context: 'ship/reviewed',
  project: null,
  build: "the project's ship procedure",
  publisher: '',
  // Read by libexec/ship_review.py, which owns their defaults; here so a project may set them without failing this check.
  skip: null,
  effort: 'medium',
  // Pinned to the reviewed head, so a later push cannot slip in, and through the SDLC merge gate and the loop's merge event (sf#165):
  // never a bare `gh pr merge`. A project with its own merge script names it (hackathon: scripts/ship/merge.mjs).
  merge: '{factory}/bin/ship merge {pr} --repo {repo} --commit {commit}',
  // A ship review page is few words, mostly visual (owner, 2026-11-15): review/review-page.mjs fails a page with more prose than
  // proseWords outside tables, code, captions and the head/ship block, or more than leadWords before its first visual.
  proseWords: 300,
  leadWords: 60,
});

/** The `review` block of `root`/ship.json with the defaults filled in. A missing ship.json gives the defaults. */
export function shipConfig(root = process.cwd()) {
  const file = join(root, 'ship.json');
  const review = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')).review ?? {} : {};
  for (const key of Object.keys(review)) {
    if (!(key in DEFAULTS)) throw new Error(`${file}: review.${key} is not a ship setting; the settings are ${Object.keys(DEFAULTS).join(', ')}.`);
  }
  return { ...DEFAULTS, ...review };
}

/** owner/name of a GitHub remote URL, or null when it is not GitHub. */
export function repoSlug(url) {
  const match = String(url).trim().match(/^(?:git@github\.com:|ssh:\/\/git@github\.com\/|https:\/\/github\.com\/)([\w.-]+\/[\w.-]+?)(?:\.git)?\/?$/);
  return match ? match[1] : null;
}

/** Whether this module was run as a script rather than imported. */
export const isMain = (meta) => Boolean(process.argv[1]) && meta.url === new URL(`file://${process.argv[1]}`).href;
