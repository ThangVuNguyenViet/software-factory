// spawn-gate.sh holds a local launch when memory used (app + wired + compressed) is over MAX_MEM_USED_GB (default 18, the whole machine; owner 2026-12-04).
// Restored from god/tests (sf#491) after sf#490 deleted the god/ pack. The gate is libexec/spawn-gate.sh since sf#790 (it lived in
// GOD's home, outside git); GOD_SPAWN_GATE names another one.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { chmodSync, existsSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const GATE = process.env.GOD_SPAWN_GATE || join(dirname(fileURLToPath(import.meta.url)), '..', 'libexec', 'spawn-gate.sh');
const skip = existsSync(GATE) ? false : `no spawn gate at ${GATE}`;
const GB = 1073741824;
const PAGE = 16384;

// A vm_stat with app memory, wired and compressed summing to usedGb.
function vmStat(usedGb) {
  const pages = Math.round((usedGb * GB) / PAGE);
  const wired = Math.round(pages / 4), comp = Math.round(pages / 4), purg = 1000;
  const anon = pages - wired - comp + purg;
  return [
    `Mach Virtual Memory Statistics: (page size of ${PAGE} bytes)`,
    'Pages free:                                4442.',
    `Pages wired down:                        ${wired}.`,
    `Pages purgeable:                           ${purg}.`,
    `Anonymous pages:                         ${anon}.`,
    `Pages occupied by compressor:            ${comp}.`,
  ].join('\n');
}

function gate(env) {
  return spawnSync('sh', [GATE, 'local'], {
    env: { ...process.env, MIN_CPU_IDLE_PCT: '0', MIN_DISK_FREE_GB: '0', ...env }, encoding: 'utf8',
  });
}

test('allows at 15, 17 and the 18 GB limit', { skip }, () => {
  for (const used of [15, 17, 18]) {
    const r = gate({ VM_STAT_OUTPUT: vmStat(used) });
    assert.equal(r.status, 0, r.stdout + r.stderr);
    assert.match(r.stdout, new RegExp(`^ALLOW target=local mem_used=${used}\\.0GB \\(max 18GB\\)`));
  }
});

test('holds above 18 GB used', { skip }, () => {
  const r = gate({ VM_STAT_OUTPUT: vmStat(18.5) });
  assert.equal(r.status, 1);
  assert.match(r.stdout, /^HOLD target=local mem_used=18\.5GB \(max 18GB\)/);
});

test('MAX_MEM_USED_GB moves the limit', { skip }, () => {
  const r = gate({ VM_STAT_OUTPUT: vmStat(15), MAX_MEM_USED_GB: '14' });
  assert.equal(r.status, 1);
});

test('holds when vm_stat cannot be read', { skip }, () => {
  const r = gate({ VM_STAT_OUTPUT: 'nothing here' });
  assert.equal(r.status, 1);
  assert.match(r.stdout, /mem_used=unknownGB/);
});

test('reads the real vm_stat on this Mac', { skip: skip || (process.platform !== 'darwin' && 'vm_stat is macOS only') }, () => {
  const r = gate({});
  assert.match(r.stdout, /^(ALLOW|HOLD) target=local mem_used=\d+\.\dGB \(max 18GB\)/);
});

// A Linux machine (brother-vm, my-pc) is read over ssh: /proc/meminfo and one vmstat sample. sf#790: brother-vm dropped on 7 Dec with
// the gate saying ALLOW at mem_free=12% while its swap was 8186 of 8191 MB full. The fake ssh runs the gate's remote command here, with
// `cat /proc/meminfo` and `vmstat` answering from the readings below (MemTotal and the vmstat layout are brother-vm's own).
const MEM_TOTAL_KB = 15559492;
const SWAP_TOTAL_KB = 8388604;
const VMSTAT_HEAD = 'procs -----------memory---------- ---swap-- -----io---- -system-- -------cpu-------\n' +
  ' r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st gu';

function linuxReading({ availPct, swapUsedMb, si = 0, so = 0, idle = 90 }) {
  const meminfo = [`MemTotal:       ${MEM_TOTAL_KB} kB`, 'MemFree:          900000 kB',
    `MemAvailable:   ${Math.round(MEM_TOTAL_KB * availPct / 100)} kB`, 'Buffers:         1080464 kB',
    `SwapTotal:       ${SWAP_TOTAL_KB} kB`, `SwapFree:        ${SWAP_TOTAL_KB - swapUsedMb * 1024} kB`].join('\n');
  const sample = (a, b, i) => ` 1  0 8381248 1445232 1080464 3035156 ${String(a).padStart(4)} ${String(b).padStart(4)}  2567   380 2087    1  1  1 ${String(i).padStart(2)}  0  0  0`;
  return { meminfo, vmstat: [VMSTAT_HEAD, sample(3, 17, 98), sample(si, so, idle)].join('\n') };
}

function remoteGate(reading, env = {}) {
  const bin = mkdtempSync(join(tmpdir(), 'gate-bin-'));
  writeFileSync(join(bin, 'meminfo'), reading.meminfo + '\n');
  writeFileSync(join(bin, 'vmstat.out'), reading.vmstat + '\n');
  // ssh <opts...> <host> <command>: run the command here
  writeFileSync(join(bin, 'ssh'), '#!/bin/sh\nfor a; do last="$a"; done\nexec sh -c "$last"\n');
  writeFileSync(join(bin, 'cat'), `#!/bin/sh\nif [ "$1" = /proc/meminfo ]; then exec /bin/cat ${join(bin, 'meminfo')}; fi\nexec /bin/cat "$@"\n`);
  writeFileSync(join(bin, 'vmstat'), `#!/bin/sh\nexec /bin/cat ${join(bin, 'vmstat.out')}\n`);
  for (const f of ['ssh', 'cat', 'vmstat']) chmodSync(join(bin, f), 0o755);
  return spawnSync('sh', [env.GOD_SPAWN_GATE_PATH || GATE, 'brother-vm'], {
    env: { ...process.env, PATH: `${bin}:${process.env.PATH}`, ...env }, encoding: 'utf8',
  });
}

test('linux: holds the reading brother-vm dropped at (12% free, swap 8186 of 8191 MB)', { skip }, () => {
  const r = remoteGate(linuxReading({ availPct: 12, swapUsedMb: 8186, idle: 13 }));
  assert.equal(r.status, 1, r.stdout + r.stderr);
  assert.match(r.stdout, /^HOLD target=brother-vm mem_free=12% \(min 20%\) swap_used=99% \(max 50%\)/);
});

test('linux: allows with 30% free, swap a quarter used and no paging', { skip }, () => {
  const r = remoteGate(linuxReading({ availPct: 30, swapUsedMb: 2048 }));
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.match(r.stdout, /^ALLOW target=brother-vm mem_free=30% \(min 20%\) swap_used=25% \(max 50%\) swap_io=0KB\/s \(max 1024KB\/s\) cpu_idle=90%/);
});

test('linux: the free-memory floor is 20%: 19% holds, 20% allows', { skip }, () => {
  assert.equal(remoteGate(linuxReading({ availPct: 19, swapUsedMb: 0 })).status, 1);
  assert.equal(remoteGate(linuxReading({ availPct: 20, swapUsedMb: 0 })).status, 0);
});

test('linux: swap above 50% holds even with free memory (ADR 0035 item 5): 51% holds, 50% allows', { skip }, () => {
  const r = remoteGate(linuxReading({ availPct: 33, swapUsedMb: Math.ceil(SWAP_TOTAL_KB * 0.51 / 1024) }));
  assert.equal(r.status, 1, r.stdout);
  assert.match(r.stdout, /swap_used=51% \(max 50%\)/);
  assert.equal(remoteGate(linuxReading({ availPct: 33, swapUsedMb: Math.ceil(SWAP_TOTAL_KB * 0.5 / 1024) })).status, 0);
});

test('linux: paging in and out at 1 MB/s or more holds', { skip }, () => {
  const r = remoteGate(linuxReading({ availPct: 30, swapUsedMb: 1024, si: 600, so: 500 }));
  assert.equal(r.status, 1, r.stdout);
  assert.match(r.stdout, /swap_io=1100KB\/s \(max 1024KB\/s\)/);
  assert.equal(remoteGate(linuxReading({ availPct: 30, swapUsedMb: 1024, si: 500, so: 500 })).status, 0);
});

test('linux: a machine with no swap is read as 0% used', { skip }, () => {
  const reading = linuxReading({ availPct: 40, swapUsedMb: 0 });
  reading.meminfo = reading.meminfo.replace(/SwapTotal:.*\nSwapFree:.*/, 'SwapTotal:             0 kB\nSwapFree:              0 kB');
  const r = remoteGate(reading);
  assert.equal(r.status, 0, r.stdout);
  assert.match(r.stdout, /swap_used=0%/);
});

test('linux: MIN_MEM_FREE_PCT and MAX_SWAP_USED_PCT move the limits', { skip }, () => {
  assert.equal(remoteGate(linuxReading({ availPct: 25, swapUsedMb: 0 }), { MIN_MEM_FREE_PCT: '30' }).status, 1);
  assert.equal(remoteGate(linuxReading({ availPct: 40, swapUsedMb: 4096 }), { MAX_SWAP_USED_PCT: '40' }).status, 1);
});

// Joint with #697 (sf-install copies god/worker into GOD's home on every machine): the gate GOD's queue runs from its home is
// god/worker/spawn-gate.sh, so it must give the answer the dispatcher's gate gives, or a queue job spills onto a machine out of swap.
const WORKER_GATE = join(dirname(fileURLToPath(import.meta.url)), '..', 'god', 'worker', 'spawn-gate.sh');

test("linux: the gate sf-install puts in GOD's home holds brother-vm's drop reading as the dispatcher's gate does", { skip }, () => {
  const reading = linuxReading({ availPct: 33, swapUsedMb: 8186 });
  const ours = remoteGate(reading);
  const home = remoteGate(reading, { GOD_SPAWN_GATE_PATH: WORKER_GATE });
  assert.equal(ours.status, 1, ours.stdout);
  assert.equal(home.status, 1, home.stdout);
});
