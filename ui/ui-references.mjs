#!/usr/bin/env node
// bin/ship ui-references runs this.
// A UI change ships only with the references it was designed from (owner rules O2, W7; hackathon#672).
//
//   ui-references [--base REF] [--body FILE]
//
// Run from a project checkout. The UI files are ship.json → "ui": {"globs": [...]} (repository paths; "exempt" adds files that are
// not UI; "big" tunes ui.big, see references.mjs). A small UI change passes. When a big change from the merge base with REF (default origin/main) to HEAD touches UI files, it warns unless:
//   - the change adds or updates a references.json under ui.research (default docs/research/ui), one per topic folder, with at least
//     ui.minReferences (default 3) complete references: an http(s) "url", a "screenshot" file committed beside it, and one-line
//     "takeaway" and "avoid";
//   - the PR description cites the url of each of those references. The description is the pull_request event's body in CI
//     (GITHUB_EVENT_PATH), the file --body names, or `gh pr view --json body` for the branch. Before a PR exists the description
//     check is skipped and said so.
// procedures/ui-research writes the file. Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): a missing or incomplete set of references prints a warning and the exit code is 0; 2 is still bad usage.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { join, posix } from 'node:path';

const posixJoin = (folder, file) => posix.normalize(posix.join(folder, file));
import { RESEARCH_PROCEDURE, bigUiReason, readReferences, uiConfig, uiGlob } from './references.mjs';

const args = process.argv.slice(2);
const option = (name) => { const at = args.indexOf(name); return at >= 0 ? args[at + 1] : undefined; };
const git = (...words) => execFileSync('git', words, { encoding: 'utf8' }).trim();

function description() {
  if (option('--body')) return readFileSync(option('--body'), 'utf8');
  const event = process.env.GITHUB_EVENT_PATH;
  if (event && existsSync(event)) {
    const body = JSON.parse(readFileSync(event, 'utf8')).pull_request?.body;
    if (typeof body === 'string' || body === null) return body ?? '';
  }
  try {
    return execFileSync(process.env.GH || 'gh', ['pr', 'view', '--json', 'body', '--jq', '.body'], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] });
  } catch {
    return undefined;
  }
}

function main() {
  const root = git('rev-parse', '--show-toplevel');
  process.chdir(root);
  const config = uiConfig(root);
  if (!config.globs.length) {
    console.log('ui-references: ship.json has no ui.globs, so no file counts as UI here.');
    return 0;
  }
  const baseRef = option('--base') ?? 'origin/main';
  let base;
  try {
    base = git('merge-base', baseRef, 'HEAD');
  } catch {
    throw new Error(`cannot find the merge base with ${baseRef}; fetch it (in CI, check out with fetch-depth: 0)`);
  }
  const changed = git('diff', '--name-only', '--diff-filter=AMR', base, 'HEAD').split('\n').filter(Boolean);
  const ui = changed.map((file) => [file, uiGlob(file, config)]).filter(([, glob]) => glob);
  if (!ui.length) {
    console.log(`ui-references: no UI file changed (${changed.length} files checked against ui.globs).`);
    return 0;
  }
  // Research and references are for BIG UI work only (ship.json ui.big); a small edit goes straight through.
  const numstat = git('diff', '--numstat', base, 'HEAD').split('\n').filter(Boolean).map((row) => row.split('\t'));
  const lines = new Map(numstat.map(([add, del, ...name]) => [name.join('\t'), (Number(add) || 0) + (Number(del) || 0)]));
  const status = git('diff', '--name-status', '--diff-filter=AMR', base, 'HEAD').split('\n').filter(Boolean).map((row) => row.split('\t'));
  const big = bigUiReason(status.map(([code, ...names]) => ({ file: names.at(-1), status: code[0], lines: lines.get(names.at(-1)) ?? 0 })), config);
  if (!big) {
    console.log(`ui-references: a small UI change (${ui.length} UI file(s), under ship.json ui.big), so no references are needed.`);
    return 0;
  }
  const shown = ui.slice(0, 5).map(([file, glob]) => `${file} (${glob})`).join(', ');
  const research = config.research.replace(/\/$/u, '');
  const files = changed.filter((file) => file.startsWith(`${research}/`) && file.endsWith('/references.json') || file === `${research}/references.json`);
  const fail = (why) => {
    console.error(`ui-references: warning (advisory, nothing stops): this is a big UI change (${big}): ${shown}${ui.length > 5 ? ` and ${ui.length - 5} more` : ''}.`);
    console.error(why);
    console.error(`Run software-factory ${RESEARCH_PROCEDURE}, commit its references.json and screenshots under ${research}/<topic>/, and cite each reference's url in the PR description.`);
    return 0;
  };
  if (!files.length) return fail(`No references.json under ${research}/ is added or updated by this change.`);
  const read = files.map((file) => ({ file, ...readReferences(join(root, file), config.minReferences) }));
  // A screenshot on this disk proves nothing to the reviewer: it must be committed in the change.
  const tracked = new Set(git('ls-tree', '-r', '--name-only', 'HEAD').split('\n'));
  for (const entry of read) {
    const folder = entry.file.split('/').slice(0, -1).join('/');
    const missing = entry.references.filter((ref) => !tracked.has(posixJoin(folder, ref.screenshot)));
    if (missing.length) {
      entry.problems.push(`${entry.file}: screenshots not committed: ${missing.map((ref) => ref.screenshot).join(', ')}`);
      entry.references = entry.references.filter((ref) => !missing.includes(ref));
    }
  }
  const complete = read.filter((entry) => !entry.problems.length && entry.references.length >= config.minReferences);
  if (!complete.length) return fail(read.flatMap((entry) => entry.problems).slice(0, 8).join('\n'));
  const body = description();
  if (body === undefined) {
    console.log(`ui-references: ${complete.map((e) => e.file).join(', ')} holds the references; no PR yet, so its description is checked once the PR is open.`);
    return 0;
  }
  const uncited = complete.map((entry) => ({ ...entry, missing: entry.references.filter((ref) => !body.includes(ref.url)).map((ref) => ref.url) }));
  const cited = uncited.find((entry) => !entry.missing.length);
  if (!cited) return fail(`The PR description does not cite: ${uncited[0].missing.join(', ')} (from ${uncited[0].file}).`);
  console.log(`ui-references: ${cited.file} holds ${cited.references.length} studied references, each cited in the PR description.`);
  return 0;
}

try {
  process.exitCode = main();
} catch (error) {
  console.error(`ui-references: ${error.message}`);
  process.exitCode = 2;
}
