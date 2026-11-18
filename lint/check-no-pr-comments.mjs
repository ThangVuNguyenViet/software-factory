#!/usr/bin/env node
// Fails when a script posts a comment on a GitHub PR or issue (owner, 2026-11-17: "I thought we've already got rid of the comments in
// PR review, since no one reads them. I'm the solo dev, only me here. and I read messages through you, Claude"). What a comment used to
// say is printed by the run and kept as a note in the ship ledger (loop/scripts/ledger.py add_note, ship/notes.mjs), which the loop's
// plans/reports/loop/needs-review.md lists. Commit statuses, the PR description and reading comments stay allowed.
//
//   node lint/check-no-pr-comments.mjs [root]
//
// It catches `gh pr comment` and `gh issue comment` (as one string or split into argv), `createComment`/`addComment`/`createReview`, and
// a write to an `issues/N/comments`, `pulls/N/comments` or `pulls/N/reviews` path: POST, or the fields (`-f`, `-F`, `--field`,
// `--raw-field`, `--input`, `body=`) that make `gh api` send one, within two lines of the path, so a call split over lines is caught too.
// A read (`…/comments?per_page=100`) passes. Tests, fixtures, docs and this file are not scanned.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { extname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const SCANNED = ['bin', 'libexec', 'ship', 'loop', 'lint', 'hooks', 'pi', 'ui', 'review', 'explainer', 'design', 'procedures', 'skills', 'ao'];
const SELF = 'lint/check-no-pr-comments.mjs';
const CODE = new Set(['.mjs', '.js', '.cjs', '.ts', '.py', '.sh', '']);
const SKIPPED = [/(^|\/)node_modules\//, /(^|\/)fixtures\//, /\.test\.(mjs|js|cjs|ts)$/, /(^|\/)test_[^/]*\.py$/, /^skills\/[^/]+\/source\//];

const COMMAND = [
  { pattern: /\bgh\s+(pr|issue)\s+comment\b/, why: '`gh pr|issue comment`' },
  { pattern: /['"`](pr|issue)['"`]\s*,\s*['"`]comment['"`]/, why: '`gh pr|issue comment` as argv' },
  { pattern: /\b(createComment|addComment|createReview)\b/, why: 'a comment or review created through the API' },
];
const COMMENTS_PATH = /\b(issues|pulls)\/[^\s'"`?]*\/(comments|reviews)\b(?![?\w/-])/;
const WRITE = /['"`]POST['"`]|-X\s*POST\b|method\s*[:=]\s*['"`]POST|['"`]-[fF]['"`]|\s-[fF]\s|--(raw-)?field\b|['"`]--input['"`]|\s--input\s|\bbody=/;

function files(path) {
  if (!existsSync(path)) return [];
  if (!statSync(path).isDirectory()) return [path];
  return readdirSync(path).flatMap((name) => files(join(path, name)));
}

/** Every place a scanned script posts a PR or issue comment, as "file:line: why: text". */
export function findings(root) {
  const found = [];
  for (const file of SCANNED.flatMap((path) => files(join(root, path)))) {
    const path = relative(root, file);
    if (path === SELF || !CODE.has(extname(path)) || SKIPPED.some((skip) => skip.test(path))) continue;
    const lines = readFileSync(file, 'utf8').split('\n');
    if (extname(path) === '' && !lines[0].startsWith('#!')) continue;
    lines.forEach((text, index) => {
      for (const { pattern, why } of COMMAND) {
        if (pattern.test(text)) found.push(`${path}:${index + 1}: ${why}: ${text.trim()}`);
      }
      if (COMMENTS_PATH.test(text) && WRITE.test(lines.slice(Math.max(0, index - 2), index + 3).join('\n'))) {
        found.push(`${path}:${index + 1}: a POST to a PR or issue comments path: ${text.trim()}`);
      }
    });
  }
  return found;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const found = findings(process.argv[2] ?? process.cwd());
  if (found.length) {
    console.error('No PR or issue comments from scripts (owner, 2026-11-17): print the text and keep it with ledger add_note '
      + `(ship/notes.mjs in Node) so the loop's needs-review.md lists it. Remove:\n${found.join('\n')}`);
    process.exit(1);
  }
  console.log('No script posts a PR or issue comment.');
}
