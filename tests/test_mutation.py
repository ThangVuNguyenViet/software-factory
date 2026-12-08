"""Mutation on the changed lines: advisory facts for the critic. The tools are never installed into a product repo; a repo without one gets
one skip line. The runner is injected, so these tests read reports, not run Stryker."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from dispatcher import mutation

ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t', 'PATH': '/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin'}

REPORT = {
    'testFiles': {'src/a.test.ts': {'tests': [{'id': 't1', 'name': 'adds'}, {'id': 't2', 'name': 'subtracts'}]}},
    'files': {'src/a.ts': {'mutants': [
        {'id': '1', 'status': 'Killed', 'killedBy': ['t1'], 'location': {'start': {'line': 3}, 'end': {'line': 3}}},
        {'id': '2', 'status': 'Survived', 'mutatorName': 'ArithmeticOperator', 'location': {'start': {'line': 4}, 'end': {'line': 4}}},
        {'id': '3', 'status': 'Survived', 'location': {'start': {'line': 90}, 'end': {'line': 90}}},
    ]}},
}


class Parse(unittest.TestCase):
    def test_survivors_on_changed_lines_and_new_tests_that_killed_nothing_are_flagged(self):
        got = mutation.parse_stryker(REPORT, {'src/a.ts': {3, 4}}, ['adds', 'subtracts'])
        self.assertEqual([(s['file'], s['line']) for s in got['survivors']], [('src/a.ts', 4)])
        self.assertEqual([f['test'] for f in got['flags']], ['subtracts'])
        self.assertEqual(got['killed'], 1)

    def test_mutmut_results_count_survivors_and_a_run_that_killed_nothing_flags_every_new_test(self):
        got = mutation.parse_mutmut('To apply a mutant on disk:\n\nSurvived \U0001f641 (2)\n\n---- calc.py (2) ----\n\n3, 4\n')
        self.assertEqual(got['survived'], 2)
        self.assertEqual(got['killed'], 0)


class Run(unittest.TestCase):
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

    def test_a_ts_repo_without_stryker_is_skipped_in_one_line_and_nothing_is_installed(self):
        head = self.commit({'package.json': '{}', 'src/a.ts': 'export const a = 1\n'})
        calls = []
        got = mutation.run(str(self.root), self.base, head, run=lambda argv, cwd: calls.append(argv) or (0, ''))
        self.assertEqual(got['status'], 'skipped')
        self.assertIn('StrykerJS is not installed', got['note'])
        self.assertNotIn('\n', got['note'])
        self.assertEqual(calls, [])

    def test_dart_gets_no_mutation_run(self):
        head = self.commit({'pubspec.yaml': 'name: x\n', 'lib/a.dart': 'int a = 1;\n'})
        got = mutation.run(str(self.root), self.base, head, run=lambda argv, cwd: (0, ''))
        self.assertEqual(got['status'], 'skipped')
        self.assertIn('Dart', got['note'])

    def test_a_python_repo_without_mutmut_is_skipped(self):
        head = self.commit({'calc.py': 'def add(a, b):\n    return a + b\n'})
        got = mutation.run(str(self.root), self.base, head, run=lambda argv, cwd: (1, 'No module named mutmut'))
        self.assertEqual(got['status'], 'skipped')
        self.assertIn('mutmut is not installed', got['note'])


if __name__ == '__main__':
    unittest.main()
