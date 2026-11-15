#!/usr/bin/env node
// Fails when the ship scripts, the ticket loop, a skill or a shared rule names one agent provider (owner, 2026-11-12: "it's wrong that
// we design our workflow to be depending on a specific provider"). Ported from hackathon's scripts/check-ship-provider-neutral.mjs.
//
//   node lint/check-ship-provider-neutral.mjs [root]
//
// ship/publishers/ is the one place a provider may be named: each publisher adapts the publish step to one harness, and
// ship/publishers/index.mjs falls back to the local one, so no step depends on it. loop/scripts/harness.py is the same for the ticket
// loop: one adapter per harness for what runs and what starts, with propose-only when none can be reached. Tests are not scanned, and neither are
// skills/*/source/, the verbatim copies a skill was compiled from, kept as they were for provenance.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const SCANNED = ['ship', 'loop', 'skills', 'ao/worker-rules.md', 'ao/orchestrator-rules.md', 'ao/owner-rules.md'];

/** Where provider names are allowed: the publishers, one per harness. */
export const PUBLISHERS = 'ship/publishers/';
/** The ticket loop's harness adapters, the loop's one place for harness and provider names. */
export const ADAPTERS = ['loop/scripts/harness.py'];
const adapter = (path) => path.startsWith(PUBLISHERS) || ADAPTERS.includes(path);

const SKIPPED = [/(^|\/)node_modules\//, /\.test\.(mjs|js|ts)$/, /(^|\/)test_[^/]*\.py$/, /^skills\/[^/]+\/source\//, /\.(png|jpe?g|gif|webp|pdf)$/];

// Case-sensitive on purpose: `endCursor` and `.claude/` are not provider names.
export const FORBIDDEN = [
  { pattern: /claude\.ai|claude\.com|anthropic\.com|chatgpt\.com|openai\.com/i, why: 'a link to one provider' },
  { pattern: /[Aa]rtifact tool|[Cc]laude [Aa]rtifact|\bCLAUDECODE\b/, why: "one provider's publishing tool" },
  { pattern: /\bClaude\b|\bAnthropic\b|\bOpenAI\b|\bCodex\b|\bCursor\b|\bGemini\b|\bChatGPT\b/, why: 'one agent provider named' },
];

// The core every harness runs (owner, 2026-11-13; the loop since 2026-11-15: "it could support AO, or Claude Code Project, or any kind of
// harness"). It names no harness either, Orchestrator (AO) and Pi included: while AO was the board, AO-only steps crept into ship/ and
// loop/ unchecked because only model providers were forbidden. A folder here covers every file in it but the adapters and tests.
// The rest of ship/ still names AO (software-factory#160: remove AO coupling from the ship, merge and loop path); add a file here once it is clean.
// The shared design check (software-factory#176) runs the same under every harness too.
export const CORE = ['ship/publish-review.mjs', 'ship/review-link.mjs', 'libexec/ship-publish', 'ui/audit.mjs', 'ui/axe.mjs', 'libexec/ui-audit', 'loop'];
// Files in a CORE folder that still name AO, each made neutral by a later PR of software-factory#160: the merge's message to the worker
// and its session close-out, the reactor's AO event stream, the worker prompts (ship review steps) and the retired runner notes.
export const NOT_YET_NEUTRAL = ['loop/scripts/after_merge.py', 'loop/scripts/reactor.py', 'loop/assets/start.md', 'loop/assets/propose.md', 'loop/assets/routine.md', 'loop/runner.md'];
export const HARNESSES = [
  { pattern: /\bAO\b|\bAO_[A-Z_]+|\bOrchestrator\b|\bao (artifact|report|spawn|send|session|review|pr)\b/, why: 'one harness (AO) named in the core' },
  { pattern: /\bao_command\b|\bao_sessions\b|\bLOOP_AO\b|\[\s*['"]ao['"]/, why: 'a direct AO call outside the harness adapter' },
  { pattern: /\bPI_[A-Z_]+|\bPi session\b/, why: 'one harness (Pi) named in the core' },
];

/** Every line of the core that names a harness, as "file:line: why: text". */
export function coreFindings(root) {
  const found = [];
  const core = CORE.flatMap((path) => files(join(root, path))).map((file) => relative(root, file));
  for (const path of core.filter((file) => !adapter(file) && !NOT_YET_NEUTRAL.includes(file) && !SKIPPED.some((skip) => skip.test(file)))) {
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
    if (adapter(path) || SKIPPED.some((skip) => skip.test(path))) continue;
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
    console.error(`Shipping and the loop must run from any harness. Name a provider only in ship/publishers/ or loop/scripts/harness.py. Remove:\n${found.join('\n')}`);
    process.exit(1);
  }
  console.log('Outside ship/publishers/ and loop/scripts/harness.py, the ship scripts, loop, skills and rules name no provider.');
}
