"""One call gathers the red check, the static rules and the mutation facts; `dispatch test-evidence` records it, worker-done needs it."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from dispatcher import testevidence
from tests.test_dispatch_merge import block, issue, pr, worker
from tests.test_dispatch_tracer import REPO, Dispatch

ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t', 'PATH': '/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin'}
NO_ASSERT = 'import unittest\nclass T(unittest.TestCase):\n    def test_runs(self):\n        print(1)\n'


class Gather(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.git('init', '-q', '-b', 'main')
        self.base = self.commit({'README': 'x'})

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], capture_output=True, text=True, check=True, env=ENV).stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'c')
        return self.git('rev-parse', 'HEAD')

    def test_an_assertion_free_test_is_a_problem_even_when_the_body_declares_a_no_test_exception(self):
        head = self.commit({'tests/test_a.py': NO_ASSERT})
        got = testevidence.gather(str(self.root), 'No test: UI copy\n', self.base, head)
        self.assertTrue(any('assertion-free' in p for p in got['problems']))

    def test_flags_and_the_mutation_note_travel_to_the_critic_without_blocking(self):
        head = self.commit({'tests/test_a.py': 'import time, unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        time.sleep(1)\n        self.assertTrue(True)\n', 'src/a.py': 'x = 1\n'})
        got = testevidence.gather(str(self.root), 'No test: config values\n', self.base, head, run=lambda argv, cwd: (1, 'No module named mutmut'))
        self.assertEqual(got['problems'], [])
        self.assertIn('sleep', [f['rule'] for f in got['rules']['flags']])
        self.assertEqual(got['mutation']['status'], 'skipped')

    def test_write_puts_the_red_slices_where_the_review_page_reads_them(self):
        folder = Path(self._tmp.name) / 'page'
        testevidence.write(folder, {'red': [{'test': 'a::b', 'file': 'a', 'commit': 'c' * 40, 'red': 'AssertionError', 'green': 'passes at head'}], 'problems': []})
        self.assertEqual(json.loads((folder / 'red.json').read_text())['slices'][0]['test'], 'a::b')
        self.assertEqual(json.loads((folder / 'test-evidence.json').read_text())['problems'], [])


class WorkerDoneNeedsEvidence(Dispatch):
    def setUp(self):
        super().setUp()
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([worker('build', 'build')])]),
                  prs={'12': {**pr(), 'body': '## Summary\nx\n\nNo test: UI copy\n'}})
        self.critic_decided()
        self.repo = Path(tempfile.mkdtemp(dir=self.root))
        subprocess.run(['git', '-C', str(self.repo), 'init', '-q', '-b', 'main'], check=True, env=ENV)

    def test_worker_done_for_a_code_pr_is_refused_until_test_evidence_is_recorded(self):
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        self.assertEqual(done.returncode, 2)
        self.assertIn('test-evidence', done.stderr)

    def test_test_evidence_with_a_declared_exception_records_the_head_and_worker_done_passes(self):
        got = self.run_cli('test-evidence', f'{REPO}#7', '--pr', '12', '--repo-dir', str(self.repo), '--base', 'HEAD', '--out', str(self.root / 'out'))
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertTrue((self.root / 'out' / 'test-evidence.json').is_file())
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_body_that_declares_no_evidence_fails_test_evidence_with_the_reason(self):
        self.db_pr_body('## Summary\nnothing\n')
        got = self.run_cli('test-evidence', f'{REPO}#7', '--pr', '12', '--repo-dir', str(self.repo), '--base', 'HEAD', '--out', str(self.root / 'out'))
        self.assertEqual(got.returncode, 2)
        self.assertIn('declares no evidence', got.stderr)

    def db_pr_body(self, text):
        db = self.db()
        db['prs']['12']['body'] = text
        self.state_file.write_text(json.dumps(db))


if __name__ == '__main__':
    unittest.main()
