"""bin/ship gate in a temporary git repository: each check in ship.json runs as its own step and is recorded in gate.json."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SHIP = Path(__file__).resolve().parent.parent / 'bin' / 'ship'


class ShipGateSteps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = root / 'repo'
        self.report = root / 'report'
        self.repo.mkdir()
        self.env = {
            **os.environ,
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'PANE_SESSION_ID': '',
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

    def fake_runpane(self, acquire_code=0):
        log = Path(self.tmp.name) / 'runpane.log'
        script = Path(self.tmp.name) / 'runpane'
        script.write_text(f'#!/bin/sh\necho "$@" >> {log}\n[ "$2" = acquire ] && exit {acquire_code}\nexit 0\n')
        script.chmod(0o755)
        self.env.update({'PANE_SESSION_ID': 'pane-1', 'PANE_RUNPANE_BIN': str(script)})
        return log

    def test_in_a_pane_the_steps_run_between_taking_and_releasing_the_gate_lock(self):
        log = self.fake_runpane()
        marker = Path(self.tmp.name) / 'ran'
        self.config({'steps': [{'name': 'tests', 'run': f'cat {log} > {marker}'}]})
        self.assertEqual(self.gate().returncode, 0)
        calls = log.read_text().splitlines()
        self.assertEqual(
            [call.split()[:4] for call in calls], [['lock', 'acquire', '--name', 'ship-gate'], ['lock', 'release', '--name', 'ship-gate']]
        )
        # The lock outlives the gate's own timeout (an hour by default), so a long gate never loses it to a second one.
        self.assertIn('--ttl 65m', calls[0])
        self.assertIn('lock acquire', marker.read_text(), 'the lock was held before the first step ran')
        self.assertNotIn('lock release', marker.read_text(), 'and still held while it ran')

    def test_the_lock_ttl_follows_the_gate_timeout(self):
        log = self.fake_runpane()
        self.config({'timeoutMinutes': 90, 'steps': [{'name': 'tests', 'run': 'true'}]})
        self.assertEqual(self.gate().returncode, 0)
        self.assertIn('--ttl 95m', log.read_text().splitlines()[0])

    def test_gate_run_still_runs_its_command_for_one_release(self):
        # hackathon's ship-gate.mjs, ship/run.sh and capture.py still call `ship gate-run [flags] -- command` (sf#344).
        log = self.fake_runpane()
        marker = Path(self.tmp.name) / 'ran'
        done = self.ship(
            'gate-run', '--label', 'x', '--one-per-worktree', 'ship-run', '--', 'sh', '-c', f'echo "$0" > {marker}; exit 5', 'arg'
        )
        self.assertEqual(done.returncode, 5, done.stderr)
        self.assertEqual(marker.read_text().strip(), 'arg')
        self.assertIn('ship gate-run', done.stderr)
        self.assertFalse(log.exists(), 'it takes no lock and queues nowhere')

    def test_the_lock_is_released_when_a_step_fails(self):
        log = self.fake_runpane()
        self.config({'steps': [{'name': 'tests', 'run': 'exit 3'}]})
        self.assertEqual(self.gate().returncode, 3)
        self.assertIn('lock release --name ship-gate', log.read_text())

    def test_a_gate_that_cannot_get_the_lock_runs_nothing_and_says_so(self):
        log = self.fake_runpane(acquire_code=1)
        marker = Path(self.tmp.name) / 'ran'
        self.config({'steps': [{'name': 'tests', 'run': f'touch {marker}'}]})
        done = self.gate()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('could not take the ship-gate lock', done.stderr)
        self.assertFalse(marker.exists())
        self.assertNotIn('release', log.read_text())

    def test_outside_a_pane_there_is_no_lock_to_take(self):
        log = self.fake_runpane()
        self.env['PANE_SESSION_ID'] = ''
        self.config({'steps': [{'name': 'tests', 'run': 'true'}]})
        self.assertEqual(self.gate().returncode, 0)
        self.assertFalse(log.exists())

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


def local_ci():
    """libexec/local-ci as a module, to record a train's pass the way the train does."""
    path = str(SHIP.parent.parent / 'libexec' / 'local-ci')
    loader = importlib.machinery.SourceFileLoader('local_ci', path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('local_ci', loader))
    loader.exec_module(module)
    return module


class ApprovalWhileWaitingForTheTrain(unittest.TestCase):
    """ship.json "gateMode": "train" (sf#239, sf#262): a head waiting for `ship train` gets its review page before its gate, and nothing
    merges until the train passes it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo, self.report = root / 'repo', root / 'report'
        self.repo.mkdir()
        self.env = {
            **os.environ,
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'SHIP_GATE_CACHE': 'off',
            'SHIP_DETACH': '0',
            'SHIP_REPO': 'o/r',
            'LOCAL_CI_DIR': str(root / 'state'),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.env.pop('SHIP_GATE_NOW', None)
        self.git('init', '-q', '-b', 'main')
        (self.repo / 'ship.json').write_text(json.dumps({'gateMode': 'train', 'steps': [{'name': 'tests', 'run': 'touch ran'}]}))
        (self.repo / 'a.py').write_text('a = 1\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('switch', '-qc', 'work')
        (self.repo / 'b.py').write_text('b = 2\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'work')
        self.head = self.git('rev-parse', 'HEAD')
        self.report.mkdir()
        (self.report / 'base.txt').write_text('main')
        (self.report / 'review.md').write_text('**Blocking**\n\n- None.\n')
        (self.report / 'system.md').write_text('## System\n\n```mermaid\ngraph LR\n  a --> b\n```\n')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def ship(self, *args):
        return subprocess.run([str(SHIP), *args], cwd=self.repo, env=self.env, text=True, capture_output=True, check=False)

    def wait_for_the_train(self, commit=None):
        (self.report / 'gate.json').write_text(json.dumps({'ok': False, 'trainWaiting': True, 'commit': commit or self.head, 'steps': []}))

    def request(self):
        return self.ship('request-approval', '--report', str(self.report), '--summary', 'Adds b')

    def test_a_head_waiting_for_the_train_gets_its_page_and_the_page_says_it_waits(self):
        done = self.ship('gate', '--report', str(self.report), '--base', 'main')
        self.assertEqual(done.returncode, 0, done.stderr)
        gate = json.loads((self.report / 'gate.json').read_text())
        self.assertTrue(gate['trainWaiting'])
        self.assertFalse((self.repo / 'ran').exists())
        asked = self.request()
        self.assertEqual(asked.returncode, 0, asked.stderr)
        self.assertEqual(json.loads((self.report / 'request.json').read_text())['commit'], self.head)
        self.assertIn('waits for the train gate', (self.report / 'approval.md').read_text())

    def test_a_waiting_gate_of_another_commit_or_outside_train_mode_is_still_refused(self):
        self.wait_for_the_train('f' * 40)
        refused = self.request()
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('another commit', refused.stderr)
        self.wait_for_the_train()
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': 'tests', 'run': 'true'}]}))
        self.git('commit', '-qam', 'no train')
        self.head = self.git('rev-parse', 'HEAD')
        self.wait_for_the_train()
        refused = self.request()
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('gate has not passed', refused.stderr)
        self.assertFalse((self.report / 'request.json').exists())

    def test_a_train_pass_recorded_after_the_gate_replaces_the_wait(self):
        self.wait_for_the_train()
        train = {'commit': 'c' * 40, 'main': 'm' * 40, 'base': 'main', 'prs': [3, 4]}
        with mock.patch.dict(os.environ, self.env):
            local_ci().write_record('o/r', {'ok': True, 'commit': self.head, 'steps': [], 'train': train}, True)
        asked = self.request()
        self.assertEqual(asked.returncode, 0, asked.stderr)
        gate = json.loads((self.report / 'gate.json').read_text())
        self.assertEqual((gate['ok'], gate.get('trainWaiting'), gate['train']['commit']), (True, None, 'c' * 40))
        self.assertNotIn('waits for the train gate', (self.report / 'approval.md').read_text())

    def test_the_old_merge_path_refuses_a_head_still_waiting_for_the_train(self):
        self.wait_for_the_train()
        self.assertEqual(self.request().returncode, 0)
        self.assertEqual(self.ship('record', 'ship', '--report', str(self.report)).returncode, 0)
        refused = self.ship('merge', '--report', str(self.report), '--pr', '7')
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('waits for the train gate', refused.stderr)
        # A gate rerun with --now that failed, or a gate.json gone, merges nothing either: only a pass does.
        (self.report / 'gate.json').write_text(json.dumps({'ok': False, 'commit': self.head, 'steps': [{'step': 'tests', 'exitCode': 1}]}))
        self.assertIn('has no passed full gate', self.ship('merge', '--report', str(self.report), '--pr', '7').stderr)
        (self.report / 'gate.json').unlink()
        self.assertIn('has no passed full gate', self.ship('merge', '--report', str(self.report), '--pr', '7').stderr)


if __name__ == '__main__':
    unittest.main()
