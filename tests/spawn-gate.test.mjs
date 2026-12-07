// spawn-gate.sh holds a local launch when memory used (app + wired + compressed) is over MAX_MEM_USED_GB (default 18, the whole machine; owner 2026-12-04).
// Restored from god/tests (sf#491) after sf#490 deleted the god/ pack. The gate is libexec/spawn-gate.sh since sf#790 (it lived in
// GOD's home, outside git); GOD_SPAWN_GATE names another one.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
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
