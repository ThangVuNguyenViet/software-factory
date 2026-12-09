"""sf#874 (ADR 0045): the joins of a conflict fix, read from a git fixture that replays 31083a9a's shape: main took #702's `held` field
(merged as "Merge pull request #719"), the branch adds #652's `spend_usd` beside it, so the two meet in a conflict in class Task."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import joins  # noqa: E402

BASE = '''from dataclasses import dataclass


@dataclass
class Task:
    id: str
    head: str = ''

    def brief(self):
        return self.id
'''
MAIN = BASE.replace("    head: str = ''\n", "    head: str = ''\n    held: bool = False\n")
BRANCH = BASE.replace("    head: str = ''\n", "    head: str = ''\n    spend_usd: float = 0.0\n")
RESOLVED = BASE.replace("    head: str = ''\n", "    head: str = ''\n    held: bool = False\n    spend_usd: float = 0.0\n")


class Repo:
    """A git repo with main and a PR branch that conflict on one file (`path`), main's side merged from a PR."""

    def __init__(self, root: Path, path='dispatcher/ledger.py', base=BASE, main=MAIN, branch=BRANCH):
        self.dir, self.path = root, path
        root.mkdir(parents=True, exist_ok=True)
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.email', 't@t')
        self.git('config', 'user.name', 't')
        self.write(path, base)
        self.write('tests/test_ledger.py', 'def test_task():\n    pass\n')
        self.commit('base')
        self.git('checkout', '-q', '-b', 'ThangVuNguyenViet/software-factory-702-build')
        self.write(path, main)
        self.write('tests/test_held.py', 'def test_held():\n    pass\n')     # main's own test: never the fix's
        self.commit('ledger: held')
        self.git('checkout', '-q', 'main')
        self.git('merge', '-q', '--no-ff', '-m', 'Merge pull request #719 from ThangVuNguyenViet/ThangVuNguyenViet/software-factory-702-build\n\nheld',
                 'ThangVuNguyenViet/software-factory-702-build')
        self.git('checkout', '-q', '-b', 'pr', 'HEAD~1')
        self.write(path, branch)
        self.commit('ledger: spend_usd')
        self.head = self.git('rev-parse', 'HEAD')

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        return subprocess.run(['git', '-C', str(self.dir), *args], capture_output=True, text=True, check=True, env=env).stdout.strip()

    def write(self, path, text):
        (self.dir / path).parent.mkdir(parents=True, exist_ok=True)
        (self.dir / path).write_text(text)

    def commit(self, msg):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', msg)
        return self.git('rev-parse', 'HEAD')

    def rebase(self, text=RESOLVED, test=None):
        """The worker's conflict fix by rebase and force-push: the branch's change replayed on main, resolved; the new head."""
        self.git('checkout', '-q', '-B', 'pr', 'main')
        self.write(self.path, text)
        if test:
            self.write(*test)
        return self.commit('ledger: spend_usd')

    def resolve(self, text=RESOLVED, test=None):
        """The worker's conflict fix: merge main, resolve the file, optionally add a test in the merge, commit; the new head."""
        subprocess.run(['git', '-C', str(self.dir), 'merge', '-q', '--no-ff', '--no-commit', 'main'], capture_output=True, text=True)
        self.write(self.path, text)
        if test:
            self.write(*test)
        return self.commit('Merge main into pr')


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='joins-')
        self.addCleanup(self.tmp.cleanup)
        self.repo = Repo(Path(self.tmp.name))


class BeforeMerge(Fixture):
    def test_names_the_conflicted_file_its_class_and_the_main_pr(self):
        self.assertEqual(joins.before_merge(str(self.repo.dir), self.repo.head, 'main'),
                         [joins.Join('dispatcher/ledger.py', 'Task', 'PR #719 (#702)')])


class OfMerge(Fixture):
    def test_the_workers_merge_names_the_same_join(self):
        merged = self.repo.resolve()
        self.assertEqual(joins.of_merge(str(self.repo.dir), merged), [joins.Join('dispatcher/ledger.py', 'Task', 'PR #719 (#702)')])


class TestsChanged(Fixture):
    def test_a_fix_that_only_resolves_changes_no_test(self):
        merged = self.repo.resolve()
        self.assertEqual(joins.tests_changed(str(self.repo.dir), self.repo.head, merged), [])

    def test_a_test_added_in_the_merge_or_after_it_is_named(self):
        merged = self.repo.resolve(test=('tests/test_ledger_join.py', 'def test_held_and_spend():\n    pass\n'))
        self.assertEqual(joins.tests_changed(str(self.repo.dir), self.repo.head, merged), ['tests/test_ledger_join.py'])
        self.repo.write('tests/test_ledger.py', 'def test_task():\n    assert True\n')
        later = self.repo.commit('test: the join')
        self.assertEqual(sorted(joins.tests_changed(str(self.repo.dir), self.repo.head, later)),
                         ['tests/test_ledger.py', 'tests/test_ledger_join.py'])


class Untested(Fixture):
    JOIN = [joins.Join('dispatcher/ledger.py', 'Task', 'PR #719 (#702)')]

    def test_a_fix_by_rebase_with_no_test_is_untested(self):
        # critic, PR #891: a rebase leaves no merge on the fix's line, and the join went unchecked
        new = self.repo.rebase()
        self.assertEqual(joins.untested(str(self.repo.dir), self.repo.head, new, 'main'), self.JOIN)
        self.repo.git('checkout', '-q', '-B', 'pr2', self.repo.head)
        with_test = self.repo.rebase(test=('tests/test_ledger_join.py', 'def test_held_and_spend():\n    pass\n'))
        self.assertEqual(joins.untested(str(self.repo.dir), self.repo.head, with_test, 'main'), [])

    def test_resolving_a_conflicted_test_file_is_no_joint_test(self):
        # critic, PR #891: taking main's side of a conflicted test file counted as the joint test
        with tempfile.TemporaryDirectory(prefix='joins-') as tmp:
            repo = Repo(Path(tmp))
            for side, text in (('ThangVuNguyenViet/software-factory-702-build', 'def test_task():\n    assert "held"\n'),
                               ('pr', 'def test_task():\n    assert "spend"\n')):
                repo.git('checkout', '-q', side)
                repo.write('tests/test_ledger.py', text)
                repo.commit('test side')
            repo.git('checkout', '-q', 'main')
            repo.git('merge', '-q', '--no-ff', '-m', 'Merge pull request #720 from o/x-703-build', 'ThangVuNguyenViet/software-factory-702-build')
            repo.git('checkout', '-q', 'pr')
            old = repo.git('rev-parse', 'HEAD')
            new = repo.resolve(test=('tests/test_ledger.py', 'def test_task():\n    assert "held"\n'))
            self.assertEqual([j.path for j in joins.untested(str(repo.dir), old, new, 'main')], ['dispatcher/ledger.py'])


class NotCode(unittest.TestCase):
    def test_a_conflict_only_in_a_lockfile_a_migration_journal_or_docs_is_no_join_in_code(self):
        # owner, 8 Dec 2026, spec round: "non-code conflicts are not joins" (kept)
        for path in ('pnpm-lock.yaml', 'drizzle/meta/_journal.json', 'docs/notes.md', 'README.md', 'plans/next.txt'):
            with self.subTest(path=path), tempfile.TemporaryDirectory(prefix='joins-') as tmp:
                repo = Repo(Path(tmp), path=path, base='a\nb\nc\n', main='a\nmain\nc\n', branch='a\nbranch\nc\n')
                found = joins.before_merge(str(repo.dir), repo.head, 'main')
                self.assertEqual([j.path for j in found], [path])
                self.assertFalse(joins.is_code(path))

    def test_source_files_are_code(self):
        for path in ('dispatcher/ledger.py', 'src/app/page.tsx', 'lib/main.dart', 'bin/dispatch'):
            with self.subTest(path=path):
                self.assertTrue(joins.is_code(path))


if __name__ == '__main__':
    unittest.main()
