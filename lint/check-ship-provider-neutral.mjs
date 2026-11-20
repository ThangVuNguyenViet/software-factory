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
//
// Pane is not a harness here (owner, 2026-11-19, sf#248 option B+): it is the factory floor every run needs, the way every run needs git
// and GitHub, and its Profiles run Pi, Claude Code or any other agent CLI in its steps. So the ship procedure may depend on Pane and name
// it; it still names no single agent harness or provider. Which files may call Pane itself (runpane) is the sf-pane binding's boundary,
// a check of its own (sf#288).
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const SCANNED = ['ship', 'loop', 'skills', 'ao/worker-rules.md', 'ao/orchestrator-rules.md', 'ao/owner-rules.md'];

/** The workbench every run needs (sf#287): never a finding, in the core or anywhere scanned. */
export const WORKBENCH = 'Pane';

/** Where provider names are allowed: the publishers, one per harness. */
export const PUBLISHERS = 'ship/publishers/';
/** The ticket loop's harness adapters, the loop's one place for harness and provider names. */
export const ADAPTERS = ['loop/scripts/harness.py'];
const adapter = (path) => path.startsWith(PUBLISHERS) || ADAPTERS.includes(path);

const SKIPPED = [/(^|\/)node_modules\//, /(^|\/)__pycache__\//, /\.test\.(mjs|js|ts)$/, /(^|\/)test_[^/]*\.py$/, /^skills\/[^/]+\/source\//, /\.(png|jpe?g|gif|webp|pdf)$/];

// Case-sensitive on purpose: `endCursor` and `.claude/` are not provider names.
export const FORBIDDEN = [
  { pattern: /claude\.ai|claude\.com|anthropic\.com|chatgpt\.com|openai\.com/i, why: 'a link to one provider' },
  { pattern: /[Aa]rtifact tool|[Cc]laude [Aa]rtifact|\bCLAUDECODE\b/, why: "one provider's publishing tool" },
  { pattern: /\bClaude\b|\bAnthropic\b|\bOpenAI\b|\bCodex\b|\bCursor\b|\bGemini\b|\bChatGPT\b/, why: 'one agent provider named' },
];

// The core every harness runs (owner, 2026-11-13; the loop since 2026-11-15: "it could support AO, or Claude Code Project, or any kind of
// harness"). It names no harness either, Orchestrator (AO) and Pi included: while AO was the board, AO-only steps crept into ship/ and
// loop/ unchecked because only model providers were forbidden. A folder here covers every file in it but the adapters and tests.
// Since software-factory#212 the core is all of ship/ and loop/, the ship command and its steps in libexec/, and the merge scripts
// (the Merge button and the merge poller); each reaches a harness only through ship/publishers/ or loop/scripts/harness.py. The old
// bin/ names of those steps are listed too, so an alias never brings a harness back. The machine scripts (capacity, cleanup,
// prune-worktrees, retire-idle, worktree-sweep) are outside the core: they list sessions through harness.py but are AO's housekeeping.
// The shared design check (software-factory#176) runs the same under every harness too.
export const CORE = [
  'ship',
  'loop',
  'bin/ship',
  'bin/ship-local',
  'bin/ship-merge',
  'bin/ship-publish',
  'bin/merge-button',
  'bin/merge-watch',
  'libexec/ship-local',
  'libexec/ship-merge',
  'libexec/ship-publish',
  'libexec/ship_review.py',
  'libexec/ship_steps.py',
  'libexec/shipgate.py',
  'libexec/merge-button',
  'libexec/merge-watch',
  'ui/audit.mjs',
  'ui/axe.mjs',
  'libexec/ui-audit',
];
// Files in a CORE folder that still name AO, each with why it stays for now. Anything new is neutral from the start.
export const NOT_YET_NEUTRAL = {
  'loop/scripts/reactor.py': "the reactor reads the Orchestrator's own event stream as one of its sources; a stream adapter per harness is its own change",
  'loop/assets/routine.md': "the worker's Docker label is the one AO removes with its session; a harness-neutral label needs that harness's cleanup first",
  'loop/runner.md': 'retired notes (2026-11-13) kept as history of the AO-era runner; nothing reads them',
};
export const HARNESSES = [
  { pattern: /\bAO\b|\bAO_[A-Z_]+|\bOrchestrator\b|\bao (artifact|report|spawn|send|session|review|pr)\b/, why: 'one harness (AO) named in the core' },
  { pattern: /\bao_command\b|\bao_sessions\b|\bLOOP_AO\b|\[\s*['"]ao['"]|\bao\(\s*['"](spawn|send|session|review|pr|project|artifact|report)['"]/, why: 'a direct AO call outside the harness adapter' },
  { pattern: /\bPI_[A-Z_]+|\bPi session\b/, why: 'one harness (Pi) named in the core' },
];

/** Every line of the core that names a harness, as "file:line: why: text". */
export function coreFindings(root) {
  const found = [];
  const core = CORE.flatMap((path) => files(join(root, path))).map((file) => relative(root, file));
  for (const path of core.filter((file) => !adapter(file) && !(file in NOT_YET_NEUTRAL) && !SKIPPED.some((skip) => skip.test(file)))) {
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
    console.error(`Shipping and the loop may depend on ${WORKBENCH} but on no single agent harness. Name a provider only in ship/publishers/ or loop/scripts/harness.py. Remove:\n${found.join('\n')}`);
    process.exit(1);
  }
  console.log(`Outside ship/publishers/ and loop/scripts/harness.py, the ship scripts, loop, skills and rules name no provider; ${WORKBENCH} is the one dependency they may name.`);
}
