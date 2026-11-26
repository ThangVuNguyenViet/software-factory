"""libexec/same_change.py (token retro 1): a rebase that leaves the PR's own diff alone keeps the approval; any change of content or a
check that is not green asks again. Against real temporary git repositories."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import same_change

ENV = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}


class Rebase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.git('init', '-q', '-b', 'main')
        self.commit('a.txt', ''.join(f'line {n}\n' for n in range(30)), 'base')
        self.git('checkout', '-q', '-b', 'feature')
        self.commit('a.txt', ''.join(f'line {n}\n' for n in range(29)) + 'line 29 changed\n', 'the change')
        self.approved = self.git('rev-parse', 'HEAD')
        self.git('checkout', '-q', 'main')
        self.commit('a.txt', 'new first line\n' + ''.join(f'line {n}\n' for n in range(30)), 'main moves')
        self.commit('b.txt', 'other\n', 'main moves again')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=ENV, capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, name, text, message):
        (self.repo / name).write_text(text)
        self.git('add', name)
        self.git('commit', '-q', '-m', message)

    def rebase(self):
        self.git('checkout', '-q', 'feature')
        self.git('rebase', '-q', 'main')
        return self.git('rev-parse', 'HEAD')

    def test_a_rebase_onto_a_moved_main_keeps_the_patch_id(self):
        before = same_change.local_patch_id('main~2', self.approved, cwd=self.repo)
        head = self.rebase()
        self.assertNotEqual(head, self.approved)
        after = same_change.local_patch_id('main', head, cwd=self.repo)
        self.assertEqual(before, after)
        outcome, said = same_change.rule(self.approved, before, head, after, True)
        self.assertEqual(outcome, same_change.SAME)
        self.assertEqual(
            said, f'Merged at {head[:12]}: same content as approved at {self.approved[:12]}, only rebased (patch-id {after[:12]}).'
        )

    def test_a_commit_on_top_of_the_rebase_changes_the_patch_id_and_asks_again(self):
        before = same_change.local_patch_id('main~2', self.approved, cwd=self.repo)
        self.rebase()
        self.commit('c.txt', 'more\n', 'more work')
        head = self.git('rev-parse', 'HEAD')
        after = same_change.local_patch_id('main', head, cwd=self.repo)
        self.assertNotEqual(before, after)
        outcome, said = same_change.rule(self.approved, before, head, after, True)
        self.assertEqual(outcome, same_change.ASK)
        self.assertIn('content changed', said)


class Rule(unittest.TestCase):
    def test_an_unmoved_head_merges_as_approved(self):
        self.assertEqual(same_change.rule('a' * 40, 'p' * 40, 'a' * 40, None, False)[0], same_change.UNMOVED)

    def test_no_recorded_patch_id_asks_again(self):
        outcome, said = same_change.rule('a' * 40, None, 'b' * 40, 'p' * 40, True)
        self.assertEqual(outcome, same_change.ASK)
        self.assertIn('recorded no patch-id', said)

    def test_red_or_pending_checks_ask_again(self):
        for rollup, why in (([{'name': 'gate', 'status': 'COMPLETED', 'conclusion': 'FAILURE'}], 'gate failure'),
                            ([{'name': 'gate', 'status': 'IN_PROGRESS'}], 'gate in_progress'),
                            ([{'context': 'local/gate', 'state': 'PENDING', '__typename': 'StatusContext'}], 'local/gate pending')):  # fmt: skip
            with self.subTest(why=why):
                green, said = same_change.checks_green(rollup)
                self.assertFalse(green)
                self.assertIn(why, said)
                self.assertEqual(same_change.rule('a' * 40, 'p' * 40, 'b' * 40, 'p' * 40, green, said)[0], same_change.ASK)

    def test_passed_skipped_and_no_checks_are_green(self):
        self.assertEqual(same_change.checks_green([]), (True, ''))
        rollup = [{'name': 'a', 'status': 'COMPLETED', 'conclusion': 'SUCCESS'}, {'name': 'b', 'status': 'COMPLETED', 'conclusion': 'SKIPPED'},
                  {'context': 'local/gate', 'state': 'SUCCESS', '__typename': 'StatusContext'}]  # fmt: skip
        self.assertEqual(same_change.checks_green(rollup), (True, ''))


if __name__ == '__main__':
    unittest.main()
