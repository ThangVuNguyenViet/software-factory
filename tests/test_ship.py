"""bin/ship gate in a temporary git repository: each check in ship.json runs as its own step and is recorded in gate.json."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SHIP = Path(__file__).resolve().parent.parent / 'bin' / 'ship'


class ShipGateSteps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = root / 'repo'
        self.report = root / 'report'
        self.repo.mkdir()
        # A fake sysctl: memory pressure is normal unless the test writes another level to this file.
        self.level = root / 'level'
        self.level.write_text('1')
        sysctl = root / 'sysctl'
        sysctl.write_text(f'#!/bin/sh\ncat {self.level}\n')
        sysctl.chmod(0o755)
        self.env = {
            **os.environ,
            'SHIP_SYSCTL': str(sysctl),
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'SHIP_MEMORY_POLL_SECONDS': '0.1',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.git('init', '-q', '-b', 'main')
        (self.repo / 'a.py').write_text('a = 1\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('switch', '-qc', 'work')
        # Not Markdown, so the gate cannot skip its suite.
        (self.repo / 'b.py').write_text('b = 2\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'work')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def config(self, value):
        (self.repo / 'ship.json').write_text(json.dumps(value))

    def ship(self, *args):
        return subprocess.run([str(SHIP), *args], cwd=self.repo, env=self.env, text=True, capture_output=True)

    def gate(self, *extra):
        return self.ship('gate', '--report', str(self.report), '--base', 'main', *extra)

    def gate_json(self):
        return json.loads((self.report / 'gate.json').read_text())

    def test_a_second_step_that_fails_records_both_steps_and_refuses_approval(self):
        self.config({'steps': [{'name': 'lint', 'run': 'true'}, {'name': 'tests', 'run': 'exit 3'}]})
        done = self.gate()
        self.assertEqual(done.returncode, 3, done.stderr)
        result = self.gate_json()
        self.assertFalse(result['ok'])
        self.assertEqual([(s['step'], s['exitCode']) for s in result['steps']], [('lint', 0), ('tests', 3)])
        self.assertTrue(all('seconds' in s for s in result['steps']))
        (self.report / 'review.md').write_text('**Blocking**\n\n- None.\n')
        refused = self.ship('request-approval', '--report', str(self.report), '--summary', 'x')
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('gate has not passed', refused.stderr)

    def test_steps_after_a_failure_do_not_run_and_are_recorded_as_skipped(self):
        marker = Path(self.tmp.name) / 'ran'
        self.config({'steps': [{'name': 'types', 'run': 'exit 1'}, {'name': 'tests', 'run': f'touch {marker}'}]})
        self.assertEqual(self.gate().returncode, 1)
        self.assertFalse(marker.exists())
        self.assertEqual(self.gate_json()['steps'][1], {'step': 'tests', 'static': False, 'skipped': True})

    def test_static_steps_run_first_whatever_order_they_are_listed_in(self):
        order = Path(self.tmp.name) / 'order'
        self.config(
            {
                'steps': [
                    {'name': 'tests', 'run': f'echo tests >> {order}'},
                    {'name': 'lint', 'run': f'echo lint >> {order}', 'static': True},
                ]
            }
        )
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(order.read_text().split(), ['lint', 'tests'])
        self.assertEqual([s['step'] for s in self.gate_json()['steps']], ['lint', 'tests'])
        self.assertTrue(self.gate_json()['ok'])

    def test_a_plain_gate_string_is_one_step(self):
        self.config({'gate': 'true'})
        self.assertEqual(self.gate().returncode, 0)
        steps = self.gate_json()['steps']
        self.assertEqual(len(steps), 1)
        self.assertEqual((steps[0]['step'], steps[0]['exitCode']), ('gate', 0))

    def test_static_runs_only_the_static_steps_and_never_counts_as_a_full_pass(self):
        marker = Path(self.tmp.name) / 'tests-ran'
        self.config({'steps': [{'name': 'lint', 'run': 'true', 'static': True}, {'name': 'tests', 'run': f'touch {marker}'}]})
        self.assertEqual(self.gate('--static').returncode, 0)
        self.assertFalse(marker.exists())
        result = self.gate_json()
        self.assertTrue(result['staticOnly'])
        self.assertEqual([s['step'] for s in result['steps']], ['lint'])
        (self.report / 'review.md').write_text('**Blocking**\n\n- None.\n')
        refused = self.ship('request-approval', '--report', str(self.report), '--summary', 'x')
        self.assertNotEqual(refused.returncode, 0)
        # The full gate on the same commit is not skipped as "already passed".
        self.assertEqual(self.gate().returncode, 0)
        self.assertTrue(marker.exists())
        self.assertNotIn('staticOnly', self.gate_json())

    def test_static_with_no_static_steps_fails_rather_than_passing_on_nothing(self):
        self.config({'gate': 'true'})
        done = self.gate('--static')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('no static steps', done.stderr)

    def test_a_step_stopped_by_memory_pressure_asks_to_run_again(self):
        # Normal while the gate waits for its turn, then critical once the step runs.
        self.config({'steps': [{'name': 'tests', 'run': f'echo 4 > {self.level}; sleep 30'}]})
        done = self.gate()
        self.assertEqual(done.returncode, 75)
        step = self.gate_json()['steps'][0]
        self.assertTrue(step['stoppedForMemory'])
        self.assertIn('not a failure of the code', done.stdout)
        self.assertIn('not a failure of the code', step['tail'])

    def test_a_failed_step_keeps_its_output_in_a_log_that_gate_json_names_and_the_run_prints_its_tail(self):
        self.config(
            {
                'steps': [
                    {'name': 'lint', 'run': 'echo lint is clean', 'static': True},
                    {'name': 'unit tests', 'run': 'echo "FAIL src/widget.test.ts > renders"; echo "boom on stderr" >&2; exit 3'},
                ]
            }
        )
        done = self.gate()
        self.assertEqual(done.returncode, 3, done.stderr)
        result = self.gate_json()
        lint, tests = result['steps']
        self.assertEqual((result['step'], result['log']), ('unit tests', tests['log']))
        log = Path(tests['log'])
        self.assertEqual(log.parent, (self.report / 'gate-logs').resolve())
        self.assertIn('FAIL src/widget.test.ts > renders', log.read_text())
        self.assertIn('boom on stderr', log.read_text())
        self.assertIn('lint is clean', Path(lint['log']).read_text())
        self.assertNotIn('tail', lint)
        self.assertIn('FAIL src/widget.test.ts > renders', tests['tail'])
        self.assertIn('boom on stderr', tests['tail'])
        # The ship run's output: the step's lines as they came, then the failure line with the log and the tail.
        failure = done.stdout[done.stdout.index('gate FAILED') :]
        self.assertIn(f'gate FAILED at unit tests (exit 3); log {log}', failure)
        self.assertIn('boom on stderr', failure)

    def test_a_long_log_keeps_only_its_last_lines_in_the_tail(self):
        self.config({'steps': [{'name': 'tests', 'run': 'for n in $(seq 1 500); do echo line $n; done; exit 1'}]})
        self.assertEqual(self.gate().returncode, 1)
        step = self.gate_json()['steps'][0]
        self.assertIn('line 1\n', Path(step['log']).read_text())
        self.assertTrue(step['tail'].endswith('line 500'))
        self.assertNotIn('line 400\n', step['tail'])

    def test_secrets_in_a_steps_output_are_blanked_in_the_log_tail_and_stdout(self):
        token = 'tok-' + 'x7' * 12
        password = 'hunter2hunter2'
        self.env['API_TOKEN'] = token
        self.config(
            {
                'gateEnv': {'DB_PASSWORD': password},
                'steps': [
                    {
                        'name': 'tests',
                        'run': f'echo "$API_TOKEN $DB_PASSWORD postgres://app:{password}x@db/x ghp_{"a" * 36}";'
                        # Secrets the step loaded itself, which ship's environment never held.
                        ' echo "STRIPE_SECRET_KEY=loaded-from-dotenv-1 {\\"apiKey\\": \\"loaded-from-dotenv-2\\"} sk_live_0123456789abcdef";'
                        ' exit 1',
                    }
                ],
            }
        )
        done = self.gate()
        self.assertEqual(done.returncode, 1)
        step = self.gate_json()['steps'][0]
        for text in (Path(step['log']).read_text(), step['tail'], done.stdout):
            self.assertNotIn(token, text)
            self.assertNotIn(password, text)
            self.assertNotIn('ghp_aaaa', text)
            self.assertNotIn('loaded-from-dotenv', text)
            self.assertNotIn('sk_live_0123', text)
            self.assertIn('STRIPE_SECRET_KEY=[redacted]', text)

    def test_a_stdout_that_cannot_encode_a_line_does_not_stop_the_step_or_its_log(self):
        # A test runner's check marks on an ASCII stdout: the step still finishes on its own exit code and its log keeps the line.
        self.env['PYTHONIOENCODING'] = 'ascii'
        self.config({'steps': [{'name': 'tests', 'run': 'echo "✓ passed × failed"; exit 1'}]})
        done = self.gate()
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        step = self.gate_json()['steps'][0]
        self.assertIn('✓ passed × failed', Path(step['log']).read_text(encoding='utf-8'))
        self.assertIn('? passed ? failed', done.stdout)

    def test_a_step_that_runs_past_the_time_limit_still_leaves_its_log_and_tail(self):
        self.env['SHIP_GATE_TIMEOUT_SECONDS'] = '1'
        self.config({'steps': [{'name': 'tests', 'run': 'echo started the hung suite; sleep 30'}]})
        done = self.gate()
        self.assertEqual(done.returncode, 124)
        step = self.gate_json()['steps'][0]
        self.assertTrue(step['timedOut'])
        self.assertIn('started the hung suite', step['tail'])
        self.assertIn('ran past its time limit', Path(step['log']).read_text())


if __name__ == '__main__':
    unittest.main()
