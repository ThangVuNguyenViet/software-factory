// Background shell jobs that outlive one tool call, and the Pi process.
// Each job runs in its own process group with stdout and stderr in a log file,
// and is recorded as <id>.json next to the log so a restarted Pi can find it.
import { spawn, execFileSync } from 'node:child_process';
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, readSync, readdirSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { constants } from 'node:os';
import { join } from 'node:path';

// $1 command, $2 exit file, $3 shell. The inner shell keeps `exit N` in the
// command from skipping the exit file, which is how a later Pi reads the code.
const WRAPPER = '"$3" -c "$1"; c=$?; printf "%s" "$c" > "$2.tmp" && mv -f "$2.tmp" "$2"; exit $c';
const KILL_GRACE_MS = 1500;

/** The process's start time as `ps` prints it: with the pid, it names one process. */
export function processStart(pid) {
  try {
    return execFileSync('ps', ['-o', 'lstart=', '-p', String(pid)], { encoding: 'utf8', timeout: 2000 }).trim() || undefined;
  } catch {
    return undefined;
  }
}

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const exitCodeOf = (code, signal) => code ?? (signal ? 128 + (constants.signals[signal] ?? 0) : 1);

export class JobRegistry {
  /** @param dir one directory per Pi session */
  constructor(dir, { shell = '/bin/bash' } = {}) {
    this.dir = dir;
    this.shell = shell;
    this.jobs = new Map();
    this.seq = 0;
  }

  #save(job) {
    const { exited, child, timer, killing, resolveExit, ...record } = job;
    mkdirSync(this.dir, { recursive: true });
    const file = join(this.dir, `${job.id}.json`);
    writeFileSync(`${file}.tmp`, JSON.stringify(record));
    renameSync(`${file}.tmp`, file);
  }

  #finish(job, exitCode, state = 'exited') {
    if (job.state !== 'running') return;
    if (job.killing) state = 'killed';
    Object.assign(job, { state, exitCode, endedAt: new Date().toISOString() });
    clearTimeout(job.timer);
    if (!job.discarded) this.#save(job);
    job.resolveExit?.();
  }

  /** Start `command`; returns the job at once. Throws when the shell cannot start. */
  start({ command, cwd, env, toolCallId }) {
    mkdirSync(this.dir, { recursive: true });
    const id = `job-${Date.now().toString(36)}-${++this.seq}`;
    const log = join(this.dir, `${id}.log`);
    const exitFile = join(this.dir, `${id}.exit`);
    const fd = openSync(log, 'a');
    let child;
    try {
      child = spawn(this.shell, ['-c', WRAPPER, 'ao-job', command, exitFile, this.shell], {
        cwd, env, detached: true, stdio: ['ignore', fd, fd],
      });
    } finally {
      closeSync(fd);
    }
    if (!child.pid) throw new Error(`Could not start ${this.shell} in ${cwd}`);
    child.unref();
    const job = {
      id, pid: child.pid, procStart: processStart(child.pid), command, cwd, log, exitFile, toolCallId,
      startedAt: new Date().toISOString(), state: 'running', child,
    };
    job.exited = new Promise((resolve) => { job.resolveExit = resolve; });
    child.once('exit', (code, signal) => this.#finish(job, exitCodeOf(code, signal)));
    child.once('error', () => this.#finish(job, 127));
    this.jobs.set(id, job);
    this.#save(job);
    return job;
  }

  get(id) {
    return this.jobs.get(id);
  }

  list() {
    return [...this.jobs.values()].map((job) => this.refresh(job));
  }

  byToolCall(toolCallId) {
    return [...this.jobs.values()].find((job) => job.toolCallId === toolCallId);
  }

  /** Same pid and same start time: the process is still the one we started. */
  isOurs(job) {
    return job.procStart !== undefined && processStart(job.pid) === job.procStart;
  }

  /** Current state. An adopted job has no child handle, so check the process and its exit file. */
  refresh(job) {
    if (job.state !== 'running' || job.child) return job;
    if (this.isOurs(job)) return job;
    const code = existsSync(job.exitFile) ? Number(readFileSync(job.exitFile, 'utf8')) : undefined;
    this.#finish(job, Number.isFinite(code) ? code : undefined, Number.isFinite(code) ? 'exited' : 'lost');
    return job;
  }

  /** Wait at most `ms` for the job to end. */
  async waitExit(job, ms) {
    if (job.child) return Promise.race([job.exited, delay(ms)]);
    await delay(Math.min(ms, 200));
    this.refresh(job);
  }

  /** Kill the job's process group: TERM, then KILL after a grace period. Only ever our own process. */
  async kill(id) {
    const job = this.jobs.get(id);
    if (!job || this.refresh(job).state !== 'running') return job;
    if (!job.child && !this.isOurs(job)) return this.refresh(job);
    const signal = (name) => { try { process.kill(-job.pid, name); } catch {} };
    job.killing = true;
    signal('SIGTERM');
    const deadline = Date.now() + KILL_GRACE_MS;
    while (Date.now() < deadline && this.refresh(job).state === 'running' && this.isOurs(job)) await this.waitExit(job, 100);
    if (this.refresh(job).state === 'running') signal('SIGKILL');
    await this.waitExit(job, 500);
    this.#finish(job, 128 + constants.signals.SIGTERM, 'killed');
    return job;
  }

  async killAll() {
    await Promise.all(this.list().filter((job) => job.state === 'running').map((job) => this.kill(job.id)));
  }

  /** Kill a job that is still running at `ms` from now (a background job's `timeout`). */
  deadline(job, ms) {
    job.timer = setTimeout(() => { this.kill(job.id); }, ms);
    job.timer.unref?.();
  }

  /** Forget a finished foreground job: Pi already has its output. */
  discard(job) {
    job.discarded = true;
    this.jobs.delete(job.id);
    for (const file of [`${job.id}.json`, `${job.id}.log`, `${job.id}.exit`]) rmSync(join(this.dir, file), { force: true });
  }

  /** After a restart: load this session's records; a running one is adopted only if its pid and start time match. */
  adopt() {
    if (!existsSync(this.dir)) return [];
    const adopted = [];
    for (const name of readdirSync(this.dir).filter((file) => file.endsWith('.json'))) {
      let record;
      try { record = JSON.parse(readFileSync(join(this.dir, name), 'utf8')); } catch { continue; }
      if (!record?.id || this.jobs.has(record.id)) continue;
      const job = { ...record };
      this.jobs.set(job.id, job);
      if (job.state === 'running' && this.refresh(job).state === 'running') adopted.push(job);
    }
    return adopted;
  }

  /** Bytes of the log from `offset`. */
  readFrom(job, offset, max = 1 << 20) {
    let fd;
    try {
      fd = openSync(job.log, 'r');
      const size = statSync(job.log).size;
      if (size <= offset) return Buffer.alloc(0);
      const buffer = Buffer.alloc(Math.min(size - offset, max));
      const read = readSync(fd, buffer, 0, buffer.length, offset);
      return buffer.subarray(0, read);
    } catch {
      return Buffer.alloc(0);
    } finally {
      if (fd !== undefined) closeSync(fd);
    }
  }

  /** The last `bytes` of the log, as text. */
  tail(job, bytes = 50_000) {
    let size = 0;
    try { size = statSync(job.log).size; } catch {}
    const start = Math.max(0, size - bytes);
    const text = this.readFrom(job, start, bytes).toString('utf8');
    return { text, truncated: start > 0, size };
  }
}
