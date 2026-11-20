"""`ship preflight` and `ship handoff` (sf#254) in a real git repository: the builder's seconds-long check before handoff, and the one
call that hands a finished branch to the durable ticket run and returns. durable-run is replaced by SHIP_DURABLE_RUN."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SHIP = Path(__file__).resolve().parent.parent / 'bin' / 'ship'

FAKE_DURABLE = """\
#!{python}
import json, os, sys
with open(os.environ['FAKE_LOG'], 'a') as log:
    log.write(json.dumps({{'argv': sys.argv[1:], 'cwd': os.getcwd()}}) + '\\n')
print('0123456789abcdef01234567')
"""


class ShipHandoff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        self.main = root / 'project'
        self.work = root / 'project-ticket-7'
        self.log = root / 'durable.log'
        durable = root / 'durable-run'
        durable.write_text(FAKE_DURABLE.format(python=sys.executable))
        durable.chmod(0o755)
        self.env = {
            **os.environ,
            'SHIP_DURABLE_RUN': str(durable),
            'FAKE_LOG': str(self.log),
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'PANE_SESSION_ID': '',
            'SHIP_GATE_CACHE': 'off',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        origin = root / 'origin.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(origin)], check=True)
        self.main.mkdir()
        self.git(self.main, 'init', '-q', '-b', 'main')
        self.git(self.main, 'remote', 'add', 'origin', 'git@github.com:o/r.git')
        self.git(self.main, 'config', 'remote.origin.pushurl', str(origin))
        self.config({'steps': [{'name': 'lint', 'run': 'true', 'static': True}, {'name': 'tests', 'run': 'exit 9'}]})
        self.git(self.main, 'add', '.')
        self.git(self.main, 'commit', '-qm', 'base')
        self.git(self.main, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git(self.main, 'worktree', 'add', '-q', '-b', 'ticket-7', str(self.work))
        (self.work / 'widget.py').write_text('widget = 1\n')
        self.git(self.work, 'add', '.')
        self.git(self.work, 'commit', '-qm', 'feat: the widget\n\nCloses https://github.com/o/r/issues/7')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, folder, *args):
        subprocess.run(['git', *args], cwd=folder, env=getattr(self, 'env', None), check=True, capture_output=True)

    def config(self, value, folder=None):
        (folder or self.main / '').joinpath('ship.json').write_text(json.dumps(value))

    def ship(self, *args, cwd=None):
        return subprocess.run(
            [str(SHIP), *args], check=False, cwd=cwd or self.work, env=self.env, text=True, capture_output=True, timeout=120
        )

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_preflight_passes_a_clean_branch_whose_commit_names_the_ticket_and_runs_only_the_static_steps(self):
        done = self.ship('preflight', '--ticket', 'o/r#7')
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertIn('preflight passed', done.stdout)
        self.assertIn('lint', done.stdout)
        self.assertNotIn('tests', done.stdout)  # the full gate (exit 9) never ran

    def test_preflight_takes_the_ticket_from_a_trailer_or_a_number_with_the_origins_repository(self):
        self.git(self.work, 'commit', '-q', '--amend', '-m', 'feat: the widget\n\nTicket: 7')
        self.assertEqual(self.ship('preflight', '--ticket', '7').returncode, 0)
        self.assertNotEqual(self.ship('preflight', '--ticket', '70').returncode, 0)

    def test_preflight_says_so_when_the_project_marks_no_static_step(self):
        self.config({'gate': 'exit 9'}, folder=self.work)
        self.git(self.work, 'commit', '-qam', 'gate only\n\nCloses #7')
        done = self.ship('preflight', '--ticket', 'o/r#7')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('marks no step', done.stdout)

    def test_preflight_names_each_cheap_failure(self):
        cases = []
        (self.work / 'scratch.py').write_text('x\n')
        cases.append(('uncommitted', self.ship('preflight', '--ticket', 'o/r#7')))
        (self.work / 'scratch.py').unlink()
        cases.append(('names o/r#8', self.ship('preflight', '--ticket', 'o/r#8')))
        cases.append(('main', self.ship('preflight', '--ticket', 'o/r#7', cwd=self.main)))
        self.config({'steps': [{'name': 'lint', 'run': 'echo bad import; exit 1', 'static': True}]}, folder=self.work)
        self.git(self.work, 'commit', '-qam', 'config\n\nCloses #7')
        cases.append(('lint', self.ship('preflight', '--ticket', 'o/r#7')))
        for needle, done in cases:
            with self.subTest(needle):
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn(needle, done.stderr + done.stdout)

    def test_preflight_refuses_a_branch_with_no_commit_over_its_base(self):
        self.git(self.work, 'reset', '-q', '--hard', 'main')
        done = self.ship('preflight', '--ticket', 'o/r#7')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('no commit', done.stderr)

    def test_handoff_starts_the_ticket_run_and_returns_at_once(self):
        began = time.time()
        done = self.ship('handoff', '--ticket', 'o/r#7', '--summary', 'The widget, tested at its public seam.')
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertLess(time.time() - began, 30)
        [call] = self.calls()
        self.assertEqual(
            call['argv'],
            [
                'ticket', 'o/r#7', '--workdir', str(self.work), '--checkout', str(self.main),
                '--summary', 'The widget, tested at its public seam.', '--no-wait',
            ],
        )  # fmt: skip
        self.assertIn('0123456789abcdef01234567', done.stdout)
        self.assertIn('index.html', done.stdout)
        self.assertIn('ends here', done.stdout)

    def test_handoff_after_a_failed_preflight_starts_nothing(self):
        (self.work / 'scratch.py').write_text('x\n')
        done = self.ship('handoff', '--ticket', 'o/r#7', '--summary', 'x')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('uncommitted', done.stderr)
        self.assertEqual(self.calls(), [])


if __name__ == '__main__':
    unittest.main()
