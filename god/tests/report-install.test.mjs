// report.mjs (moved from GOD's orchestrator-report) on a fixture, install.sh into a temp layout, and the Orca
// skill-discovery rules for the skill folder.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { lstatSync, mkdirSync, mkdtempSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { HEAD, PACK, PR, SKILL, launchReviewer, sandbox, verify, writeManifest } from './helpers.mjs';

test('report: approvals, review rounds and the blocked section from the gate state', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  verify(s, writeManifest(s, l, { verdict: 'must-fix' }));
  const fx = join(s.dir, 'fixture');
  mkdirSync(join(fx, 'gh'), { recursive: true });
  writeFileSync(join(fx, 'items.json'), JSON.stringify({ result: { items: [{ number: 34, title: 'Desk', status: 'in_progress', links: [{ kind: 'pr', ref: PR }] }] } }));
  writeFileSync(join(fx, 'work.json'), JSON.stringify({ result: { items: [] } }));
  writeFileSync(join(fx, 'queue.txt'), 'Gate: ALLOW\nQueued jobs: 0\n');
  writeFileSync(join(fx, 'gh', 'Braise-Lab__nestle-vn__323.json'), JSON.stringify({ number: 323, title: 'Desk', state: 'OPEN', headRefOid: HEAD, statusCheckRollup: [] }));
  const r = spawnSync('node', [join(SKILL, 'report.mjs'), '--text', '--fixture', fx], { env: s.env, encoding: 'utf8' });
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /Braise-Lab\/nestle-vn#323 \[open\] @aaaaaaaa .*review rounds 1 full, last 1 must-fix @aaaaaaaa/);
  assert.match(r.stdout, /4b\. BLOCKED, PER ITEM\n  item 34\n    awaiting-fix: .*waiting on implementor ctx_111111111111/);
});

test('install.sh: copies (no links), privileged half read-only, config written, state in a skill folder refused', () => {
  const t = mkdtempSync(join(tmpdir(), 'god-install-'));
  const r = spawnSync(join(PACK, 'install.sh'), ['--bin', join(t, 'gates'), '--skill', join(t, 'home', 'skills', 'god-review-gates'), '--state', join(t, 'state'), '--config', join(t, 'cfg.json')], { encoding: 'utf8' });
  assert.equal(r.status, 0, r.stderr);
  for (const p of ['gates/lib', 'gates/templates', 'home/skills/god-review-gates/scripts/lib']) assert.equal(lstatSync(join(t, p)).isSymbolicLink(), false, p);
  assert.equal(statSync(join(t, 'gates/bin/review-gate.mjs')).mode & 0o222, 0);
  assert.equal(JSON.parse(readFileSync(join(t, 'cfg.json'), 'utf8')).stateDir, join(t, 'state'));
  const q = spawnSync('node', [join(t, 'gates/bin/queue.mjs'), 'status'], { env: { ...process.env, GOD_GATES_CONFIG: join(t, 'cfg.json'), GOD_SPAWN_GATE: '/usr/bin/true', GOD_STATE_DIR: '' }, encoding: 'utf8' });
  assert.equal(q.status, 0, q.stderr);
  const bad = spawnSync(join(PACK, 'install.sh'), ['--bin', join(t, 'g2'), '--skill', join(t, 's2'), '--state', join(t, '.agents', 'skills', 'x')], { encoding: 'utf8' });
  assert.equal(bad.status, 1);
  assert.match(bad.stderr, /inside a skill folder/);
  spawnSync('chmod', ['-R', 'u+w', t]);
});

test('skill folder passes Orca bot-skill discovery: real folder, name = folder, only name and description', () => {
  const dir = join(PACK, 'skill', 'god-review-gates');
  assert.equal(lstatSync(dir).isSymbolicLink(), false);
  const lines = readFileSync(join(dir, 'SKILL.md'), 'utf8').split('\n');
  assert.equal(lines[0], '---');
  const end = lines.findIndex((l, i) => i > 0 && l === '---');
  const fm = Object.fromEntries(lines.slice(1, end).map((l) => { const i = l.indexOf(': '); return [l.slice(0, i), l.slice(i + 2)]; }));
  assert.deepEqual(Object.keys(fm), ['name', 'description']);
  assert.equal(fm.name, 'god-review-gates');
  assert.ok(fm.description.length > 40 && !fm.description.includes(': '), 'description must stay a plain YAML string');
});
