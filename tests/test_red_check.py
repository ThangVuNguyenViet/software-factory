"""Red evidence (owner, 6 Dec 2026): the dispatcher checks from git that each test the PR body names failed at the commit that added it,
for the behaviour and not for a missing import, and passes at the head. Real git repos, real unittest runs."""
import os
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


class Runs(list):
    """A runner that records (argv, cwd, node_modules there?) and answers with a red at the adding commit's copy and a green at the head's."""
    def __init__(self, red='AssertionError: expected 1 to be 2'):
        super().__init__()
        self.red = red

    def __call__(self, argv, cwd):
        self.append((argv, cwd, (Path(cwd) / 'node_modules').exists()))
        return (0, 'ok') if '/head' in cwd else (1, self.red)


class NestedPackages(unittest.TestCase):
    """sf#657: a test runs from its package folder (nearest manifest), its name is found in its source-escaped form, and a missing runner
    is 'not checked', not a problem."""
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Repo(Path(self._tmp.name))
        self.base = self.repo.commit({'README.md': 'x\n'}, 'base')

    def check(self, text, run):
        return redcheck.check(str(self.repo.root), text, self.base, self.repo.git('rev-parse', 'HEAD'), run=run)

    def add_vitest_package(self):
        self.repo.commit({'pkg/a/package.json': '{"devDependencies": {"vitest": "3.2.4"}}\n',
                          'pkg/a/test/x.test.ts': "it('reads x', () => expect(1).toBe(2))\n"}, 'test')
        self.repo.commit({'pkg/a/src/x.ts': 'export const x = 1\n'}, 'impl')

    def test_a_js_test_in_a_nested_package_runs_vitest_from_that_package(self):
        self.add_vitest_package()
        runs = Runs()
        got = self.check(body(test='pkg/a/test/x.test.ts::reads x', output='expected 1 to be 2'), runs)
        self.assertEqual(got.problems, [])
        argv, cwd, _ = runs[0]
        self.assertEqual(argv, ['npx', 'vitest', 'run', 'test/x.test.ts', '-t', 'reads x'])
        self.assertTrue(cwd.endswith('/at/pkg/a'), cwd)
        self.assertEqual(got.slices[0]['green'], 'passes at head')

    def test_a_vitest_name_with_regex_characters_is_matched_as_written(self):
        # vitest reads -t as a pattern: "(ticket 2)" unescaped matches no test, every test is skipped and the red check read it as a pass
        # (carehub PR #1421).
        self.repo.commit({'pkg/a/package.json': '{"devDependencies": {"vitest": "3.2.4"}}\n',
                          'pkg/a/test/x.test.ts': "it('stays empty (ticket 2)', () => expect(1).toBe(2))\n"}, 'test')
        self.repo.commit({'pkg/a/src/x.ts': 'export const x = 1\n'}, 'impl')
        runs = Runs()
        self.check(body(test='pkg/a/test/x.test.ts::stays empty (ticket 2)', output='expected 1 to be 2'), runs)
        self.assertEqual(runs[0][0][-2:], ['-t', r'stays empty \(ticket 2\)'])

    def test_the_copy_links_the_package_folders_node_modules_from_the_live_checkout(self):
        self.add_vitest_package()
        (self.repo.root / 'pkg/a/node_modules/vitest').mkdir(parents=True)
        runs = Runs()
        self.check(body(test='pkg/a/test/x.test.ts::reads x'), runs)
        self.assertEqual([seen for _, _, seen in runs], [True, True])

    def test_a_python_test_under_its_own_pyproject_runs_from_that_folder(self):
        self.repo.commit({'svc/pyproject.toml': '[project]\nname = "svc"\n', 'svc/calc.py': WRONG, 'svc/tests/__init__.py': '',
                          'svc/tests/test_calc.py': TEST}, 'test')
        self.repo.commit({'svc/calc.py': RIGHT}, 'impl')
        got = redcheck.check(str(self.repo.root), body(test='svc/' + ID), self.base, self.repo.git('rev-parse', 'HEAD'))
        self.assertEqual(got.problems, [])
        self.assertIn('AssertionError', got.slices[0]['red'])
        self.assertEqual(got.slices[0]['green'], 'passes at head')

    def test_a_name_written_with_an_escaped_quote_in_the_source_is_found(self):
        red = self.repo.commit({'x.test.mjs': "it('reads a connector\\'s data', () => {})\n"}, 'test')
        self.repo.commit({'x.mjs': 'export {}\n'}, 'impl')
        got = self.check(body(test="x.test.mjs::reads a connector's data"), Runs())
        self.assertEqual(got.problems, [])
        self.assertEqual(got.slices[0]['commit'], red)

    def test_a_name_split_over_adjacent_string_literals_is_found(self):
        # Dart's formatter splits a long test name into adjacent literals, so the whole name never stands on one line (paino PR #222).
        red = self.repo.commit({'x.test.mjs': "it('an oom-pah left hand, bass then the chord an octave up, '\n"
                                              "    'every eighth at 120 bpm', () => {})\n"}, 'test')
        self.repo.commit({'x.mjs': 'export {}\n'}, 'impl')
        got = self.check(body(test='x.test.mjs::an oom-pah left hand, bass then the chord an octave up, every eighth at 120 bpm'), Runs())
        self.assertEqual(got.problems, [])
        self.assertEqual(got.slices[0]['commit'], red)

    def test_a_missing_test_runner_is_not_checked_and_no_problem(self):
        self.add_vitest_package()
        runs = Runs(red="Error: Cannot find package 'vitest' imported from /tmp/at/pkg/a/test/x.test.ts\ncode: 'ERR_MODULE_NOT_FOUND'")
        got = self.check(body(test='pkg/a/test/x.test.ts::reads x'), runs)
        self.assertEqual(got.problems, [])
        self.assertTrue(got.slices[0]['red'].startswith('not checked'), got.slices[0]['red'])
        self.assertTrue(any('vitest is not installed in pkg/a' in n for n in got.notes), got.notes)

    def test_an_assertion_that_quotes_a_missing_runner_message_is_still_a_red(self):
        self.add_vitest_package()
        runs = Runs(red="AssertionError: Lists differ: [\"fails for Cannot find package 'vitest'\"] != []")
        got = self.check(body(test='pkg/a/test/x.test.ts::reads x'), runs)
        self.assertEqual(got.problems, [])
        self.assertIn('AssertionError', got.slices[0]['red'])
        self.assertEqual(got.slices[0]['green'], 'passes at head')

    def test_an_assertion_whose_values_quote_a_missing_module_message_is_still_a_red(self):
        self.add_vitest_package()
        runs = Runs(red='AssertionError: Lists differ: ["fails for a missing import (Error [ERR_MODULE_NOT_FOUND]: Cannot find package \'orca\')"] != []')
        got = self.check(body(test='pkg/a/test/x.test.ts::reads x'), runs)
        self.assertEqual(got.problems, [])
        self.assertEqual(got.slices[0]['green'], 'passes at head')

    def test_a_missing_module_of_the_code_under_test_is_still_a_problem(self):
        self.add_vitest_package()
        runs = Runs(red="Error: Cannot find module '../src/x.js' imported from test/x.test.ts")
        got = self.check(body(test='pkg/a/test/x.test.ts::reads x'), runs)
        self.assertEqual(len(got.problems), 1)
        self.assertIn('missing import or symbol', got.problems[0])


FAKE_ORCA = """#!/bin/sh
# Prints what `orca plugin test .` prints: one line per test, then the failures. The code at the head fixes 'reads x'.
[ "$1 $2 $3" = "plugin test ." ] || { echo "unexpected: $*"; exit 9; }
if grep -q fixed src/x.ts; then
  echo "\u2714 keeps y (1.2ms)"; echo "\u2714 reads x's data (3.4ms)"; echo "\u2139 fail 0"; exit 0
fi
echo "\u2714 keeps y (1.2ms)"
echo "\u2716 reads x's data (3.4ms)"
echo "\u2716 other test that also fails (1ms)"
echo "\u2139 fail 2"
echo "\u2716 failing tests:"
echo "\u2716 reads x's data (3.4ms)"
echo "  AssertionError [ERR_ASSERTION]: Expected values to be strictly deep-equal:"
echo "    actual: [], expected: [ 'x' ]"
echo "\u2716 other test that also fails (1ms)"
echo "  Error: boom"
exit 1
"""


class OrcaPlugins(unittest.TestCase):
    """An Orca plugin's tests import `orca/testing`, which only `orca plugin test` resolves; the check runs that and reads the named test's
    own line, so another failing test of the plugin neither reds nor greens it (sf#797)."""
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        (root / 'repo').mkdir()
        self.repo = Repo(root / 'repo')
        self.base = self.repo.commit({'README.md': 'x\n'}, 'base')
        bin_dir = root / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'orca').write_text(FAKE_ORCA)
        (bin_dir / 'orca').chmod(0o755)
        path = os.environ.get('PATH', '')
        os.environ['PATH'] = f'{bin_dir}:{path}'
        self.addCleanup(os.environ.__setitem__, 'PATH', path)

    def commit_plugin(self):
        self.repo.commit({'plugins/p/orca-plugin.json': '{"id": "p"}\n', 'plugins/p/src/x.ts': 'export const x = 0\n',
                          'plugins/p/src/x.test.ts': "import { test } from 'orca/testing'\ntest('reads x\\'s data', () => {})\n"}, 'test')

    def test_a_plugin_test_is_red_on_its_own_assertion_and_green_at_the_head(self):
        self.commit_plugin()
        self.repo.commit({'plugins/p/src/x.ts': 'export const x = 1 // fixed\n'}, 'impl')
        got = redcheck.check(str(self.repo.root), body(test="plugins/p/src/x.test.ts::reads x's data", output='AssertionError'), self.base,
                             self.repo.git('rev-parse', 'HEAD'))
        self.assertEqual(got.problems, [])
        self.assertIn('AssertionError', got.slices[0]['red'])
        self.assertEqual(got.slices[0]['green'], 'passes at head')

    def test_a_plugin_test_the_run_never_reports_is_a_problem(self):
        self.commit_plugin()
        self.repo.commit({'plugins/p/src/x.ts': 'export const x = 1 // fixed\n'}, 'impl')
        self.repo.commit({'plugins/p/src/y.test.ts': "import { test } from 'orca/testing'\\ntest('a test the run never reports', () => {})\\n"}, 'test y')
        got = redcheck.check(str(self.repo.root), body(test='plugins/p/src/y.test.ts::a test the run never reports'), self.base,
                             self.repo.git('rev-parse', 'HEAD'))
        self.assertEqual(len(got.problems), 1, got.problems)
        self.assertIn('missing import or symbol', got.problems[0])           # a test the run never reports is a wrong-reason red, not a pass
        self.assertNotIn("Cannot find package 'orca'", got.problems[0])      # judged from orca plugin test's lines, not node's own import failure


class ParseBody(unittest.TestCase):
    def test_slices_are_the_backticked_test_ids_of_the_red_section_with_their_output(self):
        text = '## Red\n- `a/test_x.py::T::test_one`: AssertionError: 1 != 2\n- `b.test.mjs::does it`\n  expected 1\n## Next\n- `c::ignored`\n'
        got = redcheck.parse_body(text)
        self.assertEqual([s['test'] for s in got.slices], ['a/test_x.py::T::test_one', 'b.test.mjs::does it'])
        self.assertIn('1 != 2', got.slices[0]['output'])
        self.assertIn('expected 1', got.slices[1]['output'])


if __name__ == '__main__':
    unittest.main()
