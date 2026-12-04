// The terminal command that merges only one reviewed commit, derived in one place: bin/ship publish writes it into the PR
// description and the Needs-you card; the review page carries no command (owner, 2026-12-04).
import { execFileSync } from 'node:child_process';
import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { repoSlug, shipConfig } from './config.mjs';
import { fill } from './review-link.mjs';

const git = (args) => execFileSync('git', args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();

/** software-factory's main checkout (SOFTWARE_FACTORY wins): the one holding this file, or its main checkout when this is a worktree. */
export function factoryCheckout(env = process.env) {
  if (env.SOFTWARE_FACTORY) return env.SOFTWARE_FACTORY;
  const here = dirname(dirname(fileURLToPath(import.meta.url)));
  try {
    return dirname(git(['-C', here, 'rev-parse', '--path-format=absolute', '--git-common-dir']));
  } catch {
    return here;
  }
}

/** owner/name of the origin remote of `top`, or null when it is not GitHub. */
export const originRepo = (top) => repoSlug(git(['-C', top, 'remote', 'get-url', 'origin']));

/** The command that merges `commit` of PR `pr` in `repo`: ship.json review.merge of the project at `top`, filled in. */
export function terminalCommand({ top, pr, commit, repo, env = process.env }) {
  const config = shipConfig(top);
  // The main checkout, not a worktree that is removed after the merge, so {root} still exists when the owner runs the command.
  const common = git(['-C', top, 'rev-parse', '--path-format=absolute', '--git-common-dir']);
  // SHIP_MAIN_CHECKOUT names the checkout on the machine that will merge, when this runs on another machine.
  return fill(config.merge, { pr, commit, repo, root: env.SHIP_MAIN_CHECKOUT || (common ? dirname(common) : top), factory: factoryCheckout(env) });
}
