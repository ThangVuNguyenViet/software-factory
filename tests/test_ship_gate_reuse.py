"""bin/ship gate does only the work a change needs: a step whose `paths` the change leaves alone is not run, a passed gate is reused
for the same files on the same base files from any worktree, ship.json gateEnv reaches the steps (sf#150), and libexec/ship-local runs a
failed gate again (sf#149)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / 'bin'
LIBEXEC = BIN.parent / 'libexec'
SHIP = BIN / 'ship'
sys.path.insert(0, str(LIBEXEC))


class GateReuse(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.root = root
        self.repo = root / 'repo'
        self.report = root / 'report'
        self.repo.mkdir()
        sysctl = root / 'sysctl'
        sysctl.write_text('#!/bin/sh\necho 1\n')
        sysctl.chmod(0o755)
        self.ran = root / 'ran'
        self.env = {
            **os.environ,
            'SHIP_SYSCTL': str(sysctl),
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'PANE_SESSION_ID': '',
            'SHIP_GATE_CACHE': str(root / 'cache'),
            'SHIP_MEMORY_POLL_SECONDS': '0.1',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.env.pop('AWS_PROFILE', None)
        self.git('init', '-q', '-b', 'main')
        (self.repo / 'web').mkdir()
        (self.repo / 'web' / 'app.ts').write_text('1\n')
        (self.repo / 'api').mkdir()
        (self.repo / 'api' / 'server.py').write_text('1\n')
        (self.repo / 'ship.json').write_text(
            json.dumps(
                {
                    'steps': [
                        {'name': 'web tests', 'run': f'echo web >> {self.ran}', 'paths': ['web/']},
                        {'name': 'api tests', 'run': f'echo api >> {self.ran}', 'paths': ['api/**/*.py', 'api/*.py']},
                        {'name': 'rules', 'run': f'echo rules >> {self.ran}', 'static': True},
                    ],
                    'gateEnv': {'AWS_PROFILE': 'kfc'},
                }
            )
        )
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('switch', '-qc', 'work')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd or self.repo, env=self.env, check=True, capture_output=True, text=True).stdout

    def change(self, path, text='2\n'):
        (self.repo / path).write_text(text)
        self.git('add', '.')
        self.git('commit', '-qm', f'change {path}')

    def gate(self, cwd=None, report=None):
        return subprocess.run(
            [str(SHIP), 'gate', '--report', str(report or self.report), '--base', 'main'],
            cwd=cwd or self.repo,
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )

    def runs(self):
        return self.ran.read_text().split() if self.ran.exists() else []

    def test_a_step_whose_paths_the_change_leaves_alone_is_not_run(self):
        self.change('web/app.ts')
        done = self.gate()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.runs(), ['rules', 'web'])
        result = json.loads((self.report / 'gate.json').read_text())
        self.assertTrue(result['ok'])
        api = next(step for step in result['steps'] if step['step'] == 'api tests')
        self.assertEqual(api, {'step': 'api tests', 'static': False, 'notAffected': True})

    def test_a_merge_time_gate_tells_the_steps_it_is_a_full_run(self):
        config = json.loads((self.repo / 'ship.json').read_text())
        config['steps'] = [{'name': 'env', 'run': f'echo "now=$SHIP_GATE_NOW" >> {self.ran}', 'static': True}]
        self.change('ship.json', json.dumps(config))
        self.env.pop('SHIP_GATE_NOW', None)
        self.assertEqual(self.gate_with(['--now']).returncode, 0)
        self.assertEqual(self.runs(), ['now=1'])

    def gate_with(self, flags):
        return subprocess.run(
            [str(SHIP), 'gate', '--report', str(self.report), '--base', 'main', *flags],
            cwd=self.repo,
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_a_glob_crosses_folders_and_a_changed_ship_json_runs_every_step(self):
        (self.repo / 'api' / 'v1').mkdir()
        self.change('api/v1/routes.py')
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(self.runs(), ['rules', 'api'])
        self.ran.unlink()
        config = json.loads((self.repo / 'ship.json').read_text())
        config['timeoutMinutes'] = 30
        self.change('ship.json', json.dumps(config))
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(self.runs(), ['rules', 'web', 'api'])

    def test_a_passed_gate_is_reused_for_the_same_files_from_another_worktree(self):
        self.change('web/app.ts')
        self.assertEqual(self.gate().returncode, 0)
        self.ran.unlink()
        other = self.root / 'other'
        self.git('worktree', 'add', '-q', '--detach', str(other), 'work')
        # A new commit with the same files: a reworded message.
        self.git('commit', '-q', '--amend', '-m', 'reworded', cwd=other)
        done = self.gate(cwd=other, report=self.root / 'other-report')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.runs(), [])
        result = json.loads((self.root / 'other-report' / 'gate.json').read_text())
        self.assertTrue(result['ok'])
        self.assertEqual(result['commit'], self.git('rev-parse', 'HEAD', cwd=other).strip())
        self.assertEqual(result['cachedFrom'], self.git('rev-parse', 'work').strip())

    def test_a_failed_gate_is_never_reused_and_other_files_run_again(self):
        config = json.loads((self.repo / 'ship.json').read_text())
        config['steps'][0]['run'] = f'echo web >> {self.ran}; test -f {self.root / "ok"}'
        self.change('ship.json', json.dumps(config))
        self.assertEqual(self.gate().returncode, 1)
        (self.root / 'ok').write_text('')
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(self.runs().count('web'), 2)
        self.change('web/app.ts', '3\n')
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(self.runs().count('web'), 3)

    def test_gate_env_reaches_the_steps_and_the_caller_wins(self):
        config = json.loads((self.repo / 'ship.json').read_text())
        config['steps'] = [{'name': 'env', 'run': f'echo $AWS_PROFILE $LANG >> {self.ran}'}]
        self.change('ship.json', json.dumps(config))
        self.env['SHIP_GATE_CACHE'] = 'off'
        self.env.pop('LANG', None)
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(self.runs(), ['kfc', 'en_US.UTF-8'])
        self.ran.unlink()
        (self.report / 'gate.json').unlink()
        self.env['AWS_PROFILE'] = 'mine'
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(self.runs()[0], 'mine')


class ShipLocalReruns(unittest.TestCase):
    def test_only_a_passed_gate_on_the_head_is_final(self):
        import importlib.machinery
        import importlib.util

        loader = importlib.machinery.SourceFileLoader('ship_local', str(LIBEXEC / 'ship-local'))
        spec = importlib.util.spec_from_loader('ship_local', loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            gate = Path(tmp) / 'gate.json'
            gate.write_text(json.dumps({'ok': False, 'commit': 'abc', 'steps': []}))
            self.assertIsNone(module.gate_from(tmp, 'abc'))
            gate.write_text(json.dumps({'ok': True, 'commit': 'abc', 'steps': []}))
            self.assertEqual(module.gate_from(tmp, 'abc')['state'], 'passed')


if __name__ == '__main__':
    unittest.main()
