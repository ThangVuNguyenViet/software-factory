#!/usr/bin/env node
// The one publish step of a ship review, the same call from every harness (owner, 2026-11-13: the factory is harness-agnostic; the
// publish step had become a hand step while one harness was the board). bin/ship publish runs it.
//
//   bin/ship publish --pr N --commit SHA --page FILE [--report DIR] [--repo OWNER/NAME] [--dry-run]
//   bin/ship publish --record --pr N --commit SHA --link URL [--report DIR] [--repo OWNER/NAME] [--dry-run]
//
// Publish: refuses a page that does not name SHA, or a PR whose head is not SHA. Publishes FILE through ship/publishers/, which picks
// the adapter for the harness it runs in. When the adapter returns a link, it records it at once (below). When the harness can only
// publish through a tool its agent calls, it prints that one call and the --record command to run with the link the call returns:
// the agent makes the call and runs the command, and writes nothing else.
// Record: writes the review-link block (ship/review-link.mjs) at the top of the PR description: the link, the commit, the terminal
// command that merges only that commit (ship.json review.merge). No gate is shown (owner, 2026-11-20).
//
// Prints one JSON object: {"pr","commit","publisher","link","call","record","merge_command","recorded"}. `call` is null or
// {tool, file_path, files, capabilities}; `record` the command to run with the link when `call` is set. Every GitHub call is REST.
// SHIP_GH replaces the gh binary.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { proseProblems } from '../review/review-page.mjs';
import { isMain, repoSlug, shipConfig } from './config.mjs';
import { publishWith } from './publishers/index.mjs';
import { pageBlock, withPageBlock } from './review-link.mjs';
import { factoryCheckout, shipCommandProblem, terminalCommand } from './terminal-command.mjs';

export { factoryCheckout };

const gh = (args, input) => execFileSync(process.env.SHIP_GH || 'gh', args, { encoding: 'utf8', input }).trim();
const git = (args) => execFileSync('git', args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();

/** Why `page` cannot be published at all, or null: the sha is not a full commit, or there is no page. Nothing else refuses a page. */
export function pageProblem(page, commit) {
  if (!/^[0-9a-f]{40}$/.test(String(commit))) return `--commit must be the full 40-character sha, not ${commit}`;
  if (!page || !existsSync(page)) return `the page ${page} is missing`;
  return null;
}

/**
 * What a page lacks, as notes printed on stderr and never a refusal (owner, 2026-11-20): it does not name `commit`, it carries more
 * prose than review/review-page.mjs's rule (`budget` from ship.json), it has no Brief coverage block in a repository that keeps a
 * brief ledger, or a page with `pr` does not show the terminal command for it.
 */
export function pageNotes(page, commit, pr, budget = {}, root = gitTop()) {
  const html = readFileSync(page, 'utf8');
  const notes = [];
  if (!html.includes(commit)) notes.push(`the page ${page} does not name ${commit}`);
  notes.push(...proseProblems(page, html, budget));
  if (pr && root && existsSync(join(root, 'requirements')) && !html.includes('data-brief-coverage')) {
    notes.push(`the page has no Brief coverage block, and this repository keeps a brief ledger (bin/ship review-page build --pr ${pr} --covers <rows>)`);
  }
  const command = pr ? shipCommandProblem(html, pr, commit) : null;
  if (command) notes.push(command);
  return notes;
}

/** The checkout's top folder, or null outside one. */
function gitTop() {
  try {
    return git(['rev-parse', '--show-toplevel']);
  } catch {
    return null;
  }
}

/** The --record command for a link an agent gets back from its harness's tool. */
const BIN = `${resolve(dirname(fileURLToPath(import.meta.url)), '..', 'bin', 'ship')} publish`;
export const recordCommand = ({ pr, commit, report, repo }) => [BIN, '--record', '--pr', pr, '--commit', commit, '--link', '<link>',
  ...(report ? ['--report', report] : []), ...(repo ? ['--repo', repo] : [])].join(' ');

/** Writes the block for `link` into PR `pr` of `repo`. Returns {recorded, body}. */
export function record({ repo, pr, commit, link, merge, dry = false, call = gh }) {
  const pull = JSON.parse(call(['api', '-X', 'GET', `repos/${repo}/pulls/${pr}`]));
  if (pull.head?.sha !== commit) throw new Error(`PR ${pr}'s head is ${String(pull.head?.sha).slice(0, 9)}, not ${commit.slice(0, 9)}: review the head again`);
  const body = withPageBlock(pull.body ?? '', pageBlock({ link, commit, merge }));
  if (dry) return { recorded: false, body };
  if (body !== (pull.body ?? '')) call(['api', '-X', 'PATCH', `repos/${repo}/pulls/${pr}`, '--input', '-'], JSON.stringify({ body }));
  return { recorded: true, body };
}

/** The whole step, for argv. `env`, `run` and `call` stand in for the process, the publisher's commands and gh in tests. */
export function main(argv, { env = process.env, run, call = gh, root } = {}) {
  const value = (flag) => (argv.includes(flag) ? argv[argv.indexOf(flag) + 1] : undefined);
  const pr = value('--pr');
  const commit = value('--commit');
  if (!/^\d+$/.test(String(pr)) || !commit) throw new Error('usage: bin/ship publish --pr N --commit SHA (--page FILE | --record --link URL) [--report DIR] [--repo OWNER/NAME]');
  const top = root ?? git(['rev-parse', '--show-toplevel']);
  const config = shipConfig(top);
  const repo = value('--repo') ?? repoSlug(git(['-C', top, 'remote', 'get-url', 'origin']));
  if (!repo) throw new Error('name the repository with --repo OWNER/NAME: the origin remote is not on GitHub.');
  const page = value('--page') ? resolve(value('--page')) : null;
  const report = value('--report') ?? (page ? dirname(page) : undefined);
  const merge = terminalCommand({ top, pr, commit, repo, env });
  const out = { pr: String(pr), commit, publisher: null, link: null, call: null, record: null, merge_command: merge, recorded: false };
  const dry = argv.includes('--dry-run');
  if (argv.includes('--record')) {
    const link = value('--link');
    if (!link || link === '<link>') throw new Error('--record needs --link URL, the link the publish call returned');
    return { ...out, link, recorded: record({ repo, pr, commit, link, merge, dry, call }).recorded };
  }
  const problem = pageProblem(page, commit);
  if (problem) throw new Error(problem);
  for (const note of pageNotes(page, commit, pr, { proseWords: config.proseWords, leadWords: config.leadWords })) console.error(`ship-publish: note: ${note}`);
  const prUrl = `https://github.com/${repo}/pull/${pr}`;
  const { publisher, result } = publishWith({ page, commit, pr: prUrl, merge, requested: config.publisher, env, ...(run ? { run } : {}) });
  if (!result.done) {
    const handed = result.tool ? { tool: result.tool, file_path: result.file_path ?? page, files: result.files ?? {}, capabilities: result.capabilities ?? {} } : null;
    return { ...out, publisher, call: handed, record: handed ? recordCommand({ pr, commit, report, repo: value('--repo') }) : null };
  }
  // local leaves the page where it is: nothing the owner can open from the PR, so nothing is recorded and the check still fails.
  const link = publisher === 'local' ? null : (result.link ?? result.where);
  if (!link) return { ...out, publisher };
  return { ...out, publisher, link, recorded: record({ repo, pr, commit, link, merge, dry, call }).recorded };
}

if (isMain(import.meta)) {
  try {
    const result = main(process.argv.slice(2));
    if (result.call) console.error(`ship-publish: make this one ${result.call.tool} call, then run: ${result.record}`);
    else if (!result.link) console.error('ship-publish: no publisher here can show the page to the owner, so the PR links none and stays not ready.');
    console.log(JSON.stringify(result));
  } catch (error) {
    console.error(`ship-publish: ${String(error.stderr || error.message).trim()}`);
    process.exit(1);
  }
}
