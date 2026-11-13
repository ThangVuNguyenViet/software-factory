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
  const found = findings(process.argv[2] ?? process.cwd());
  if (found.length) {
    console.error(`Shipping must run from any harness. Name a provider only in ship/publishers/. Remove:\n${found.join('\n')}`);
    process.exit(1);
  }
  console.log('Outside ship/publishers/, the ship scripts, loop, skills and rules name no provider.');
}
