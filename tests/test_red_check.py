"""Red evidence (owner, 6 Dec 2026): the dispatcher checks from git that each test the PR body names failed at the commit that added it,
for the behaviour and not for a missing import, and passes at the head. Real git repos, real unittest runs."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from dispatcher import redcheck

ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t', 'PATH': '/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin'}

TEST = '''import unittest
from calc import add


class AddTest(unittest.TestCase):
    def test_adds_two_numbers(self):
        self.assertEqual(add(2, 3), 5)
'''
WRONG = 'def add(a, b):\n    return 0\n'
RIGHT = 'def add(a, b):\n    return a + b\n'
ID = 'tests/test_calc.py::AddTest::test_adds_two_numbers'


def body(test=ID, output='AssertionError: 0 != 5'):
    return f'## Summary\nadds\n\n## Red\n- `{test}`: {output}\n\n## Review page\nx\n'


class Repo:
    def __init__(self, root: Path):
        self.root = root
        self.git('init', '-q', '-b', 'main')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], capture_output=True, text=True, check=True, env=ENV).stdout.strip()

    def commit(self, files: dict, message='c'):
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)
        return self.git('rev-parse', 'HEAD')


class RedCheck(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Repo(Path(self._tmp.name))
        self.base = self.repo.commit({'calc.py': WRONG, 'tests/__init__.py': ''}, 'base')

    def check(self, text, head=None):
        return redcheck.check(str(self.repo.root), text, self.base, head or self.repo.git('rev-parse', 'HEAD'))

    def test_a_test_that_failed_on_the_behaviour_at_its_own_commit_and_passes_at_head_is_accepted(self):
        red = self.repo.commit({'tests/test_calc.py': TEST}, 'test: add sums')
        self.repo.commit({'calc.py': RIGHT}, 'add sums')
        got = self.check(body())
        self.assertEqual(got.problems, [])
        self.assertEqual(got.slices[0]['commit'], red)
        self.assertIn('AssertionError', got.slices[0]['red'])
        self.assertEqual(got.slices[0]['green'], 'passes at head')

    def test_a_test_added_in_the_same_commit_as_the_code_never_failed(self):
        self.repo.commit({'tests/test_calc.py': TEST, 'calc.py': RIGHT}, 'both at once')
        got = self.check(body())
        self.assertEqual(len(got.problems), 1)
        self.assertIn('passes at the commit that added it', got.problems[0])

    def test_a_red_from_a_missing_import_does_not_count(self):
        self.repo.commit({'tests/test_calc.py': TEST.replace('from calc import add', 'from calc import add, missing')}, 'test')
        self.repo.commit({'calc.py': RIGHT + 'def missing():\n    pass\n'}, 'impl')
        got = self.check(body())
        self.assertEqual(len(got.problems), 1)
        self.assertIn('missing import or symbol', got.problems[0])

    def test_a_test_that_fails_at_the_head_is_refused(self):
        self.repo.commit({'tests/test_calc.py': TEST}, 'test')
        got = self.check(body())
        self.assertEqual(len(got.problems), 1)
        self.assertIn('fails at the head', got.problems[0])

    def test_a_test_the_pr_did_not_add_is_refused(self):
        self.repo.commit({'tests/test_calc.py': TEST}, 'test')
        got = self.check(body(test='tests/test_calc.py::AddTest::test_nothing_like_it'))
        self.assertIn('was not added by a commit of this PR', got.problems[0])

    def test_a_body_with_neither_red_nor_a_no_test_line_is_refused(self):
        self.repo.commit({'calc.py': RIGHT}, 'impl')
        got = self.check('## Summary\nnothing about tests\n')
        self.assertIn('Red section', got.problems[0])

    def test_a_no_test_declaration_for_a_tdd_exception_is_accepted(self):
        self.repo.commit({'calc.py': RIGHT}, 'impl')
        got = self.check('## Summary\nx\n\nNo test: UI copy\n')
        self.assertEqual(got.problems, [])
        self.assertEqual(got.no_test, ['UI copy'])

    def test_a_language_with_no_runner_is_noted_not_failed(self):
        self.repo.commit({'tests/calc_spec.rb': 'it "adds"\n'}, 'test')
        got = self.check(body(test='tests/calc_spec.rb::adds'))
        self.assertEqual(got.problems, [])
        self.assertTrue(any('no runner' in n for n in got.notes))


    def test_a_verification_run_or_a_formal_check_is_evidence_without_a_red_section(self):
        self.repo.commit({'calc.py': RIGHT}, 'impl')
        text = '## Summary\nx\n\nVerification run: drove the calculator flow with the repo verify skill, transcript on the review page\nFormal check: statechart of the retry flow, TLC checked 3 rules\n'
        got = self.check(text)
        self.assertEqual(got.problems, [])
        self.assertEqual([k for k, _ in got.evidence], ['verification', 'formal'])

    def test_an_empty_verification_declaration_is_refused(self):
        self.repo.commit({'calc.py': RIGHT}, 'impl')
        got = self.check('## Summary\nx\n\nVerification run:\n')
        self.assertIn('Red section', got.problems[0])


class ParseBody(unittest.TestCase):
    def test_slices_are_the_backticked_test_ids_of_the_red_section_with_their_output(self):
        text = '## Red\n- `a/test_x.py::T::test_one`: AssertionError: 1 != 2\n- `b.test.mjs::does it`\n  expected 1\n## Next\n- `c::ignored`\n'
        got = redcheck.parse_body(text)
        self.assertEqual([s['test'] for s in got.slices], ['a/test_x.py::T::test_one', 'b.test.mjs::does it'])
        self.assertIn('1 != 2', got.slices[0]['output'])
        self.assertIn('expected 1', got.slices[1]['output'])


if __name__ == '__main__':
    unittest.main()
