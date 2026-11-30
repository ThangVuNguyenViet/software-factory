// One exclusive lock for every writer of the gate state (queue, rounds, approvals): <state>/gates.lock/ (atomic mkdir,
// owner file with pid and start time). A lock is stale when its owner pid is dead or it is older than GOD_LOCK_STALE_MS
// (default 30 min); a stale lock is broken by an atomic rename, so only one process wins.
import { mkdirSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { readJson } from './io.mjs';

const LOCK_STALE_MS = () => Number(process.env.GOD_LOCK_STALE_MS || 30 * 60 * 1000);
const LOCK_WAIT_MS = () => Number(process.env.GOD_LOCK_WAIT_MS || 120 * 1000);
const sleepMs = (ms) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
const pidAlive = (pid) => { try { process.kill(pid, 0); return true; } catch (e) { return e.code === 'EPERM'; } };

export function makeLock(stateDir, label) {
  const dir = join(stateDir, 'gates.lock');
  let held = false;
  const owner = (d) => readJson(join(d, 'owner.json'), null);
  const stale = (d) => {
    const o = owner(d);
    let age;
    try { age = Date.now() - statSync(d).mtimeMs; } catch { return false; }
    if (!o || typeof o.pid !== 'number') return age > Math.min(LOCK_STALE_MS(), 30 * 1000);
    if (!pidAlive(o.pid)) return true;
    return age > LOCK_STALE_MS();
  };
  const breakStale = () => {
    const tomb = `${dir}.stale.${process.pid}.${Date.now()}`;
    try { renameSync(dir, tomb); } catch { return; }
    if (!stale(tomb)) { try { renameSync(tomb, dir); return; } catch { /* a newer lock exists */ } }
    rmSync(tomb, { recursive: true, force: true });
  };
  const tryLock = () => {
    mkdirSync(stateDir, { recursive: true });
    for (let attempt = 0; attempt < 5; attempt++) {
      try {
        mkdirSync(dir);
        writeFileSync(join(dir, 'owner.json'), JSON.stringify({ pid: process.pid, cmd: label, startedAt: new Date().toISOString() }));
        held = true;
        return { ok: true };
      } catch (e) {
        if (e.code !== 'EEXIST') throw e;
        if (stale(dir)) { breakStale(); continue; }
        return { ok: false, owner: owner(dir) };
      }
    }
    return { ok: false, owner: owner(dir) };
  };
  const release = () => {
    if (!held) return;
    held = false;
    const o = owner(dir);
    if (o && o.pid === process.pid) rmSync(dir, { recursive: true, force: true });
  };
  process.on('exit', release);
  // wait=false: one try, then a clean exit 0 (a drain that finds another drain running). wait=true: never drop a change.
  const acquire = ({ wait }) => {
    const deadline = Date.now() + (wait ? LOCK_WAIT_MS() : 0);
    for (;;) {
      const r = tryLock();
      if (r.ok) return;
      if (Date.now() >= deadline) {
        const who = r.owner ? `pid ${r.owner.pid} (${r.owner.cmd}, since ${r.owner.startedAt})` : 'another process';
        if (wait) { console.error(`Could not take the gate lock held by ${who} within ${LOCK_WAIT_MS()} ms; nothing changed.`); process.exit(1); }
        console.log(`Gate state is locked by ${who}. Nothing launched.`);
        process.exit(0);
      }
      sleepMs(100);
    }
  };
  return { acquire, release };
}
