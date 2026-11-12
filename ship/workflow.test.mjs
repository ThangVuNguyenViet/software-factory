import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { test } from 'node:test';

const workflow = readFileSync(new URL('../.github/workflows/ship-reviewed.yml', import.meta.url), 'utf8');

test('the ship-reviewed workflow is reusable and its caller runs on ready_for_review and by hand', () => {
  assert.match(workflow, /^on:\n {2}workflow_call:/m);
  assert.match(workflow, /types: \[opened, synchronize, reopened, ready_for_review\]/);
  assert.match(workflow, /workflow_dispatch:/);
});

test('it runs the ready gate from software-factory main with bin/pr-ready, never from the PR', () => {
  assert.match(workflow, /repository: ThangVuNguyenViet\/software-factory\n\s+ref: main/);
  assert.match(workflow, /SHIP_PR_READY: .*\/\.software-factory\/bin\/pr-ready/);
  assert.match(workflow, /node \.software-factory\/ship\/ready-gate\.mjs --repo "\$REPO" --pr "\$PR"/);
  assert.match(workflow, /--all/);
  assert.doesNotMatch(workflow, /ref: \$\{\{ github\.head_ref/);
});

test('the pending status never overwrites a review that landed first, and its name comes from ship.json', () => {
  assert.match(workflow, /\.review\.context \/\/ "ship\/reviewed"/);
  assert.match(workflow, /if \[ "\$state" = success \]; then exit 0; fi/);
});

test('CI warns only for now: enforcement is off until every open PR has published its page and the owner agrees', () => {
  assert.equal((workflow.match(/SHIP_REVIEWED_ENFORCE: '[01]'/g) ?? []).length, 1, 'one switch for the whole job');
  assert.match(workflow, /SHIP_REVIEWED_ENFORCE: '0'/);
  // A pending status turns every PR from CLEAN to UNSTABLE, so warn-only posts none.
  assert.match(workflow, /if: github\.event_name == 'pull_request' && env\.SHIP_REVIEWED_ENFORCE == '1'/);
  assert.ok(existsSync(new URL('./publish.mjs', import.meta.url)), 'the step that posts the status is on main for when it is turned on');
});

test('the caller grants the write permissions the reusable workflow asks for, or every run fails at startup', () => {
  const caller = readFileSync(new URL('../.github/workflows/ship-reviewed-checks.yml', import.meta.url), 'utf8');
  for (const permission of ['statuses: write', 'pull-requests: write', 'contents: read']) {
    assert.ok(workflow.includes(permission), permission);
    assert.ok(caller.includes(permission), `the caller lacks ${permission}`);
  }
});
