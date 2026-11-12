import test from 'node:test';
import assert from 'node:assert/strict';
import { FOREGROUND_LIMIT_SECONDS, foregroundWait, isBareSleep, sleepSeconds } from './foreground.mjs';

// The command hackathon-120 ran again and again, holding itself 295 s each time.
export const OWNER_COMMAND = 'sleep 295; tail -2 /tmp/ship-636b.log';

export const waits = [
  OWNER_COMMAND,
  'sleep 295',
  'sleep 295 && tail -2 /tmp/ship-636b.log',
  'sleep 295 || true',
  'cd /tmp; sleep 295; tail -2 /tmp/ship-636b.log',
  'tail -2 /tmp/ship-636b.log; sleep 295; tail -2 /tmp/ship-636b.log',
  'sleep 60; sleep 60',
  'sleep 15; echo a; sleep 15',
  'sleep 5m',
  'sleep 1h; echo done',
  'sleep infinity',
  'sleep $DELAY',
  'time sleep 300',
  'timeout 400 sleep 300',
  'nohup sleep 300',
  'X=1 sleep 300',
  '(sleep 300; echo x)',
  'echo start\nsleep 295\ntail -2 /tmp/ship-636b.log',
  'while ! grep -q PASS /tmp/ship-636b.log; do sleep 5; done',
  'until test -f /tmp/done; do sleep 10; done; cat /tmp/done',
  'while true; do tail -2 /tmp/ship-636b.log; sleep 30; done',
  'for i in 1 2 3 4 5 6 7 8 9 10; do sleep 10; tail -1 log; done',
  'for i in $(seq 1 60); do sleep 5; done',
  'watch -n 5 tail -2 /tmp/ship-636b.log',
  'bin/ship gate --report r & wait',
  'npm test & wait $!',
  'tail -f /tmp/ship-636b.log',
  'tail -n 2 -F /tmp/ship-636b.log',
];

export const runs = [
  'sleep 3',
  'sleep 20',
  'sleep 10; tail -2 /tmp/ship-636b.log',
  'tail -2 /tmp/ship-636b.log',
  'git status --short',
  'echo "sleep 300"',
  "ao send --message 'wait for the gate, then sleep 300'",
  'grep -n "watch" README.md',
  'npm test',
  'bin/ship gate --report r',
  'cat file | while read line; do echo "$line"; done',
  'for f in *.md; do wc -l "$f"; done',
  'echo watch # sleep 300',
  'ls /tmp/watch',
];

test('waiting commands are flagged', () => {
  for (const command of waits) assert.ok(foregroundWait(command), `should flag: ${command}`);
});

test('ordinary commands run as before', () => {
  for (const command of runs) assert.equal(foregroundWait(command), undefined, `should run: ${command}`);
});

test('the owner\'s command, with its reason', () => {
  assert.equal(foregroundWait(OWNER_COMMAND), 'it sleeps 295 s');
  assert.equal(FOREGROUND_LIMIT_SECONDS, 20);
  assert.equal(foregroundWait('sleep 295', 300), undefined, 'the limit is a parameter');
  assert.match(foregroundWait('while ! grep -q PASS log; do sleep 5; done'), /while` loop polls/u);
  assert.match(foregroundWait('watch -n 5 ls'), /watch/u);
  assert.match(foregroundWait('npm test & wait'), /`wait`/u);
});

test('sleep arguments', () => {
  assert.equal(sleepSeconds(['295']), 295);
  assert.equal(sleepSeconds(['1m', '30s']), 90);
  assert.equal(sleepSeconds(['0.5']), 0.5);
  assert.equal(sleepSeconds(['inf']), Infinity);
  assert.equal(sleepSeconds(['$N']), Infinity);
});

test('bare sleep', () => {
  assert.equal(isBareSleep('sleep 10'), true);
  assert.equal(isBareSleep(OWNER_COMMAND), false);
  assert.equal(isBareSleep('echo sleep'), false);
});
