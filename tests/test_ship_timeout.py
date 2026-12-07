"""bin/ship gate when a step runs out of time (ADR 0035 item 9, sf#798): the step counts as failed even when it printed a pass and
exited 0 (`flutter test` does that when stopped mid-run, flutter#197721), and it is run again once on a quieter machine.

The machines are real processes: the spawn gate is a script that holds one machine and allows the other, and the ssh program runs the
remote shell line here (as ssh hands it to the remote shell), with QUIET_MACHINE set to the host it was asked for."""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

SHIP = Path(__file__).resolve().parent.parent / 'bin' / 'ship'

# What flutter test does on SIGTERM while its suites load: says all passed and exits 0.
PASSES_WHEN_STOPPED = "trap 'echo \"All tests passed!\"; exit 0' TERM; sleep 8 & wait"
# Passes at once on the quiet machine, hangs (and passes when stopped) anywhere else.
HANGS_HERE = f'[ "$QUIET_MACHINE" = quiet ] && {{ echo "All tests passed!"; exit 0; }}; {PASSES_WHEN_STOPPED}'


def script(path, text):
    path.write_text('#!/bin/sh\n' + text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


class TimedOutStep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.root = root
        self.repo, self.origin, self.report = root / 'repo', root / 'origin.git', root / 'report'
        (root / 'home').mkdir()
        self.hosts = root / 'hosts'
        self.env = {
            **os.environ,
            'HOME': str(root / 'home'),
            'SHIP_GATE_CACHE': 'off',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
            'SHIP_MACHINES': 'busy,quiet',
            'GOD_SPAWN_GATE': script(
                root / 'spawn-gate.sh',
                'case "$1" in quiet) echo "ALLOW target=$1"; exit 0;; *) echo "HOLD target=$1 cpu_idle=2%"; exit 1;; esac\n',
            ),
            # ssh joins its command words with spaces and the remote shell runs them; stdin passes through.
            'SHIP_SSH': script(root / 'ssh', f'host="$1"; shift; echo "$host" >> {self.hosts}; QUIET_MACHINE="$host" exec sh -c "$*"\n'),
        }
        self.env.pop('QUIET_MACHINE', None)
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(self.origin)], check=True)
        self.repo.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('remote', 'add', 'origin', str(self.origin))
        (self.repo / 'a.py').write_text('a = 1\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('push', '-q', 'origin', 'main')
        self.git('switch', '-qc', 'work')
        (self.repo / 'b.py').write_text('b = 2\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'work')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def steps(self, *steps):
        (self.repo / 'ship.json').write_text(json.dumps({'steps': list(steps)}))
        self.git('add', 'ship.json')
        self.git('commit', '-qm', 'ship.json')

    def gate(self):
        return subprocess.run(
            [str(SHIP), 'gate', '--report', str(self.report), '--base', 'main'], cwd=self.repo, env=self.env, text=True, capture_output=True
        )

    def result(self):
        return json.loads((self.report / 'gate.json').read_text())

    def asked(self):
        return self.hosts.read_text().split() if self.hosts.exists() else []

    def test_a_step_stopped_at_its_time_limit_fails_although_it_printed_a_pass_and_exited_0(self):
        self.env['SHIP_MACHINES'] = ''  # no other machine: nothing to run it again on
        self.steps({'name': 'tests', 'run': PASSES_WHEN_STOPPED, 'timeoutMinutes': 0.02})
        done = self.gate()
        self.assertEqual(done.returncode, 124, done.stdout + done.stderr)
        step = self.result()['steps'][0]
        self.assertTrue(step.get('timedOut'), step)
        self.assertEqual(step['exitCode'], 124)
        self.assertFalse(self.result()['ok'])
        self.assertLess(step['seconds'], 7)  # its own limit stopped it, not the sleep ending

    @unittest.skipUnless(shutil.which('timeout'), 'timeout(1) is not installed here')
    def test_a_step_its_own_timeout_stopped_counts_as_timed_out(self):
        self.env['SHIP_MACHINES'] = ''
        self.steps({'name': 'tests', 'run': f'timeout 1 sh -c {json.dumps(PASSES_WHEN_STOPPED)}'})
        self.assertEqual(self.gate().returncode, 124)
        self.assertTrue(self.result()['steps'][0].get('timedOut'))

    def test_a_timed_out_step_runs_again_on_the_quieter_machine_and_its_pass_counts(self):
        self.steps({'name': 'tests', 'run': HANGS_HERE, 'timeoutMinutes': 0.02}, {'name': 'after', 'run': 'true'})
        done = self.gate()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = self.result()
        step = result['steps'][0]
        self.assertTrue(step.get('timedOut'), step)
        self.assertEqual({k: step.get('rerun', {}).get(k) for k in ('machine', 'exitCode')}, {'machine': 'quiet', 'exitCode': 0})
        self.assertTrue(result['ok'])
        self.assertEqual(result['steps'][1]['exitCode'], 0)  # the steps behind it still ran
        self.assertNotIn('busy', self.asked())  # the busy machine's gate held it, so it was never asked
        self.assertIn('quiet', self.asked())
        self.assertIn('All tests passed!', done.stdout)
        self.assertEqual(list((self.root / 'home' / 'tmp' / 'ship-rerun').glob('*')), [])  # its copy is gone

    def test_a_rerun_that_runs_out_of_time_too_keeps_the_step_failed(self):
        self.steps({'name': 'tests', 'run': PASSES_WHEN_STOPPED, 'timeoutMinutes': 0.02})
        self.assertEqual(self.gate().returncode, 124)
        step = self.result()['steps'][0]
        self.assertEqual({k: step.get('rerun', {}).get(k) for k in ('machine', 'exitCode')}, {'machine': 'quiet', 'exitCode': 124})
        self.assertFalse(self.result()['ok'])

    def test_with_every_other_machine_held_the_timed_out_step_stays_failed_and_says_why(self):
        self.env['SHIP_MACHINES'] = 'busy'
        self.steps({'name': 'tests', 'run': HANGS_HERE, 'timeoutMinutes': 0.02})
        self.assertEqual(self.gate().returncode, 124)
        rerun = self.result()['steps'][0].get('rerun', {})
        self.assertIsNone(rerun.get('machine', 'unset'))
        self.assertIn('busy', rerun.get('why', ''))
        self.assertEqual(self.asked(), [])


if __name__ == '__main__':
    unittest.main()
