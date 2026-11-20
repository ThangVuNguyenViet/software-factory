"""Skip unchanged (sf#320): a main merge that leaves a PR's own diff alone reruns only the static steps and what main's move touches where
the change is; the captures and the UI review the reviewer shipped are carried to the new head. Against real temporary git repositories."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIP = ROOT / 'bin' / 'ship'
CAPTURE = ROOT / 'procedures' / 'ticket' / 'scripts' / 'capture.py'
UI_REVIEW = ROOT / 'review' / 'ui-review.mjs'
sys.path.insert(0, str(ROOT / 'libexec'))


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo, self.report, self.ran = self.root / 'repo', self.root / 'report', self.root / 'ran'
        self.ledger = self.root / 'causes.jsonl'
        self.repo.mkdir()
        sysctl = self.root / 'sysctl'
        sysctl.write_text('#!/bin/sh\necho 1\n')
        sysctl.chmod(0o755)
        self.env = {
            **os.environ,
            'SHIP_SYSCTL': str(sysctl),
            'SHIP_GATE_LOCK': str(self.root / 'gate.lock'),
            'SHIP_GATE_CACHE': str(self.root / 'cache'),
            'SHIP_GATE_CAUSES': str(self.ledger),
            'SHIP_MEMORY_POLL_SECONDS': '0.1',
            'SHIP_DETACH': '0',
            'SHIP_REPO': 'o/r',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        for name in ('SHIP_GATE_NOW', 'SHIP_PR'):
            self.env.pop(name, None)
        self.git('init', '-q', '-b', 'main')
        self.write_config({})
        (self.repo / 'web').mkdir()
        (self.repo / 'web' / 'app.ts').write_text('1\n')
        (self.repo / 'a.py').write_text(''.join(f'a{i} = {i}\n' for i in range(40)))
        (self.repo / 'b.py').write_text('b = 1\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('switch', '-qc', 'work')

    def write_config(self, extra):
        steps = [
            {'name': 'lint', 'run': f'echo lint >> {self.ran}', 'static': True},
            {'name': 'tests', 'run': f'echo tests >> {self.ran}'},
            {'name': 'web tests', 'run': f'echo web >> {self.ran}', 'paths': ['web/']},
        ]
        (self.repo / 'ship.json').write_text(json.dumps({'steps': steps, **extra}))

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, path, text):
        (self.repo / path).write_text(text)
        self.git('add', '.')
        self.git('commit', '-qm', f'change {path}')

    def edit_line(self, path, index, text):
        lines = (self.repo / path).read_text().splitlines(keepends=True)
        lines[index] = text
        self.commit(path, ''.join(lines))

    def main_moves(self, path, index=None, text='moved\n'):
        """main gets a commit, then it is merged into the PR's branch."""
        self.git('switch', '-q', 'main')
        if index is None:
            self.commit(path, text)
        else:
            self.edit_line(path, index, text)
        self.git('switch', '-q', 'work')
        self.git('merge', '-q', '--no-edit', 'main')

    def gate(self):
        done = subprocess.run(
            [str(SHIP), 'gate', '--report', str(self.report), '--base', 'main', '--pr', '7'],
            cwd=self.repo, env=self.env, text=True, capture_output=True, check=False,
        )  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads((self.report / 'gate.json').read_text())

    def runs(self):
        found = self.ran.read_text().split() if self.ran.exists() else []
        self.ran.unlink(missing_ok=True)
        return found

    def last(self):
        return json.loads(self.ledger.read_text().splitlines()[-1])


class GateCarry(Repo):
    def setUp(self):
        super().setUp()
        self.edit_line('a.py', 0, 'a0 = "pr"\n')
        (self.repo / 'web' / 'app.ts').write_text('pr\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'the PR touches web too')
        self.gate()
        self.first = self.git('rev-parse', 'HEAD')
        self.assertEqual(self.runs(), ['lint', 'tests', 'web'])

    def test_a_main_merge_away_from_the_change_runs_only_the_static_steps(self):
        self.main_moves('b.py')
        gate = self.gate()
        self.assertEqual(self.runs(), ['lint'])
        self.assertEqual(gate['carriedFrom'], self.first)
        self.assertEqual({s['step']: s.get('carried') for s in gate['steps']}, {'lint': None, 'tests': self.first, 'web tests': self.first})
        self.assertEqual((self.last()['cause'], self.last()['ran']), ('main-merge', 'carried'))
        # A second main merge carries again, from the head the first carry passed on.
        second = self.git('rev-parse', 'HEAD')
        self.main_moves('c.py', text='c = 1\n')
        self.assertEqual(self.gate()['carriedFrom'], second)
        self.assertEqual(self.runs(), ['lint'])

    def test_a_main_merge_into_a_file_the_change_touches_runs_that_suite(self):
        self.main_moves('a.py', 30, 'a30 = "main"\n')  # far from the PR's hunk, so the PR's diff is unchanged
        self.assertEqual(self.last()['changeId'], json.loads(self.ledger.read_text().splitlines()[0])['changeId'])
        gate = self.gate()
        self.assertEqual(self.runs(), ['lint', 'tests'])
        self.assertEqual(gate['carriedFrom'], self.first)  # web tests: main did not touch web/
        self.assertEqual((self.last()['ran'], self.last()['mainTouchedChange']), ('full', True))
        report = subprocess.run(
            [sys.executable, str(ROOT / 'libexec' / 'gate-report'), '--check'], env=self.env, capture_output=True, check=False
        )
        self.assertEqual(report.returncode, 0, report.stderr)

    def test_a_main_merge_under_a_steps_paths_runs_that_step(self):
        self.main_moves('web/other.ts', text='main\n')
        self.gate()
        self.assertEqual(self.runs(), ['lint', 'web'])

    def test_a_fix_or_a_main_change_to_ship_json_runs_everything(self):
        self.edit_line('a.py', 1, 'a1 = "fix"\n')
        self.gate()
        self.assertEqual(self.runs(), ['lint', 'tests', 'web'])
        self.assertEqual(self.last()['cause'], 'fix')
        self.git('switch', '-q', 'main')
        self.write_config({'timeoutMinutes': 30})
        self.git('commit', '-qam', 'config')
        self.git('switch', '-q', 'work')
        self.git('merge', '-q', '--no-edit', 'main')
        self.assertNotIn('carriedFrom', self.gate())
        self.assertEqual(self.runs(), ['lint', 'tests', 'web'])

    def test_a_carry_never_stands_in_for_the_train(self):
        self.git('switch', '-q', 'main')
        self.write_config({'gateMode': 'train'})
        self.git('commit', '-qam', 'train mode')
        self.git('switch', '-q', 'work')
        self.git('merge', '-q', '--no-edit', 'main')
        gate = self.gate()
        self.assertEqual((gate['ok'], gate.get('trainWaiting'), gate.get('carriedFrom')), (False, True, None))

    def test_the_cache_off_carries_nothing(self):
        self.env['SHIP_GATE_CACHE'] = 'off'
        self.main_moves('b.py')
        self.assertNotIn('carriedFrom', self.gate())
        self.assertEqual(self.runs(), ['lint', 'tests', 'web'])


class UiCarry(Repo):
    """The ticket run's capture step carries the pairs and the shipped UI review when the change and its screens are unchanged."""

    REVIEW = 'commit: {commit}\nreviewer: independent\ndisposition: ship\n\n**Blocking**\n\n- None.\n\n**Notes**\n\n- None.\n\n**Pairs**\n\n- home: ship\n'

    def setUp(self):
        super().setUp()
        # ship.json's ui block lands on main first, so a later main change to ship.json merges cleanly.
        self.git('switch', '-q', 'main')
        self.capture_log = self.root / 'captured'
        self.write_config(
            {
                'ui': {
                    'globs': ['web/**', 'web/*'],
                    'capture': f'echo cap >> {self.capture_log} && mkdir -p "$SHIP_REPORT/pairs" && printf x > "$SHIP_REPORT/pairs/home-before.png" && printf y > "$SHIP_REPORT/pairs/home-after.png"',
                }
            }
        )
        self.git('commit', '-qam', 'ui config')
        self.git('switch', '-q', 'work')
        self.git('merge', '-q', '--ff-only', 'main')
        (self.repo / 'web' / 'app.ts').write_text('pr\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'the PR changes a screen')

    def capture(self, report):
        report.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(
            [sys.executable, str(CAPTURE)], input=json.dumps({'state': {'report': str(report)}}), cwd=CAPTURE.parent,
            env={**self.env, 'AIP_WORKDIR': str(self.repo)}, text=True, capture_output=True, check=False,
        )  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def ship_review(self, report):
        """What ui_check.py does on a shipped review: keep the pairs and the review under the change id."""
        import carry
        import gate_ledger

        head = self.git('rev-parse', 'HEAD')
        (report / 'ui-review.md').write_text(self.REVIEW.format(commit=head))
        cwd = os.getcwd()
        os.chdir(self.repo)
        try:
            os.environ['SHIP_GATE_CACHE'] = self.env['SHIP_GATE_CACHE']
            carry.keep_ui(gate_ledger.change_of('main'), report, head)
        finally:
            os.chdir(cwd)
            os.environ.pop('SHIP_GATE_CACHE', None)

    def check(self, report, change=None):
        args = ['node', str(UI_REVIEW), '--report', str(report), '--commit', self.git('rev-parse', 'HEAD'), '--json']
        return subprocess.run(args + (['--change', change] if change else []), capture_output=True, text=True, check=False)

    def captures(self):
        return len(self.capture_log.read_text().split()) if self.capture_log.exists() else 0

    def test_a_main_merge_away_from_the_screens_carries_the_pairs_and_the_review(self):
        first = self.root / 'r1'
        self.assertEqual(self.capture(first)['screens'], 'captured')
        self.ship_review(first)
        before = self.git('rev-parse', 'HEAD')
        self.main_moves('b.py')
        second = self.root / 'r2'
        got = self.capture(second)
        self.assertEqual((got['screens'], got['pairs'], self.captures()), ('carried', ['home'], 1))
        review = (second / 'ui-review.md').read_text()
        self.assertIn(f'carried-from: {before}', review)
        change = review.split('change: ')[1].split()[0]
        self.assertEqual(self.check(second, change).returncode, 0, self.check(second, change).stderr)
        self.assertNotEqual(self.check(second, 'another').returncode, 0)

    def test_a_main_merge_into_the_ui_globs_captures_again(self):
        first = self.root / 'r1'
        self.capture(first)
        self.ship_review(first)
        self.main_moves('web/theme.ts', text='dark\n')
        self.assertEqual(self.capture(self.root / 'r2')['screens'], 'captured')
        self.assertEqual(self.captures(), 2)

    def test_an_unshipped_review_is_never_carried(self):
        self.capture(self.root / 'r1')
        self.main_moves('b.py')
        self.assertEqual(self.capture(self.root / 'r2')['screens'], 'captured')

    def test_a_main_merge_into_ship_json_captures_again(self):
        first = self.root / 'r1'
        self.capture(first)
        self.ship_review(first)
        config = json.loads((self.repo / 'ship.json').read_text())
        self.git('switch', '-q', 'main')
        self.commit('ship.json', json.dumps({**config, 'timeoutMinutes': 30}))
        self.git('switch', '-q', 'work')
        self.git('merge', '-q', '--no-edit', 'main')
        self.assertEqual(self.capture(self.root / 'r2')['screens'], 'captured')

    def test_a_brace_glob_or_a_non_ascii_path_on_main_is_a_ui_file(self):
        config = json.loads((self.repo / 'ship.json').read_text())
        config['ui']['globs'] = ['web/**/*.{ts,css}', 'web/*.{ts,css}']
        self.commit('ship.json', json.dumps(config))  # on the PR: a new change id, captured fresh
        first = self.root / 'r1'
        self.assertEqual(self.capture(first)['screens'], 'captured')
        self.ship_review(first)
        self.main_moves('web/thème.css', text='dark\n')
        self.assertEqual(self.capture(self.root / 'r2')['screens'], 'captured')


class UiPath(unittest.TestCase):
    def test_braces_double_stars_and_unparsable_globs(self):
        import carry

        self.assertTrue(carry.ui_path('web/a/b.css', ['web/**/*.{ts,css}']))
        self.assertTrue(carry.ui_path('web/b.ts', ['web/**/*.{ts,css}']))
        self.assertFalse(carry.ui_path('api/b.ts', ['web/**/*.{ts,css}']))
        self.assertTrue(carry.ui_path('anything.py', ['web/{a,b']))
        self.assertFalse(carry.ui_path('web/b.ts', []))


if __name__ == '__main__':
    unittest.main()
