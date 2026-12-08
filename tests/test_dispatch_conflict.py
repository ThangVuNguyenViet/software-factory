"""sf#874 (ADR 0045): a conflict fix that joins code carries a joint test. From the merge gate's conflict hand-back (the sender) to what the
worker is told and what worker-done takes, through bin/dispatch with the fake gh and orca of test_dispatch_tracer and a real git checkout
(tests/test_joins.py's fixture: main took PR #719's `held`, the branch adds `spend_usd` beside it in class Task)."""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402
from test_joins import Repo  # noqa: E402

JOIN = 'dispatcher/ledger.py (Task) with PR #719 (#702)'


class ConflictFix(Dispatch):
    """The PR's checkout is ~/Workspace/app (the dispatcher's checkout of acme/app) under a HOME of the test's own."""

    def setUp(self):
        super().setUp()
        self.repo = None

    def checkout(self, **kw):
        self.repo = Repo(self.root / 'Workspace' / 'app', **kw)
        return self.repo

    def run_cli(self, *args, **kw):
        old = os.environ.get('HOME')
        os.environ['HOME'] = str(self.root)
        try:
            return super().run_cli(*args, **kw)
        finally:
            os.environ['HOME'] = old

    def handed_back(self):
        """The approved PR at the merge gate conflicts with main: the gate hands it back to its build worker."""
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': self.built_page()})]),
                  prs={'12': pr(head=self.repo.head)})
        self.merge_fails('Not merged: main conflicts with the head branch in dispatcher/ledger.py.')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('step:build', self.labels(), done.stdout + done.stderr)
        self.merge_fails(None)

    def pushed(self, head):
        db = self.db()
        db['prs']['12']['head'] = head
        self.state_file.write_text(json.dumps(db))

    def worker_done(self, repo_dir=None):
        return self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--repo-dir', str(repo_dir or self.repo.dir))


class HandBack(ConflictFix):
    def test_the_worker_is_told_where_its_change_meets_main_and_to_write_a_joint_test(self):
        self.checkout()
        self.handed_back()
        sends = [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]
        self.assertEqual(len(sends), 1)
        sent = Path(sends[0][sends[0].index('--body-file') + 1]).read_text()
        self.assertIn(JOIN, sent)
        self.assertIn('joint test', sent)


class WorkerDone(ConflictFix):
    def test_a_code_join_with_no_new_or_changed_test_is_refused_naming_the_join(self):
        self.checkout()
        self.handed_back()
        self.pushed(self.repo.resolve())
        done = self.worker_done()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn(JOIN, done.stderr)
        self.assertIn('joint test', done.stderr)
        self.assertIn('step:build', self.labels())          # nothing moved: the worker writes the test and runs worker-done again

    def test_with_a_joint_test_the_fix_is_taken_and_merges_on_the_owners_merge(self):
        self.checkout()
        self.handed_back()
        self.pushed(self.repo.resolve(test=('tests/test_ledger_join.py', 'def test_held_and_spend():\n    pass\n')))
        done = self.worker_done()
        self.assertEqual(done.returncode, 0, done.stderr)
        tick = self.run_cli('tick')
        self.assertIn('step:done', self.labels(), tick.stdout + tick.stderr)     # no critic, no page: his Merge stands (owner, 7 Dec 2026)

    def test_a_conflict_only_in_a_lockfile_is_taken_without_a_test(self):
        self.checkout(path='pnpm-lock.yaml', base='a\nb\nc\n', main='a\nmain\nc\n', branch='a\nbranch\nc\n')
        self.handed_back()
        self.pushed(self.repo.resolve(text='a\nmain\nbranch\nc\n'))
        done = self.worker_done()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_merge_with_no_conflict_left_is_taken_without_a_test(self):
        # main moved again under the fix so that it merges clean: nothing was joined in a conflict
        self.checkout(path='src/app.py', base='a = 1\nb = 2\nc = 3\nd = 4\n', main='a = 0\nb = 2\nc = 3\nd = 4\n',
                      branch='a = 1\nb = 2\nc = 3\nd = 5\n')
        self.handed_back()
        self.pushed(self.repo.resolve(text='a = 0\nb = 2\nc = 3\nd = 5\n'))
        done = self.worker_done()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_checkout_git_cannot_read_is_noted_and_never_refused(self):
        # owner, 8 Dec 2026, spec round (kept): no refusal when git cannot be read
        self.checkout()
        self.handed_back()
        self.pushed(self.repo.resolve())
        done = self.worker_done(repo_dir=self.root / 'nowhere')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('joint-test check of this conflict fix was skipped', done.stderr)

    def test_a_fix_by_rebase_with_no_test_is_refused_too(self):
        # critic, PR #891: a rebase and force-push left no merge to read
        self.checkout()
        self.handed_back()
        self.pushed(self.repo.rebase())
        done = self.worker_done()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn(JOIN, done.stderr)


if __name__ == '__main__':
    import unittest
    unittest.main()
