"""libexec/durable-run against a real DBOS worker and SQLite database (sf#232): a killed worker's run resumes at the first unfinished
step, a finished step never runs again for the same commit, a model step waits for its answer or a headless agent, and a failed step
waits for a retry."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DURABLE = ROOT / 'libexec' / 'durable-run'

SKILL = """\
---
name: probe
description: a test procedure
metadata:
  aip-version: "0.6a1"
---

```yaml
purpose: test
trigger_when: [test]
do_not_use_when: [never]
steps:
  - {name: one, kind: execution, description: one, inputs: [{name: x, type: string}], script: scripts/step.py, command: [python, step.py, one], outputs: [{name: a, type: string}], inputs_to: two}
  - {name: two, kind: execution, description: two, inputs: [{name: a, type: string}], script: scripts/step.py, command: [python, step.py, two], outputs: [{name: b, type: string}], inputs_to: three}
  - {name: three, kind: execution, description: three, inputs: [{name: b, type: string}], script: scripts/step.py, command: [python, step.py, three], outputs: [{name: c, type: string}], inputs_to: review}
  - {name: review, kind: client_task, description: review, inputs: [{name: a, type: string}, {name: c, type: string}], template: assets/review.md, outputs: [{name: verdict, type: string}], inputs_to: route}
  - {name: route, kind: router, description: route, branch_on: verdict, branches: {ship: end, fix: end}}
  - {name: end, kind: end, description: done, inputs: [{name: c, type: string}, {name: verdict, type: string}]}
```
"""

STEP = """\
import json, os, sys, time
from pathlib import Path
name = sys.argv[1]
data = json.load(sys.stdin)
work = Path(os.environ['AIP_WORKDIR'])
with open(work / 'log', 'a') as log:
    log.write(f'start {name}\\n')
(work / 'detach').write_text(os.environ.get('SHIP_DETACH', ''))
if name == 'two':
    while not (work / 'release').exists():
        time.sleep(0.1)
if name == 'three' and not (work / 'fixed').exists():
    sys.exit('three: not fixed yet')
with open(work / 'log', 'a') as log:
    log.write(f'end {name}\\n')
key = {'one': 'a', 'two': 'b', 'three': 'c'}[name]
print(json.dumps({key: key + '-' + str(data['state'])}))
"""

AGENT = """\
import sys
task = sys.stdin.read()
print('I looked at it.')
print('{"verdict": "ship"}' if 'Review a=' in task else 'no json')
"""


@unittest.skipUnless(shutil.which('uv') or (Path.home() / '.local/bin/uv').exists(), 'durable-run runs on uv')
class DurableRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.skill = self.tmp / 'probe'
        (self.skill / 'scripts').mkdir(parents=True)
        (self.skill / 'assets').mkdir()
        (self.skill / 'SKILL.md').write_text(SKILL)
        (self.skill / 'scripts' / 'step.py').write_text(STEP)
        (self.skill / 'assets' / 'review.md').write_text('Review a={a} c={c} in {meta.name}.\n')
        self.work = self.tmp / 'work'
        self.work.mkdir()
        for args in (['init', '-q'], ['-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '--allow-empty', '-m', 'one']):
            subprocess.run(['git', '-C', str(self.work), *args], check=True)
        self.env = {**os.environ, 'DURABLE_DB': str(self.tmp / 'runs.sqlite'), 'DURABLE_WAIT': '60'}
        self.env.pop('DURABLE_REEXEC', None)
        (self.tmp / 'in.json').write_text('{"x": "go"}')
        self.workers = []

    def tearDown(self):
        # The worker is uv and the Python it starts, in a session of their own: stop the whole group, or the Python outlives the test.
        for worker in self.workers:
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            worker.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def durable(self, *args, env=None):
        return subprocess.run([str(DURABLE), *args], check=False, capture_output=True, text=True, env=env or self.env, timeout=120)

    def worker(self, env=None):
        worker = subprocess.Popen(
            [str(DURABLE), 'worker'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env or self.env, start_new_session=True
        )
        self.workers.append(worker)
        return worker

    def log(self):
        path = self.work / 'log'
        return path.read_text().splitlines() if path.exists() else []

    def wait_for(self, check, seconds=90):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if check():
                return
            time.sleep(0.2)
        self.fail(f'timed out; log: {self.log()}')

    def start(self, *extra):
        done = self.durable(
            'start', str(self.skill), '--input', str(self.tmp / 'in.json'), '--workdir', str(self.work), '--no-wait', *extra
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_a_killed_worker_resumes_at_the_first_unfinished_step(self):
        first = self.worker()
        run = self.start()
        self.wait_for(lambda: 'start two' in self.log())
        os.killpg(first.pid, signal.SIGKILL)
        first.wait()
        (self.work / 'release').touch()
        (self.work / 'fixed').touch()
        self.worker()
        self.wait_for(lambda: 'end three' in self.log())
        self.assertEqual(self.log(), ['start one', 'end one', 'start two', 'start two', 'end two', 'start three', 'end three'])

        # The same skill, worktree, commit and input is the same run: starting it again runs nothing again and shows its pause.
        again = self.durable('start', str(self.skill), '--input', str(self.tmp / 'in.json'), '--workdir', str(self.work))
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn('Review a=a-', again.stdout)
        self.assertIn(f'resume {run}', again.stdout)
        self.assertEqual(self.log().count('start one'), 1)

        answer = self.tmp / 'answer.json'
        answer.write_text('{"verdict": "ship"}')
        done = self.durable('answer', run, '--input', str(answer))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)['status'], 'done')
        self.assertEqual(json.loads(done.stdout)['result']['verdict'], 'ship')

    def test_a_failed_step_waits_for_a_retry_and_a_fix_after_the_run_ended_is_a_new_run(self):
        (self.work / 'release').touch()
        self.worker()
        run = self.start()
        shown = self.durable('start', str(self.skill), '--input', str(self.tmp / 'in.json'), '--workdir', str(self.work))
        self.assertIn('Step three failed', shown.stdout)
        self.assertIn('not fixed yet', shown.stdout)
        (self.work / 'fixed').touch()
        retried = self.durable('answer', run)
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.assertIn('Review a=', retried.stdout)
        self.assertEqual(self.log().count('start one'), 1)

        answer = self.tmp / 'answer.json'
        answer.write_text('{"verdict": "fix"}')
        self.assertEqual(json.loads(self.durable('answer', run, '--input', str(answer)).stdout)['status'], 'done')
        # Once the run ended, a new commit (the fix) is a new run.
        self.commit(self.work, 'two')
        self.assertNotEqual(self.start(), run)

    def commit(self, folder, message):
        subprocess.run(
            ['git', '-C', str(folder), '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '--allow-empty', '-m', message],
            check=True,
        )

    def worktree(self, name):
        folder = self.tmp / name
        folder.mkdir()
        subprocess.run(['git', '-C', str(folder), 'init', '-q'], check=True)
        self.commit(folder, name)
        (folder / 'release').touch()
        (folder / 'fixed').touch()
        return folder

    def test_runs_waiting_for_an_answer_never_stop_a_new_run_from_starting(self):
        (self.work / 'release').touch()
        (self.work / 'fixed').touch()
        self.worker()
        self.start()
        self.wait_for(lambda: 'end three' in self.log())
        for name in ('second', 'third'):
            folder = self.worktree(name)
            done = self.durable('start', str(self.skill), '--input', str(self.tmp / 'in.json'), '--workdir', str(folder), '--wait', '60')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn('Review a=', done.stdout)

    def test_a_start_attaches_to_the_run_going_in_its_worktree_though_head_moved(self):
        (self.work / 'release').touch()
        (self.work / 'fixed').touch()
        self.worker()
        run = self.start()
        self.wait_for(lambda: 'end three' in self.log())
        # The run's own steps move HEAD (ship-review's prepare merges main); a session that starts again after a restart attaches.
        self.commit(self.work, 'merge main')
        self.assertEqual(self.start(), run)
        self.assertEqual(self.log().count('start one'), 1)

    def test_an_agent_that_fails_stops_the_run_at_its_step_with_a_note(self):
        (self.work / 'release').touch()
        (self.work / 'fixed').touch()
        env = {**self.env, 'DURABLE_AGENT': json.dumps([sys.executable, '-c', 'import sys; sys.exit(3)'])}
        self.worker(env=env)
        done = self.durable(
            'start', str(self.skill), '--input', str(self.tmp / 'in.json'), '--workdir', str(self.work), '--agent-steps', 'review', env=env
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('(the agent exited with 3', done.stdout)
        self.assertIn('Answer as JSON with ["verdict"]', done.stdout)
        # Every step's ship command stays in the step instead of detaching (sf#231), so the worker sees it end.
        self.assertEqual((self.work / 'detach').read_text(), '0')

    def test_an_agent_step_is_answered_by_a_headless_agent(self):
        (self.work / 'release').touch()
        (self.work / 'fixed').touch()
        agent = self.tmp / 'agent.py'
        agent.write_text(AGENT)
        env = {**self.env, 'DURABLE_AGENT': json.dumps([sys.executable, str(agent)])}
        self.worker(env=env)
        done = self.durable(
            'start', str(self.skill), '--input', str(self.tmp / 'in.json'), '--workdir', str(self.work), '--agent-steps', 'review', env=env
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            json.loads(done.stdout)['result'], {'c': 'c-' + str({'b': 'b-' + str({'a': 'a-' + str({'x': 'go'})})}), 'verdict': 'ship'}
        )


if __name__ == '__main__':
    unittest.main()
