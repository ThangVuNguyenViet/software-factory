"""bin/ship review: the AI review converges in at most three rounds, reads only the new diff, and never posts a finding twice."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SHIP = Path(__file__).resolve().parent.parent / 'bin' / 'ship'


class ShipReviewRounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = root / 'repo'
        self.report = root / 'report'
        self.log = root / 'review-rounds.jsonl'
        self.repo.mkdir()
        self.env = {
            **os.environ,
            'SHIP_REVIEW_LOG': str(self.log),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.git('init', '-q', '-b', 'main')
        self.commit('a.py', 'a = 1\n', 'base')
        self.git('switch', '-qc', 'work')
        self.commit('b.py', 'b = 2\n', 'first change')
        self.ship('diff', '--report', str(self.report), '--base', 'main')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout

    def commit(self, name, text, message):
        (self.repo / name).write_text(text)
        self.git('add', '.')
        self.git('commit', '-qm', message)

    def ship(self, *args):
        return subprocess.run([str(SHIP), *args], cwd=self.repo, env=self.env, check=False, text=True, capture_output=True)

    def start(self):
        return self.ship('review', 'start', '--report', str(self.report))

    def record(self, findings):
        path = Path(self.tmp.name) / 'findings.json'
        path.write_text(json.dumps(findings))
        return self.ship('review', 'record', '--report', str(self.report), '--findings', str(path))

    def kept(self):
        return json.loads((self.report / 'review-findings.json').read_text())

    def bug(self, name):
        return {'class': name, 'kind': 'bug', 'summary': name, 'where': ['b.py:1']}

    def test_a_fourth_round_is_refused_and_asks_to_rethink_the_approach(self):
        for round_number in (1, 2, 3):
            started = self.start()
            self.assertEqual(started.returncode, 0, started.stderr)
            self.assertIn(f'round {round_number} of 3', started.stdout)
            self.record([self.bug(f'class {round_number}')])
            self.commit('b.py', f'b = {round_number + 10}\n', f'fix round {round_number}')
        refused = self.start()
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('rethink the approach', refused.stderr)
        logged = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(logged[-1]['rounds'], 3)
        self.assertFalse(logged[-1]['passed'])

    def test_a_finding_of_a_class_already_posted_is_filtered(self):
        self.start()
        first = self.record([self.bug('Unchecked return of subprocess.run')])
        self.assertEqual(first.returncode, 1, first.stdout)
        self.commit('b.py', 'b = 3\n', 'fix')
        self.start()
        again = self.record([{**self.bug('unchecked  return of SUBPROCESS.run'), 'where': ['c.py:9']}])
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn('1 already posted', again.stdout)
        self.assertEqual(self.kept()['blocking'], [])

    def test_only_bugs_and_security_block_and_style_is_dropped(self):
        self.start()
        done = self.record(
            [
                self.bug('Off-by-one in the page count'),
                {'class': 'Token written to the log', 'kind': 'security', 'summary': 's', 'where': []},
                {'class': 'Long line', 'kind': 'style', 'summary': 's', 'where': []},
                {'class': 'Which base branch', 'kind': 'decision', 'summary': 's', 'where': []},
            ]
        )
        self.assertEqual(done.returncode, 1)
        kept = self.kept()
        self.assertEqual([f['class'] for f in kept['blocking']], ['Off-by-one in the page count', 'Token written to the log'])
        self.assertEqual([f['class'] for f in kept['decisions']], ['Which base branch'])
        self.assertIn('1 style dropped', done.stdout)

    def test_a_finding_without_a_known_kind_is_refused(self):
        self.start()
        done = self.record([{'class': 'Something', 'kind': 'nit', 'summary': 's', 'where': []}])
        self.assertEqual(done.returncode, 2)
        self.assertIn('kind', done.stderr)

    def test_later_rounds_review_only_the_diff_since_the_last_round(self):
        self.start()
        self.assertIn('b.py', (self.report / 'review-diff.patch').read_text())
        self.record([self.bug('Wrong constant')])
        self.commit('c.py', 'c = 4\n', 'fix')
        self.start()
        diff = (self.report / 'review-diff.patch').read_text()
        self.assertIn('c.py', diff)
        self.assertNotIn('b.py', diff)

    def test_a_round_with_no_blocking_finding_passes_and_logs_rounds_to_pass(self):
        self.start()
        self.record([self.bug('Wrong constant')])
        self.commit('b.py', 'b = 5\n', 'fix')
        self.start()
        done = self.record([])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('passed in round 2', done.stdout)
        logged = json.loads(self.log.read_text().splitlines()[-1])
        self.assertEqual((logged['rounds'], logged['passed']), (2, True))

    def test_record_needs_a_started_round(self):
        done = self.record([])
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('ship review start', done.stderr)


if __name__ == '__main__':
    unittest.main()
