// Shared I/O helpers: state directory resolution, atomic JSON, hashing, arguments, brief durability.
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, realpathSync, renameSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join, resolve, sep } from 'node:path';

// The gate state (rounds, approvals, findings, queue, blockers) lives outside every shared skill directory.
// Resolution: GOD_STATE_DIR, else `stateDir` in GOD_GATES_CONFIG (default ~/.config/god-gates/config.json),
// else ~/Library/Application Support/god-gates/state.
export function stateDir() {
  if (process.env.GOD_STATE_DIR) return resolve(process.env.GOD_STATE_DIR);
  const cfgPath = process.env.GOD_GATES_CONFIG || join(homedir(), '.config', 'god-gates', 'config.json');
  const cfg = readJson(cfgPath, null);
  if (cfg?.stateDir) return resolve(cfg.stateDir.replace(/^~(?=\/)/, homedir()));
  return join(homedir(), 'Library', 'Application Support', 'god-gates', 'state');
}

// A state directory a worker could edit through a skill checkout is refused by the privileged commands.
const SKILL_SEGMENTS = [`${sep}skills${sep}`, `${sep}.agents${sep}`, `${sep}.claude${sep}`, `${sep}god-review-gates${sep}`];
export function stateDirProblem(dir) {
  const d = `${resolve(dir)}${sep}`;
  const hit = SKILL_SEGMENTS.find((s) => d.includes(s));
  return hit ? `state directory ${dir} is inside a shared skill directory (${hit.trim()}); move it outside every skill folder` : null;
}

export const readJson = (f, dflt) => { try { return JSON.parse(readFileSync(f, 'utf8')); } catch { return dflt; } };
export function writeJson(f, v) {
  mkdirSync(dirname(f), { recursive: true });
  const tmp = `${f}.${process.pid}.tmp`;
  writeFileSync(tmp, JSON.stringify(v, null, 2) + '\n');
  renameSync(tmp, f);
}
export const sha256 = (f) => createHash('sha256').update(readFileSync(f)).digest('hex');
export const shaBuf = (b) => createHash('sha256').update(b).digest('hex');
export const keyOf = (pr, head) => `${pr.replace(/[/#]/g, '_')}_${head}`;

export function parseArgs(argv) {
  const a = { _multi: {} };
  for (let i = 0; i < argv.length; i++) {
    if (!argv[i].startsWith('--')) continue;
    const k = argv[i].slice(2);
    const v = argv[i + 1] !== undefined && !argv[i + 1].startsWith('--') ? argv[++i] : true;
    (a._multi[k] ||= []).push(v);
    a[k] = v;
  }
  return a;
}

// Advisory since 2026-12-03 (owner: remove checks and restrictions for now): a policy problem is printed and the command
// carries on. The checks themselves still run and still return their problems, so a refusal can be switched back on.
export function warn(msg) {
  const lines = Array.isArray(msg) ? msg : [msg];
  console.error(`ADVISORY (not blocked):\n  - ${lines.join('\n  - ')}`);
}

export function die(msg, code = 1) {
  console.error(Array.isArray(msg) ? `REFUSED:\n  - ${msg.join('\n  - ')}` : msg);
  process.exit(code);
}

// Briefs must outlive a reboot and a tmp sweep: a spec under a temporary directory is refused at enqueue.
export function ephemeralDirs() {
  if (process.env.GOD_EPHEMERAL_DIRS) return process.env.GOD_EPHEMERAL_DIRS.split(':').filter(Boolean);
  const dirs = ['/tmp', '/private/tmp', '/var/tmp', '/private/var/tmp', '/var/folders', '/private/var/folders', tmpdir()];
  try { dirs.push(realpathSync(tmpdir())); } catch { /* keep the list */ }
  return dirs;
}

// Resolves symlinks of the path or, for a file not written yet, of its nearest existing parent.
function realish(abs) {
  let cur = abs; const tail = [];
  for (;;) {
    try { return join(realpathSync(cur), ...tail.reverse()); } catch { /* go up */ }
    const up = dirname(cur);
    if (up === cur) return abs;
    tail.push(cur.slice(up.length + 1)); cur = up;
  }
}

export function ephemeralProblem(path) {
  const abs = resolve(path);
  const real = realish(abs);
  const tmp = ephemeralDirs().find((d) => [abs, real].some((p) => p === d || p.startsWith(d.endsWith(sep) ? d : d + sep)));
  return tmp ? `${abs} is under the temporary directory ${tmp}; write it to a durable folder (for GOD: ~/.orca/bots/god/specs/)` : null;
}

// A brief that cannot be launched at all (no path, no file, empty file). A brief under a temp dir is only advice.
export function briefMissing(path) {
  if (!path) return 'no --spec-file';
  const abs = resolve(path);
  if (!existsSync(abs)) return `brief ${abs} does not exist`;
  if (!readFileSync(abs, 'utf8').trim()) return `brief ${abs} is empty`;
  return null;
}

export function briefProblem(path) {
  if (!path) return 'no --spec-file';
  const abs = resolve(path);
  const tmp = ephemeralProblem(abs);
  if (tmp) return `brief ${tmp}`;
  if (!existsSync(abs)) return `brief ${abs} does not exist`;
  if (!readFileSync(abs, 'utf8').trim()) return `brief ${abs} is empty`;
  return null;
}
