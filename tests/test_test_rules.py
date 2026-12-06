"""Static rules on a PR's new or changed tests: flags for the critic, assertion-free tests a hard fail. Real git repos."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from dispatcher import testrules

ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t', 'PATH': '/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin'}


class Rules(unittest.TestCase):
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

    def scan(self, files):
        head = self.commit(files)
        return testrules.scan(str(self.root), self.base, head)

    def rules(self, found, kind='flags'):
        return sorted({f['rule'] for f in getattr(found, kind)})

    def test_a_python_test_with_no_assertion_is_a_hard_fail(self):
        found = self.scan({'tests/test_a.py': 'import unittest\nclass T(unittest.TestCase):\n    def test_runs(self):\n        print(1 + 1)\n'})
        self.assertEqual(self.rules(found, 'hard'), ['assertion-free'])
        self.assertEqual(found.hard[0]['file'], 'tests/test_a.py')

    def test_a_python_test_that_asserts_or_expects_an_exception_is_not_assertion_free(self):
        found = self.scan({'tests/test_a.py': 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(1, 1)\n    def test_b(self):\n        with self.assertRaises(ValueError):\n            int("x")\n    def test_c(self):\n        assert 1 == 1\n'})
        self.assertEqual(found.hard, [])

    def test_a_js_test_with_no_expect_is_a_hard_fail_and_one_with_expect_is_not(self):
        found = self.scan({'web/a.test.mjs': "import { test } from 'node:test'\ntest('renders', () => {\n  render()\n})\ntest('adds', () => {\n  expect(1 + 1).toBe(2)\n})\n"})
        self.assertEqual([f['rule'] for f in found.hard], ['assertion-free'])
        self.assertIn('renders', found.hard[0]['text'])

    def test_a_js_test_with_an_options_object_and_braces_in_a_template_still_finds_its_assertion(self):
        found = self.scan({'web/b.test.mjs': "import assert from 'node:assert/strict'\ntest('holds', { skip }, () => {\n  const page = `<div style=\"a:b\">${x}</div>`\n  assert.equal(run(page).status, 0)\n})\n"})
        self.assertEqual(found.hard, [])

    def test_a_python_test_that_asserts_through_a_helper_of_its_class_is_not_assertion_free(self):
        found = self.scan({'tests/test_a.py': 'import unittest\nclass T(unittest.TestCase):\n    def check_total(self, n):\n        self.assertEqual(n, 3)\n    def test_a(self):\n        self.check_total(3)\n'})
        self.assertEqual(found.hard, [])

    def test_a_sleep_in_a_test_is_flagged(self):
        found = self.scan({'tests/test_a.py': 'import time, unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        time.sleep(2)\n        self.assertTrue(True)\n'})
        self.assertIn('sleep', self.rules(found))

    def test_a_test_that_reads_a_source_file_and_asserts_words_in_it_is_a_text_match_flag(self):
        found = self.scan({'tests/test_a.py': 'import unittest\nfrom pathlib import Path\nROOT = Path(__file__).parent.parent\nclass T(unittest.TestCase):\n    def test_brief(self):\n        text = (ROOT / "dispatcher" / "workers.py").read_text()\n        self.assertIn("never", text)\n'})
        self.assertIn('text-match', self.rules(found))

    def test_a_test_that_patches_the_module_it_tests_is_flagged(self):
        found = self.scan({'tests/test_checkout.py': 'import unittest\nfrom unittest import mock\nclass T(unittest.TestCase):\n    def test_a(self):\n        with mock.patch("app.checkout.total", return_value=3) as m:\n            self.assertEqual(m(), 3)\n'})
        self.assertIn('mocks-sut', self.rules(found))

    def test_a_test_only_branch_in_production_code_is_flagged(self):
        found = self.scan({'src/app.mjs': "export function run() {\n  if (process.env.NODE_ENV === 'test') return 1\n  return 2\n}\n"})
        self.assertIn('test-only-seam', self.rules(found))

    def test_a_clean_test_has_no_findings(self):
        found = self.scan({'tests/test_a.py': 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(sum([1, 2]), 3)\n'})
        self.assertEqual((found.hard, found.flags), ([], []))

    def test_only_tests_the_pr_changed_are_scanned(self):
        self.base = self.commit({'tests/test_old.py': 'def test_old():\n    pass\n'})
        found = self.scan({'tests/test_new.py': 'def test_new():\n    assert True\n'})
        self.assertEqual(found.hard, [])


if __name__ == '__main__':
    unittest.main()
