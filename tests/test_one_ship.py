"""Exactly one ship (owner, 2026-11-12): `bin/ship --pr N --page FILE` is the default path and runs libexec/ship-local's steps with the
same flags; the old GitHub steps still run but say what replaces them, and `libexec/ship-local` on its own says it is the old name."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIP = ROOT / 'bin' / 'ship'
SHIP_LOCAL = ROOT / 'bin' / 'ship-local'


class OneShip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo = root / 'repo'
        self.repo.mkdir()
        self.state = root / 'state'
        self.ao_log = root / 'runpane.log'
        ao = root / 'runpane'
        ao.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {self.ao_log}\n')
        ao.chmod(0o755)
        self.gh_log = root / 'gh.log'
        gh = root / 'bin' / 'gh'
        gh.parent.mkdir()
        gh.write_text(f'#!/bin/sh\necho "$*" >> {self.gh_log}\nexit 1\n')
        gh.chmod(0o755)
        self.env = {
            **os.environ,
            'PATH': f'{gh.parent}:{os.environ["PATH"]}',
            'LOCAL_CI_POST': '0',
            'SF_RUNPANE': str(ao),
            'PANE_RUNPANE_BIN': str(ao),
            'SHIP_GH': str(gh),
            'SHIP_PAGE_KEY': str(self.state / 'key'),
            'SHIP_LEDGER_DIR': str(self.state / 'ledger'),
            'SHIP_GATE_LOCK': str(self.state / 'gate.lock'),
            'PANE_SESSION_ID': 'pane-4',
            'SHIP_SYSCTL': 'true',
            'MERGE_BUTTON_PORT': '1',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.git('init', '-q', '-b', 'main')
        self.git('remote', 'add', 'origin', 'git@github.com:acme/widgets.git')
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': 'tests', 'run': 'true'}]}))
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('switch', '-qc', 'work')
        (self.repo / 'a.py').write_text('a = 1\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'change')
        self.head = self.git('rev-parse', 'HEAD')
        self.page = root / 'artifacts' / 'review.html'
        self.page.parent.mkdir()
        self.page.write_text('<html><head></head><body><h1>Adds a</h1></body></html>')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def ship(self, script, *args):
        return subprocess.run(
            [sys.executable, str(script), *args], cwd=self.repo, env=self.env, capture_output=True, text=True, check=False
        )

    def receipt(self):
        return json.loads((self.state / 'ledger' / 'receipts' / f'acme__widgets#7@{self.head}.json').read_text())

    def test_ship_with_pr_and_page_is_the_default_path(self):
        done = self.ship(SHIP, '--pr', '7', '--page', str(self.page), '--base', 'main')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.receipt()['gate']['state'], 'passed')
        self.assertFalse(self.gh_log.exists(), 'the default path called gh')
        self.assertNotIn('deprecated', done.stderr)
        reports = [line for line in self.ao_log.read_text().splitlines() if line.startswith('panels open')]
        self.assertEqual(len(reports), 2, reports)

    def test_ship_local_is_the_old_name_and_does_the_same(self):
        done = self.ship(SHIP_LOCAL, '--pr', '7', '--page', str(self.page), '--base', 'main')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('`bin/ship-local` is deprecated: run `bin/ship --pr N --page FILE`', done.stderr)
        self.assertEqual(self.receipt()['gate']['state'], 'passed')

    def test_the_default_path_takes_ship_locals_flags(self):
        done = self.ship(SHIP, '--pr', '7')
        self.assertEqual(done.returncode, 2)
        self.assertIn('--page', done.stderr)
        self.assertTrue(done.stderr.startswith('usage: ship '), done.stderr)

    def test_old_steps_print_a_deprecation_line_and_still_run(self):
        for step, words in (
            ('request-approval', 'bin/ship --pr N --page FILE'),
            ('record', 'Merge button'),
            ('merge', 'Merge button'),
        ):
            with self.subTest(step):
                args = {'request-approval': [step, '--report', 'r', '--summary', 's'], 'record': [step, 'ship', '--report', 'r']}
                done = self.ship(SHIP, *args.get(step, [step, '--report', 'r', '--pr', '7']))
                self.assertIn(f'ship: `ship {step}` is deprecated', done.stderr)
                self.assertIn(words, done.stderr)

    def test_the_kept_steps_print_no_deprecation(self):
        done = self.ship(SHIP, 'path')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, '')


if __name__ == '__main__':
    unittest.main()
