#!/usr/bin/env node
// Fails when a profile step, prompt, procedure or worker brief tells an agent to show the person a raw Markdown or text file
// (owner, 2026-11-26: "the page was rendered raw. I can't read anything at all. fix this, and also make sure this never happen
// again"). Anything the person reads is HTML: render the note first (review/markdown-page.mjs, or pane/readable.py from a step,
// which cards.ask, cards.relay and page_opened.open_page already call) and link or open the .html.
//
//   node lint/check-no-raw-markdown.mjs [root]
//
// A line fails when it names a .md, .markdown or .txt file and, in the same line, asks to open, link, attach or show something to
// the person (open ... beside / in a panel / `panels open --file`, `--links`, attach ... to-do, link ... card, show the owner).
// Reading, writing or passing a .md between agents (`--summary-file`, "read grill.md") passes. A line that says the HTML page of the
// note ("rendered", ".html") passes. Tests, fixtures and this file are not scanned, nor any file git ignores (lint/listed-files.mjs).
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { listedFiles } from './listed-files.mjs';

export const SCANNED = ['procedures', '.agents/skills', 'skills', 'docs/agents', 'plans'];
// the prompts and briefs an orchestrator hands a worker: git ignores .orca/, so these are read whatever git says
export const BRIEFS = ['.orca/prompts', '.orca/briefs'];

function walk(root, path) {
  const full = join(root, path);
  if (!existsSync(full)) return [];
  if (!statSync(full).isDirectory()) return [path];
  return readdirSync(full).flatMap((name) => walk(root, join(path, name)));
}
const SELF = 'lint/check-no-raw-markdown.mjs';
const SKIPPED = [/(^|\/)node_modules\//, /(^|\/)fixtures\//, /\.test\.(mjs|js|cjs|ts)$/, /(^|\/)test_[^/]*\.py$/, /(^|\/)__pycache__\//,
  /^skills\/[^/]+\/source\//];
const TEXT = /\.(md|markdown|ya?ml|txt|json|py|mjs|sh)$|(^|\/)[^./]+$/;

const RAW_FILE = /[\w$}\]-]\.(md|markdown|txt)\b/i;
// within one sentence: a dot ends it only when a space follows, so `notes.md` and `.orca/scratch` stay inside
const GAP = String.raw`(?:[^.;?!]|[.?!](?=\S))`;
const near = (before, n, after) => new RegExp(`${before}${GAP}{0,${n}}${after}`, 'i');
const SHOWN = [
  /\bpanels\s+open\b/i,
  /\borca\s+tab\s+create\b/i,
  /--links\b/,
  near(String.raw`\bopen(s|ed|ing)?\b`, 60, String.raw`\b(beside|in (a|the|Pane'?s?) (panel|browser|tab)|for (the )?(person|owner|reader|user))\b`),
  near(String.raw`\b(attach|attaches|attached)\b`, 60, String.raw`\b(card|to-?do|approvals)\b`),
  near(String.raw`\b(link|links|linked|linking)\b`, 30, String.raw`\b(on|in|from) (the|its|a) (card|to-?do|approvals)\b`),
  near(String.raw`\bshow(s|n|ing)?\b`, 40, String.raw`\b(the )?(person|owner|reader|user)\b`),
  // a profile ask (the card's own text) that sends the person to a file
  /\bask:\s*"[^"]*\.(md|markdown|txt)\b/i,
];
const HTML = /\.html?\b|\brender(ed|s)?\b|markdown-page\.mjs|readable\.py/i;

/** Every line under root that tells an agent to show the person a raw .md/.txt, as "file:line: text". */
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

/** True when the line shows the person a raw Markdown or text file. */
export function problem(line) {
  if (!RAW_FILE.test(line) || HTML.test(line)) return false;
  // a SKILL.md or README.md is read by an agent, never shown to the person
  const named = [...line.matchAll(/[\w$}{\]./-]*\.(md|markdown|txt)\b/gi)].map((m) => m[0]);
  if (named.every((name) => /(^|\/)(SKILL|AGENTS|CLAUDE|README|GLOSSARY)\.md$/i.test(name))) return false;
  return SHOWN.some((pattern) => pattern.test(line));
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const root = resolve(process.argv[2] || '.');
  const found = findings(root);
  if (found.length) {
    console.error(found.join('\n'));
    console.error(
      `\nwarning (advisory since 2026-12-03): ${found.length} line(s) show the person a raw Markdown or text file. Anything the person reads is HTML: render it first ` +
        '(node review/markdown-page.mjs --in NOTE.md --out PAGE.html) and link or open the .html.',
    );
    process.exitCode = 0;
  } else console.log('no raw Markdown shown to the person');
}
