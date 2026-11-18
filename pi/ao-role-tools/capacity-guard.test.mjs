import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { CAPACITY_BIN, capacityBlock, overrideAttempt, spawnProjects } from './capacity-guard.mjs';
import { guardWorkerCall } from './worker-gate.mjs';

const answer = (code, stdout = '') => { const calls = []; return { calls, exec: async (...args) => { calls.push(args); return { code, stdout, stderr: '' }; } }; };

test('the guard calls software-factory bin/machine capacity in the same checkout', () => {
  assert.ok(CAPACITY_BIN.endsWith('/libexec/capacity'));
  assert.ok(existsSync(CAPACITY_BIN), CAPACITY_BIN);
});

test('spawnProjects finds every ao spawn and its project', () => {
  const env = { AO_PROJECT_ID: 'hackathon' };
  assert.deepEqual(spawnProjects('ao spawn --project paino --prompt "x"', env), ['paino']);
  assert.deepEqual(spawnProjects('ao spawn --project=braise --name y', env), ['braise']);
  assert.deepEqual(spawnProjects('ao spawn --name y --prompt "spawn --project other"', env), ['hackathon']);
  assert.deepEqual(spawnProjects('cd /x && /usr/local/bin/ao spawn --standalone --agent pi', env), ['']);
  assert.deepEqual(spawnProjects('ao status; ao spawn --project a; ao spawn --project b', env), ['a', 'b']);
  assert.deepEqual(spawnProjects('ao session ls --json', env), []);
  assert.deepEqual(spawnProjects('echo ao spawn', env), [], 'only ao spawn as a command, not as an argument of echo');
});

test('room (exit 0) lets the spawn run; refused (1) and unmeasured (2, error) block it with bin/machine capacity\'s words', async () => {
  const room = answer(0, 'capacity: room');
  assert.equal(await capacityBlock('ao spawn --project paino', { exec: room.exec }), undefined);
  assert.deepEqual(room.calls[0].slice(0, 2), [CAPACITY_BIN, ['check', '--project', 'paino']]);
  const full = answer(1, 'capacity: spawn refused: 6 live workers in paino, the cap is 6\nCheapest to retire first:\n  - paino-3');
  const refused = await capacityBlock('ao spawn --project paino', { exec: full.exec });
  assert.equal(refused.block, true);
  assert.match(refused.reason, /no room.*the cap is 6.*paino-3.*owner/su);
  assert.match((await capacityBlock('ao spawn --project paino', { exec: answer(2, 'cannot measure').exec })).reason, /could not be measured/u);
  const thrown = await capacityBlock('ao spawn --project p', { exec: async () => { throw new Error('ENOENT'); } });
  assert.match(thrown.reason, /could not be measured.*ENOENT/su);
  const none = answer(1);
  assert.equal(await capacityBlock('ao status', { exec: none.exec }), undefined);
  assert.equal(none.calls.length, 0);
});

test('the owner override cannot be run or forged from a session', async () => {
  for (const command of ['bin/machine capacity override --minutes 60 --reason x', '/x/software-factory/bin/machine capacity override --clear',
    'bin/capacity override --minutes 60 --reason x', '/x/software-factory/bin/capacity override --clear',
    'echo {} > ~/.ao/data/capacity-override.json']) {
    assert.ok(overrideAttempt(command), command);
    assert.match((await capacityBlock(command, { exec: answer(0).exec })).reason, /owner's alone/u);
  }
  assert.equal(overrideAttempt('bin/machine capacity check --project x'), false);
  assert.equal(overrideAttempt('bin/capacity check --project x'), false);
});

test('the worker gate does not by itself refuse ao spawn: the capacity guard decides', () => {
  assert.equal(guardWorkerCall({ toolName: 'bash', input: { command: 'ao spawn --project paino' } }, { cwd: process.cwd(), env: {} }), undefined);
});
