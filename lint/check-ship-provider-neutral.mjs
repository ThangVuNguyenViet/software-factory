#!/usr/bin/env node
// Fails when the ship scripts, the ticket loop, a skill or a shared rule names one agent provider (owner, 2026-11-12: "it's wrong that
// we design our workflow to be depending on a specific provider"). Ported from hackathon's scripts/check-ship-provider-neutral.mjs.
//
//   node lint/check-ship-provider-neutral.mjs [root]
//
// ship/publishers/ is the one place a provider may be named: each publisher adapts the publish step to one harness, and
// ship/publishers/index.mjs falls back to the local one, so no step depends on it. Tests are not scanned, and neither are
// skills/*/source/, the verbatim copies a skill was compiled from, kept as they were for provenance.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const SCANNED = ['ship', 'loop', 'skills', 'ao/worker-rules.md', 'ao/orchestrator-rules.md', 'ao/owner-rules.md'];

/** Where provider names are allowed: the publishers, one per harness. */
export const PUBLISHERS = 'ship/publishers/';

const SKIPPED = [/(^|\/)node_modules\//, /\.test\.(mjs|js|ts)$/, /(^|\/)test_[^/]*\.py$/, /^skills\/[^/]+\/source\//, /\.(png|jpe?g|gif|webp|pdf)$/];

// Case-sensitive on purpose: `endCursor` and `.claude/` are not provider names.
export const FORBIDDEN = [
  { pattern: /claude\.ai|claude\.com|anthropic\.com|chatgpt\.com|openai\.com/i, why: 'a link to one provider' },
  { pattern: /[Aa]rtifact tool|[Cc]laude [Aa]rtifact|\bCLAUDECODE\b/, why: "one provider's publishing tool" },
  { pattern: /\bClaude\b|\bAnthropic\b|\bOpenAI\b|\bCodex\b|\bCursor\b|\bGemini\b|\bChatGPT\b/, why: 'one agent provider named' },
];

// The publish core every harness calls (owner, 2026-11-13). It names no harness either, Orchestrator (AO) and Pi included: while AO was
// the board, AO-only steps crept into ship/ unchecked because only model providers were forbidden. The rest of ship/ still names AO
// (software-factory ticket: remove AO coupling from the ship and merge path); add a file here once it is clean.
// The loop's start path too (sf#160): the room and the start never ask one harness.
export const CORE = ['ship/publish-review.mjs', 'ship/review-link.mjs', 'bin/ship-publish', 'loop/scripts/launch.py', 'loop/scripts/loop.py', 'loop/scripts/sweep.py', 'loop/scripts/run_loop.py', 'loop/loop.yaml', 'loop/assets/start.md', 'loop/assets/propose.md', 'loop/assets/routine.md'];
export const HARNESSES = [
  { pattern: /\bAO\b|\bAO_[A-Z_]+|\bOrchestrator\b|\bao (artifact|report|spawn|send|session|review|pr)\b/, why: 'one harness (AO) named in the publish core' },
  { pattern: /\bPI_[A-Z_]+|\bPi session\b/, why: 'one harness (Pi) named in the publish core' },
];

/** Every line of the publish core that names a harness, as "file:line: why: text". */
export function coreFindings(root) {
  const found = [];
  for (const path of CORE.filter((file) => existsSync(join(root, file)))) {
    readFileSync(join(root, path), 'utf8').split('\n').forEach((text, index) => {
      for (const { pattern, why } of [...FORBIDDEN, ...HARNESSES]) {
        if (pattern.test(text)) found.push(`${path}:${index + 1}: ${why}: ${text.trim()}`);
      }
    });
  }
  return found;
}

function files(path) {
  if (!existsSync(path)) return [];
  if (!statSync(path).isDirectory()) return [path];
  return readdirSync(path).flatMap((name) => files(join(path, name)));
}

/** Every line outside ship/publishers/ that names a provider, as "file:line: why: text". */
export function findings(root) {
  const found = [];
  for (const file of SCANNED.flatMap((path) => files(join(root, path)))) {
    const path = relative(root, file);
    if (path.startsWith(PUBLISHERS) || SKIPPED.some((skip) => skip.test(path))) continue;
    readFileSync(file, 'utf8').split('\n').forEach((text, index) => {
      for (const { pattern, why } of FORBIDDEN) {
        if (pattern.test(text)) found.push(`${path}:${index + 1}: ${why}: ${text.trim()}`);
      }
    });
  }
  return found;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const root = process.argv[2] ?? process.cwd();
  const found = [...findings(root), ...coreFindings(root)];
  if (found.length) {
    console.error(`Shipping must run from any harness. Name a provider only in ship/publishers/. Remove:\n${found.join('\n')}`);
    process.exit(1);
  }
  console.log('Outside ship/publishers/, the ship scripts, loop, skills and rules name no provider.');
}
