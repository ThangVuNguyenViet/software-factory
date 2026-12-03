#!/usr/bin/env node
// The review-link step of a ship review (owner, 2026-11-26: review pages live in Pane, never in a harness's own artifact store).
// The page opens beside the run with `runpane panels open --file FILE` (pane/steps/sf-step does it) and, when the run has a to-do,
// `runpane todos attach <T-n> FILE --kind review`. This step only writes the PR's review-link block. bin/ship publish runs it.
//
//   bin/ship publish --pr N --commit SHA --page FILE [--link URL] [--report DIR] [--repo OWNER/NAME] [--dry-run]
//   bin/ship publish --record --pr N --commit SHA --link URL [--report DIR] [--repo OWNER/NAME] [--dry-run]
//
// With --page: warns about a page that does not name SHA, is too wordy or lacks a diagram, or a PR whose head is not SHA (advisory since
// 2026-12-03, owner: "let's, for now, remove any kind of checks & restriction": it links the page anyway); the link is --link, else the
// page's file:// URL. A missing page file still stops it: there is nothing to link.
// With --record: no page check, --link is required.
// It writes the review-link block (ship/review-link.mjs) at the top of the PR description: the link, the commit, the terminal
// command that merges only that commit (ship.json review.merge), and the local gate on it (DIR/gate.json, default the page's folder).
// ship/check-local-review.mjs lists a ready PR whose description has no such block for its head.
//
// Prints one JSON object: {"pr","commit","link","merge_command","gate","recorded"}. Every GitHub call is REST. SHIP_GH replaces gh.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { proseProblems } from '../review/review-page.mjs';
import { isMain, repoSlug, shipConfig } from './config.mjs';
import { gateLine, pageBlock, withPageBlock } from './review-link.mjs';
import { factoryCheckout, shipCommandProblem, terminalCommand } from './terminal-command.mjs';

export { factoryCheckout };

const gh = (args, input) => execFileSync(process.env.SHIP_GH || 'gh', args, { encoding: 'utf8', input }).trim();
const git = (args) => execFileSync('git', args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();

/** The gate.json `ship gate` wrote in `report`, or null. */
export function readGate(report) {
  const file = report ? join(report, 'gate.json') : '';
  return file && existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : null;
}

/**
 * The gate result for `commit`: the report's gate.json when it ran on this commit, else the Mac's local-ci record for it, which is
 * where a train gate's pass lands (sf#239). A gate.json that only says the commit waits for the train gives way to a recorded result.
 */
export function gateFor(report, repo, commit, recorded = localRecord) {
  const gate = readGate(report);
  if (gate && !gate.trainWaiting && (!gate.commit || gate.commit === commit)) return gate;
  const record = repo && commit ? recorded(repo, commit) : null;
  return record?.gate ? { ...record.gate, commit } : gate;
}

/** local-ci's record of the full gate on `commit` (`ship local-ci status`), or null. */
function localRecord(repo, commit) {
  try {
    const out = execFileSync('python3', [join(dirname(fileURLToPath(import.meta.url)), '..', 'libexec', 'local-ci'), 'status', '--repo', repo, '--sha', commit], {
      encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'],
    });
    return JSON.parse(out);
  } catch (error) {
    // Exit 1 is a recorded failure: its JSON is still on stdout.
    try { return JSON.parse(error.stdout ?? ''); } catch { return null; }
  }
}

/**
 * Why `page` cannot be published as the review of `commit`, or null. A page with `pr` must show the terminal command for it.
 * A ship review page is few words, mostly visual (owner, 2026-11-15): review/review-page.mjs's prose rule, with `budget` from
 * ship.json, applies to every page published here.
 */
export function pageProblem(page, commit, pr, budget = {}, root = gitTop()) {
  if (!/^[0-9a-f]{40}$/.test(String(commit))) return `--commit must be the full 40-character sha, not ${commit}`;
  if (!page || !existsSync(page)) return `the page ${page} is missing`;
  const html = readFileSync(page, 'utf8');
  if (!html.includes(commit)) return `the page ${page} does not name ${commit}: build it again for this commit`;
  const prose = proseProblems(page, html, budget);
  if (prose.length) return prose.join('\n');
  // sf#206: in a repository that keeps a brief ledger, the page shows the Brief coverage block (bin/sdlc brief-ledger coverage).
  if (pr && root && existsSync(join(root, 'requirements')) && !html.includes('data-brief-coverage')) {
    return `the page has no Brief coverage block, and this repository keeps a brief ledger: build it again with bin/ship review-page build --pr ${pr} (--covers <rows>)`;
  }
  return pr ? shipCommandProblem(html, pr, commit) : null;
}

/** The checkout's top folder, or null outside one. */
function gitTop() {
  try {
    return git(['rev-parse', '--show-toplevel']);
  } catch {
    return null;
  }
}

/** Writes the block for `link` into PR `pr` of `repo`. Returns {recorded, body}. */
export function record({ repo, pr, commit, link, merge, gate, dry = false, call = gh, warn = (text) => console.error(`ship-publish: warning (advisory): ${text}`) }) {
  const pull = JSON.parse(call(['api', '-X', 'GET', `repos/${repo}/pulls/${pr}`]));
  if (pull.head?.sha !== commit) warn(`PR ${pr}'s head is ${String(pull.head?.sha).slice(0, 9)}, not ${commit.slice(0, 9)}: the block names ${commit.slice(0, 9)} anyway`);
  const body = withPageBlock(pull.body ?? '', pageBlock({ link, commit, merge, gate }));
  if (dry) return { recorded: false, body };
  if (body !== (pull.body ?? '')) call(['api', '-X', 'PATCH', `repos/${repo}/pulls/${pr}`, '--input', '-'], JSON.stringify({ body }));
  return { recorded: true, body };
}

/** The whole step, for argv. `env` and `call` stand in for the process and gh in tests. */
export function main(argv, { env = process.env, call = gh, root } = {}) {
  const value = (flag) => (argv.includes(flag) ? argv[argv.indexOf(flag) + 1] : undefined);
  const pr = value('--pr');
  const commit = value('--commit');
  if (!/^\d+$/.test(String(pr)) || !commit) throw new Error('usage: bin/ship publish --pr N --commit SHA (--page FILE [--link URL] | --record --link URL) [--report DIR] [--repo OWNER/NAME]');
  const top = root ?? git(['rev-parse', '--show-toplevel']);
  const config = shipConfig(top);
  const repo = value('--repo') ?? repoSlug(git(['-C', top, 'remote', 'get-url', 'origin']));
  if (!repo) throw new Error('name the repository with --repo OWNER/NAME: the origin remote is not on GitHub.');
  const page = value('--page') ? resolve(value('--page')) : null;
  const report = value('--report') ?? (page ? dirname(page) : undefined);
  const gate = gateLine(gateFor(report, repo, commit), commit);
  const merge = terminalCommand({ top, pr, commit, repo, env });
  const dry = argv.includes('--dry-run');
  let link = value('--link');
  if (argv.includes('--record')) {
    if (!link || link === '<link>') throw new Error('--record needs --link URL, the link of the page open in Pane');
  } else {
    const problem = pageProblem(page, commit, pr, { proseWords: config.proseWords, leadWords: config.leadWords });
    if (problem && (!page || !existsSync(page))) throw new Error(problem);
    if (problem) console.error(`ship-publish: warning (advisory, linked anyway): ${problem}`);
    link ??= pathToFileURL(page).href;
  }
  return { pr: String(pr), commit, link, merge_command: merge, gate, recorded: record({ repo, pr, commit, link, merge, gate, dry, call }).recorded };
}

if (isMain(import.meta)) {
  try {
    console.log(JSON.stringify(main(process.argv.slice(2))));
  } catch (error) {
    console.error(`ship-publish: ${String(error.stderr || error.message).trim()}`);
    process.exit(1);
  }
}
