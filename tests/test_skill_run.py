"""bin/sdlc skill-run against the real aip, with a skill built in a temporary folder and every state folder moved there too."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SKILL_RUN = Path(__file__).resolve().parent.parent / 'libexec' / 'skill-run'
PROCEDURE = """```yaml
purpose: A test procedure.
trigger_when: [A test runs it.]
requires:
  interpreter: {name: python, version: "3.10"}
steps:
  - name: work
    kind: execution
    description: Runs the test's script.
    inputs: [{name: x, type: string}]
    script: scripts/work.py
    outputs: [{name: y, type: string}]
    inputs_to: ask
  - name: ask
    kind: client_task
    description: Hands work to the agent.
    inputs: [{name: y, type: string}]
    template: assets/ask.md
    outputs: [{name: z, type: string}]
    inputs_to: end
  - name: end
    kind: end
    description: Done.
    inputs: [{name: z, type: string}]
```
"""
RESULT = "import json, sys\nstate = json.load(sys.stdin)['state']\n"
ANSWER = "json.dump({'y': state['x'] + '!'}, sys.stdout)\n"


class SkillRun(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='skill-run-test-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.home = self.root / 'home'
        self.env = {
            **os.environ,
            'SKILL_RUN_HOME': str(self.home),
            'AIP_HOME': str(self.root / 'aip'),
            'SKILL_RUN_ENV_FILE': str(self.root / 'no.env'),
            'DURABLE_DB': str(self.root / 'durable' / 'runs.sqlite'),
        }
        self.input = self.root / 'input.json'
        self.input.write_text('{"x": "hi"}')
        self.skill = self.make_skill(self.root / 'one' / 'demo')
        self.write_script(ANSWER)

    def make_skill(self, folder):
        for part in ('scripts', 'assets', 'source'):
            (folder / part).mkdir(parents=True)
        runtime = subprocess.run(['aip-spec', 'runtime'], capture_output=True, text=True, check=True).stdout.rstrip()
        (folder / 'SKILL.md').write_text(
            f'---\nname: demo\ndescription: A test skill.\nmetadata:\n  aip-version: "0.6a1"\n---\n\n{runtime}\n\n{PROCEDURE}'
        )
        (folder / 'assets' / 'ask.md').write_text('Please do {y}\n')
        (folder / 'source' / 'README.md').write_text('A test.\n')
        return folder

    def write_script(self, body, skill=None):
        ((skill or self.skill) / 'scripts' / 'work.py').write_text(RESULT + body)

    def run_tool(self, *arguments):
        return subprocess.run([str(SKILL_RUN), *arguments], capture_output=True, text=True, env=self.env, cwd=self.root)

    def start_in_background(self, skill=None):
        return subprocess.Popen(
            [str(SKILL_RUN), str(skill or self.skill), '--input', str(self.input)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.env,
            cwd=self.root,
        )

    def log(self):
        path = self.home / 'runs' / 'demo.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def run_id(self):
        return next((self.home / 'runs' / 'paused').glob('*.json')).stem

    def wait_for(self, path):
        deadline = time.time() + 30
        while not path.exists():
            self.assertLess(time.time(), deadline, f'{path} never appeared')
            time.sleep(0.02)

    def answer(self, value='done'):
        path = self.root / 'answer.json'
        path.write_text(json.dumps({'z': value}))
        return self.run_tool('--resume', self.run_id(), '--input', str(path))

    def test_a_pause_prints_only_the_rendered_task_and_how_to_answer(self):
        run = self.run_tool(str(self.skill), '--input', str(self.input))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(run.stdout.startswith('Please do hi!'))
        self.assertIn(f'skill-run --resume {self.run_id()}', run.stdout)
        self.assertIn('"z": "string"', run.stdout)
        self.assertNotIn('"state"', run.stdout)

    def test_the_log_has_one_line_per_step(self):
        self.run_tool(str(self.skill), '--input', str(self.input))
        self.assertEqual([line['step'] for line in self.log()], ['work'])
        done = self.answer()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)['done'])
        work, ask = self.log()
        self.assertEqual(
            [work['step'], work['kind'], work['outputs'], work['pause'], work['error']], ['work', 'execution', ['y'], None, None]
        )
        self.assertEqual(
            [ask['step'], ask['kind'], ask['outputs'], ask['pause'], ask['error']], ['ask', 'client_task', ['z'], 'client_task', None]
        )
        self.assertEqual(ask['run_id'], work['run_id'])
        self.assertTrue(all(line['started_at'] and line['ended_at'] for line in (work, ask)))

    def test_a_second_run_of_the_same_skill_is_skipped_with_a_clear_message(self):
        go = self.root / 'go'
        running = self.root / 'running'
        self.write_script(
            f'import pathlib, time\npathlib.Path({str(running)!r}).touch()\nwhile not pathlib.Path({str(go)!r}).exists(): time.sleep(0.02)\n{ANSWER}'
        )
        first = self.start_in_background()
        self.wait_for(running)
        second = self.run_tool(str(self.skill), '--input', str(self.input))
        self.assertEqual(second.returncode, 75)
        self.assertIn('skipped: demo is already running', second.stderr)
        go.touch()
        first.communicate(timeout=30)
        self.assertEqual(first.returncode, 0)
        self.assertEqual(len(self.log()), 1)

    def test_the_lock_is_gone_once_a_run_pauses_or_ends(self):
        self.assertEqual(self.run_tool(str(self.skill), '--input', str(self.input)).returncode, 0)
        self.assertEqual(self.run_tool(str(self.skill), '--input', str(self.input)).returncode, 0)

    def test_the_same_skill_in_another_checkout_is_not_skipped(self):
        go = self.root / 'go'
        running = self.root / 'running'
        self.write_script(
            f'import pathlib, time\npathlib.Path({str(running)!r}).touch()\nwhile not pathlib.Path({str(go)!r}).exists(): time.sleep(0.02)\n{ANSWER}'
        )
        other = self.make_skill(self.root / 'two' / 'demo')
        self.write_script(ANSWER, other)
        first = self.start_in_background()
        self.wait_for(running)
        self.assertEqual(self.run_tool(str(other), '--input', str(self.input)).returncode, 0)
        go.touch()
        first.communicate(timeout=30)

    def test_a_failing_script_fails_the_run(self):
        self.write_script("sys.stderr.write('boom')\nsys.exit(3)\n")
        run = self.run_tool(str(self.skill), '--input', str(self.input))
        self.assertEqual(run.returncode, 1)
        self.assertEqual(json.loads(run.stdout)['error'], 'script_failed')
        self.assertIn('boom', run.stdout)
        [line] = self.log()
        self.assertEqual([line['step'], line['error'], line['outputs']], ['work', 'script_failed', []])

    def test_it_stops_what_a_step_left_running(self):
        pid_file = self.root / 'pid'
        self.write_script(
            f"import pathlib, subprocess\nchild = subprocess.Popen(['sleep', '300'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\npathlib.Path({str(pid_file)!r}).write_text(str(child.pid))\n{ANSWER}"
        )
        self.assertEqual(self.run_tool(str(self.skill), '--input', str(self.input)).returncode, 0)
        pid = int(pid_file.read_text())
        deadline = time.time() + 5
        while time.time() < deadline and subprocess.run(
            ['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True
        ).stdout.strip()[:1] not in ('', 'Z'):
            time.sleep(0.05)
        self.assertIn(subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()[:1], ('', 'Z'))

    def test_a_retry_after_a_failure_resumes_the_same_run(self):
        self.write_script('sys.exit(3)\n')
        failed = json.loads(self.run_tool(str(self.skill), '--input', str(self.input)).stdout)
        self.write_script(ANSWER)
        retry = self.run_tool('--resume', failed['run_id'])
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertEqual([line['error'] for line in self.log()], ['script_failed', None])

    def test_resuming_a_run_that_does_not_exist_says_so(self):
        run = self.run_tool('--resume', 'nosuchrun')
        self.assertEqual(run.returncode, 2)
        self.assertIn('no run nosuchrun', run.stderr)

    def test_the_report_counts_steps_and_names_what_is_waiting(self):
        self.run_tool(str(self.skill), '--input', str(self.input))
        report = self.run_tool('report').stdout
        self.assertIn('demo: 1 runs, 0 with a failed step', report)
        self.assertRegex(report, r'work\s+execution\s+1\s+0')
        self.assertRegex(report, r'waiting now: run \S+ at ask \(client_task\)')
        self.answer()
        report = self.run_tool('report').stdout
        self.assertRegex(report, r'ask\s+client_task\s+1\s+0')
        self.assertNotIn('waiting now', report)

    def test_the_report_with_nothing_logged_says_so(self):
        self.assertIn('No runs logged yet', self.run_tool('report').stdout)


if __name__ == '__main__':
    unittest.main()


class SkillRunDurable(unittest.TestCase):
    """With a durable worker running, a start and a resume go to libexec/durable-run (here a stand-in that prints its arguments)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='skill-run-durable-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / 'durable').mkdir()
        fake = self.root / 'durable-run'
        fake.write_text('#!/bin/sh\necho "durable-run $*"\n')
        fake.chmod(0o755)
        # A live process whose command names durable-run stands in for the worker; the pid check reads its command.
        sleeper = self.root / 'durable-run-worker'
        sleeper.write_text('#!/bin/sh\nsleep 120\n')
        sleeper.chmod(0o755)
        self.worker = subprocess.Popen([str(sleeper)])
        self.addCleanup(self.worker.wait)
        self.addCleanup(self.worker.kill)
        self.env = {
            **os.environ,
            'SKILL_RUN_HOME': str(self.root / 'home'),
            'AIP_HOME': str(self.root / 'aip'),
            'DURABLE_DB': str(self.root / 'durable' / 'runs.sqlite'),
            'SKILL_RUN_DURABLE_BIN': str(fake),
            'SKILL_RUN_AGENT_STEPS': 'ui-review',
        }

    def run_skill(self, *args, **env):
        return subprocess.run([str(SKILL_RUN), *args], capture_output=True, text=True, env={**self.env, **env}, check=False)

    def test_a_start_goes_to_the_durable_worker_when_one_runs(self):
        (self.root / 'durable' / 'worker.pid').write_text(str(self.worker.pid))
        done = self.run_skill(str(self.root / 'skill'), '--workdir', str(self.root))
        self.assertEqual(done.stdout.strip(), f'durable-run start {self.root / "skill"} --workdir {self.root} --agent-steps ui-review')

    def test_a_procedure_with_a_decision_step_stays_on_aip_beside_a_live_worker(self):
        # The worker has no decision model; the loop's eligibility and propose need aip's (sf#237).
        (self.root / 'durable' / 'worker.pid').write_text(str(self.worker.pid))
        (self.root / 'skill').mkdir()
        (self.root / 'skill' / 'SKILL.md').write_text('```yaml\nsteps:\n  - {name: verdict, kind: decision}\n```\n')
        done = self.run_skill(str(self.root / 'skill'), '--workdir', str(self.root))
        self.assertNotIn('durable-run start', done.stdout)
        self.assertNotIn('no durable worker', done.stderr)

    def test_a_durable_run_id_is_answered_by_the_worker(self):
        done = self.run_skill('--resume', 'ab' * 12)
        self.assertEqual(done.stdout.strip(), f'durable-run answer {"ab" * 12}')

    def test_without_a_live_worker_or_with_durable_off_a_run_stays_on_aip(self):
        (self.root / 'durable' / 'worker.pid').write_text('999999')
        self.assertNotIn('durable-run start', self.run_skill(str(self.root / 'skill')).stdout)
        # A pid macOS gave to another process is not the worker.
        (self.root / 'durable' / 'worker.pid').write_text(str(os.getpid()))
        self.assertNotIn('durable-run start', self.run_skill(str(self.root / 'skill')).stdout)
        (self.root / 'durable' / 'worker.pid').write_text(str(self.worker.pid))
        self.assertNotIn('durable-run start', self.run_skill(str(self.root / 'skill'), SKILL_RUN_DURABLE='0').stdout)
