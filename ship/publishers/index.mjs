// Publishes the stamped review page where this harness shows it. The publisher is the first in PUBLISHERS whose applies(env, requested)
// is true, where `requested` is SHIP_PUBLISHER, else the project's ship.json review.publisher. Each harness is recognised by its own
// environment, so no harness is the default: ao inside an Orchestrator session, claude-artifact inside Claude Code, pi inside Pi,
// local otherwise (and when requested). bin/ship publish (ship/publish-review.mjs) is the one entry point every harness calls. A new publisher goes into PUBLISHERS before local; no
// caller changes.
// Each publisher returns {done:true, where} when the page is published, or {done:false, tool, files, capabilities} when an agent has
// to make the call itself with `tool`: `files` maps each relative path the page links to its file, `capabilities` what the tool needs.
// The PR description stays the review of record: a page that is published but never opened blocks nothing, and a publisher that
// throws hands the page to the next one that applies, ending with local, so publishing never fails a ship run.
// This folder is the one place in ship/ that may name a provider (lint/check-ship-provider-neutral.mjs).
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join, normalize, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as ao from './ao.mjs';
import * as claudeArtifact from './claude-artifact.mjs';
import * as local from './local.mjs';
import * as pi from './pi.mjs';

export const PUBLISHERS = [ao, claudeArtifact, pi, local];

const FACTORY = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');

/**
 * The harness in use on this machine, in the order loop/scripts/harness.py which() reads it: SF_HARNESS, else the one word in
 * <ledger>/loop/harness (SHIP_LEDGER_DIR, default ~/.dsh/state/ship-ledger), else loop.yaml `harness.use`, else none.
 */
export function harnessName(env = process.env, factory = FACTORY) {
  if (env.SF_HARNESS?.trim()) return env.SF_HARNESS.trim();
  const ledger = env.SHIP_LEDGER_DIR || join(env.HOME || homedir(), '.dsh', 'state', 'ship-ledger');
  try {
    const chosen = readFileSync(join(ledger, 'loop', 'harness'), 'utf8').trim();
    if (chosen) return chosen;
  } catch {
    // no choice on this machine: loop.yaml decides
  }
  try {
    const found = readFileSync(join(factory, 'loop', 'loop.yaml'), 'utf8').match(/^harness:[ \t]*(?:#.*)?\n(?:[ \t]*(?:#.*)?\n)*[ \t]+use:[ \t]*([\w-]+)/m);
    if (found) return found[1];
  } catch {
    // no loop.yaml beside this script
  }
  return 'none';
}

/**
 * The lookup ({repo, number, head}) => {page, problem} of the harness in use: where its sessions register review pages. A harness
 * without a registry answers with a problem, never a pass, and is never asked anything: the published page the PR links is the review.
 */
export function pageRegistry({ env = process.env, project = null, harness = harnessName(env), all = PUBLISHERS } = {}) {
  const keeper = all.find((publisher) => publisher.harness === harness && publisher.pageRegistry);
  if (!keeper) return () => ({ page: null, problem: `the ${harness} harness keeps no page registry` });
  return keeper.pageRegistry({ env, project });
}

/** The publishers that apply to `env` and `requested`, in order; local always applies, so the list is never empty. */
export const applicable = (env, requested = env.SHIP_PUBLISHER, all = PUBLISHERS) => all.filter((publisher) => publisher.applies(env, requested || ''));

/** The publisher for `env` and `requested`. */
export const choose = (env, requested, all = PUBLISHERS) => applicable(env, requested, all)[0];

/** The files the page links by a relative path, as {relative path: file}, so a copy keeps its links. */
export function pageFiles(page) {
  if (!existsSync(page)) return {};
  const folder = dirname(resolve(page));
  const files = {};
  for (const [, link] of readFileSync(page, 'utf8').matchAll(/(?:src|href)=["']([^"'#?]+)["']/g)) {
    if (/^[a-z][a-z0-9+.-]*:|^\/|^\.\./i.test(link)) continue;
    const relative = normalize(decodeURIComponent(link));
    if (relative.startsWith('..')) continue;
    const file = join(folder, relative);
    if (existsSync(file) && statSync(file).isFile()) files[relative] = file;
  }
  return files;
}

const execute = (command, args) => execFileSync(command, args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
const firstLine = (error) => String(error?.message ?? error).trim().split('\n')[0];

/**
 * Publishes `page` for `commit` (its Merge link `merge`, its PR link `pr`; all three are empty when the page is published alone) and
 * returns {publisher, result, reported}: the publisher that took the page, its result in the shape above, and one line for
 * publish.mjs's output. `requested` is the project's ship.json review.publisher; SHIP_PUBLISHER wins over it.
 */
export function publishWith({ page, commit = '', pr = '', merge = '', requested = '', env = process.env, run = execute, warn = console.error, all = PUBLISHERS }) {
  const where = resolve(page);
  const wanted = env.SHIP_PUBLISHER || requested || '';
  if (wanted && !all.some((publisher) => publisher.name === wanted)) {
    warn(`publish: there is no publisher named ${wanted}; the publishers are ${all.map((publisher) => publisher.name).join(', ')}.`);
  }
  const input = { page: where, files: pageFiles(where), commit, pr, merge, env, run };
  const failures = [];
  for (const publisher of applicable(env, wanted, all)) {
    try {
      const result = publisher.publish(input);
      const reported = publisher.reported?.(result, input) ?? notReported(env, failures);
      return { publisher: publisher.name, result, reported };
    } catch (error) {
      failures.push(`${publisher.name} failed (${firstLine(error)})`);
      warn(`publish: ${publisher.name} could not publish the page (${firstLine(error)}); the next publisher takes it, and the PR description is the review.`);
    }
  }
  throw new Error(`no publisher took ${where}: ${failures.join('; ')}`);
}

const notReported = (env, failures) => {
  if (failures.length) return `not reported: ${failures.join('; ')}`;
  return env.AO_SESSION_ID ? 'not reported' : 'not reported: no AO_SESSION_ID, so the page is in no worker thread';
};
