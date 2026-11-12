#!/usr/bin/env node
// Fails when a project's ship procedure needs one agent provider's tool or link (owner, 2026-11-12: the workflow must not depend on a
// specific provider). The review is the PR description and a status names the commit it shows, so any harness runs every step.
// It also fails on a line that proposes a revert (owner, 2026-11-12: no revert, ever; what the owner merged stays merged). A line saying
// a revert never happens is allowed.
//
//   node ship/provider-neutral.mjs [root]
//
// Scans the files the project's ship.json lists under review.procedure (files or folders, relative to root; test files are skipped)
// and prints each line that names a provider-only tool, link or step. A ship.json that lists none fails, so the check never passes
// by reading nothing.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { isMain, shipConfig } from './config.mjs';

const SELF = fileURLToPath(import.meta.url);

export const FORBIDDEN = [
  { pattern: /claude\.ai|claude\.com|chatgpt\.com/i, why: 'a link to one provider' },
  { pattern: /artifact tool|claude artifact/i, why: "one provider's publishing tool" },
  { pattern: /\bpage_url\b|run\.sh --page\b/, why: 'the old publish step that waited for a hosted link' },
  { pattern: /Claude Code|Codex|Cursor/, why: 'one agent harness named as part of the procedure' },
  // A negation earlier in the same clause ("Nothing is reverted", "No path reverts", "never reverts") says a revert does not happen.
  { pattern: /revert/i, why: 'a revert proposal: what the owner merged stays merged', unless: /\b(never|nothing|no|not|without)\b[^.;:]*revert/i },
];

function files(path) {
  if (!existsSync(path)) return [];
  if (!statSync(path).isDirectory()) return [path];
  return readdirSync(path).filter((name) => name !== 'node_modules').flatMap((name) => files(join(path, name)));
}

/** Each line of the scanned files that ties the procedure to one provider, as "file:line: why: text". */
export function findings(root, scanned) {
  const found = [];
  for (const file of scanned.flatMap((path) => files(join(root, path)))) {
    if (/(\.test\.(mjs|js|py)|(^|\/)test_[^/]*\.py)$/.test(file) || resolve(file) === SELF) continue;
    readFileSync(file, 'utf8').split('\n').forEach((text, index) => {
      for (const { pattern, why, unless } of FORBIDDEN) {
        if (pattern.test(text) && !unless?.test(text)) found.push(`${relative(root, file)}:${index + 1}: ${why}: ${text.trim()}`);
      }
    });
  }
  return found;
}

/** The problems with the procedure of the project at `root`, each one line. */
export function check(root) {
  const { procedure } = shipConfig(root);
  if (!procedure.length) return ['ship.json lists no review.procedure: name the files the ship procedure runs or reads.'];
  const missing = procedure.filter((path) => !existsSync(join(root, path))).map((path) => `ship.json review.procedure names ${path}, which does not exist.`);
  return [...missing, ...findings(root, procedure)];
}

if (isMain(import.meta)) {
  const found = check(process.argv[2] ?? process.cwd());
  if (found.length) {
    console.error(`The ship procedure must run from any harness, with the PR as the review page. Fix:\n${found.join('\n')}`);
    process.exit(1);
  }
  console.log('The ship procedure names no provider-only tool or link, and proposes no revert.');
}
