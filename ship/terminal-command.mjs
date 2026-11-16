// The terminal command that merges only one reviewed commit, derived in one place: bin/ship publish writes it into the PR
// description and bin/ship review-page puts the same text on the page, so the owner sees one command wherever they read.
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

const unescapeHtml = (text) => text.replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&quot;', '"').replaceAll('&#39;', "'").replaceAll('&amp;', '&');

/** The terminal commands a page shows: the text of each `<code class="command">`. */
export function pageCommands(html) {
  return [...String(html).matchAll(/<code\b[^>]*\bclass=["'][^"']*\bcommand\b[^"']*["'][^>]*>([\s\S]*?)<\/code>/gi)].map((m) => unescapeHtml(m[1]).trim());
}

/**
 * Why `html` does not show the terminal command that merges PR `pr` at `commit`, or null. The command must name the PR number and
 * may name no other full sha than `commit`; the page itself must name `commit`, so the owner sees which head the command merges.
 */
export function shipCommandProblem(html, pr, commit) {
  const commands = pageCommands(html);
  if (!commands.length) return `the page shows no terminal merge command (a <code class="command">): build it again with bin/ship review-page build --pr ${pr}`;
  const named = commands.filter((command) => new RegExp(`(?<![\\w-])${pr}(?![\\w-])`).test(command));
  if (!named.length) return `the terminal command on the page does not name PR ${pr}: ${commands[0]}`;
  const stale = named.find((command) => (command.match(/\b[0-9a-f]{40}\b/g) ?? []).some((sha) => sha !== commit));
  if (stale) return `the terminal command on the page names another commit than ${commit.slice(0, 9)}: ${stale}`;
  if (!String(html).includes(commit)) return `the page does not name the head commit ${commit}`;
  return null;
}
