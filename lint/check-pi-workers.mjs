#!/usr/bin/env node
// Fails when a profile, prompt, procedure or worker brief names claude, codex or Claude Code as the worker's harness (owner, 2026-11-26,
// sf#415: "every worker must be Pi, never Claude Code"). pane/pi_only.py refuses the launch itself; this keeps the text from asking for it.
//
//   node lint/check-pi-workers.mjs [root]
//
// A line fails when it sets `harness:` or `runs:` to claude/codex, passes `--agent`/`--harness` claude/codex (to anything but
// `runpane ask`, a one-shot reviewer), or tells a worker to start on Claude Code or Codex. `runs: pi/anthropic/claude-...` is Pi running a
// Claude model and passes. Tests, fixtures and this file are not scanned.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { listedFiles } from './listed-files.mjs';

export const SCANNED = ['pane/profiles', 'pane/steps', 'procedures', '.agents/skills', 'docs/agents'];
export const BRIEFS = ['.pane/prompts', '.pane/briefs'];
const SELF = 'lint/check-pi-workers.mjs';
const SKIPPED = [/(^|\/)node_modules\//, /(^|\/)fixtures\//, /\.test\.(mjs|js|cjs|ts)$/, /(^|\/)test_[^/]*\.py$/, /(^|\/)__pycache__\//];
const TEXT = /\.(md|markdown|ya?ml|txt|json|py|mjs|sh)$|(^|\/)[^./]+$/;
const OTHER = String.raw`(claude|codex|claude[- ]code)\b`;
const BAD = [
  new RegExp(String.raw`(^|[\s"'])(harness|runs)\s*:\s*["']?${OTHER}`, 'i'),
  new RegExp(String.raw`--(agent|harness|agent-harness)(\s+|=)(\w+=)?${OTHER}`, 'i'),
  /\b(start|launch|run|spawn)(s|ed|ing)?\b[^.;]{0,40}\b(worker|agent)s?\b[^.;]{0,30}\bon (claude code|codex)\b/i,
  /\bworkers? (is|are|runs?|run on) (claude code|codex)\b/i,
  /\bon claude code\b/i,
];

function walk(root, path) {
  const full = join(root, path);
  if (!existsSync(full)) return [];
  if (!statSync(full).isDirectory()) return [path];
  return readdirSync(full).flatMap((name) => walk(root, join(path, name)));
}

/** True when the line asks for a worker that is not Pi. */
export function problem(line) {
  if (/\brunpane\s+ask\b/.test(line)) return false;
  return BAD.some((pattern) => pattern.test(line));
}

/** Every line under root that names a non-Pi worker, as "file:line: text". */
export function findings(root) {
  const found = [];
  const paths = new Set([...listedFiles(root, SCANNED), ...BRIEFS.flatMap((path) => walk(root, path))]);
  for (const path of paths) {
    if (path === SELF || !TEXT.test(path) || SKIPPED.some((skip) => skip.test(path))) continue;
    let text;
    try {
      text = readFileSync(join(root, path), 'utf8');
    } catch {
      continue;
    }
    if (text.includes('\0')) continue;
    text.split('\n').forEach((line, index) => {
      if (problem(line)) found.push(`${path}:${index + 1}: ${line.trim().slice(0, 200)}`);
    });
  }
  return found;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const found = findings(resolve(process.argv[2] || '.'));
  if (found.length) {
    console.error(found.join('\n'));
    console.error(`\n${found.length} line(s) name a worker that is not Pi. Every worker is Pi: use pi or pi/<provider>/<model>.`);
    process.exitCode = 1;
  } else console.log('every worker is Pi');
}
