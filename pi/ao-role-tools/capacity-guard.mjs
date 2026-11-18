import { fileURLToPath } from 'node:url';
import shellQuote from 'shell-quote';

/**
 * The spawn guard: an `ao spawn` from any session, orchestrator or worker, in any project that loads this package, runs only when
 * software-factory's bin/machine capacity says this Mac has room. bin/machine capacity holds the limits (live workers per project, memory
 * pressure, swap, free disk; per-project values from ship.json `capacity`) and names the cheapest sessions to retire. The owner
 * lets spawns through with `bin/machine capacity override`, which refuses to run inside an AO session.
 */

/** software-factory's capacity step (`bin/machine capacity`), beside this package in the same checkout. */
export const CAPACITY_BIN = fileURLToPath(new URL('../../libexec/capacity', import.meta.url));

const PREFIXES = new Set(['env', 'command', 'exec', 'nohup', 'time', 'sudo']);

/** The project of each `ao spawn` in a command: --project, else the session's AO_PROJECT_ID; '' for --standalone. */
export function spawnProjects(command, env = process.env) {
  let words;
  try {
    words = shellQuote.parse(command, (name) => `$${name}`);
  } catch {
    return [];
  }
  const segments = [[]];
  for (const word of words) {
    if (typeof word === 'string') segments.at(-1).push(word);
    else if (word.op) segments.push([]);
  }
  const found = [];
  for (const segment of segments) {
    let head = 0;
    while (head < segment.length && (PREFIXES.has(segment[head]) || /^[A-Za-z_][A-Za-z0-9_]*=/u.test(segment[head]))) head++;
    if (!/(^|\/)ao$/u.test(segment[head] ?? '') || segment[head + 1] !== 'spawn') continue;
    const at = head + 1;
    const args = segment.slice(at + 1);
    if (args.includes('--standalone')) { found.push(''); continue; }
    const flag = args.findIndex((arg) => arg === '--project' || arg.startsWith('--project='));
    const value = flag < 0 ? undefined : args[flag].includes('=') ? args[flag].slice(10) : args[flag + 1];
    found.push(value ?? env.AO_PROJECT_ID ?? '');
  }
  return found;
}

/** The owner's capacity override from a session: refused like any other attempt to get past the guard. */
export function overrideAttempt(command) {
  return /(^|[\s/;&|])capacity\s+override\b|capacity-override\.json/u.test(command);
}

/**
 * Undefined when every spawn in `command` has room, else { block, reason }. `exec(cmd, args, options)` returns { code, stdout,
 * stderr } like pi.exec. Exit 0 is room, 1 refused; any other answer refuses too, since a spawn on a machine nobody could measure
 * is how four spawns failed with "peer disconnected" on 2026-11-12.
 */
export async function capacityBlock(command, { exec, env = process.env, bin = CAPACITY_BIN } = {}) {
  if (typeof command !== 'string') return undefined;
  if (overrideAttempt(command)) {
    return { block: true, reason: 'Blocked: the capacity override is the owner\'s alone. Ask the owner, or retire a session first.' };
  }
  for (const project of new Set(spawnProjects(command, env))) {
    const args = ['check', ...(project ? ['--project', project] : [])];
    let result;
    try {
      result = await exec(bin, args, { timeout: 60_000 });
    } catch (error) {
      result = { code: -1, stderr: String(error?.message ?? error) };
    }
    if (result?.code === 0) continue;
    const text = `${result?.stdout ?? ''}${result?.stderr ?? ''}`.trim().slice(-1200);
    const what = result?.code === 1 ? 'this Mac has no room for another session' : 'this Mac\'s capacity could not be measured';
    return {
      block: true,
      reason: `Blocked: ao spawn${project ? ` in ${project}` : ''}: ${what}.\n${text}\nRetire one of the sessions named above ` +
        '(exited ones first), then spawn again. Only the owner can override (bin/machine capacity override).',
    };
  }
  return undefined;
}
