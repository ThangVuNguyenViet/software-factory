"""libexec/wt-cap: deletes only merged, clean, pushed worktrees (ADR 0011, sf#521). Real git in temp dirs."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WT_CAP = Path(__file__).resolve().parent.parent / 'libexec' / 'wt-cap'


def git(cwd, *a):
    subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a], cwd=cwd, check=True, capture_output=True)


class WtCap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp.name = os.path.realpath(self.tmp.name)
        t = Path(self.tmp.name)
        self.remote, self.repo = t / 'remote.git', t / 'repo'
        git(t, 'init', '--bare', '-b', 'main', str(self.remote))
        git(t, 'clone', str(self.remote), str(self.repo))
        git(self.repo, 'checkout', '-b', 'main')
        (self.repo / 'a').write_text('a')
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-m', 'init')
        git(self.repo, 'push', '-u', 'origin', 'main')
        self.gh = t / 'gh'
        self.gh.write_text('#!/bin/sh\ncase "$*" in *"--head $MERGED_BRANCH "*) echo \'[{"number":1}]\';; '
                           '"issue view $OPEN_ISSUE "*) echo OPEN;; "issue view "*) echo CLOSED;; *) echo "[]";; esac\n')
        self.gh.chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def worktree(self, name, push=True):
        path = Path(self.tmp.name) / name.replace('/', '__')
        git(self.repo, 'worktree', 'add', '-b', name, str(path))
        (path / name.replace('/', '__')).write_text(name)
        git(path, 'add', '.')
        git(path, 'commit', '-m', name)
        if push:
            git(path, 'push', '-u', 'origin', name)
        return path

    def run_cap(self, *args, merged='', open_issue='0'):
        env = dict(os.environ, WT_CAP_GH=str(self.gh), MERGED_BRANCH=merged, OPEN_ISSUE=open_issue)
        return subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), *args], capture_output=True, text=True, env=env).stdout

    def test_deletes_merged_clean_worktree(self):
        p = self.worktree('done')
        out = self.run_cap(merged='done')
        self.assertIn('deleted', out)
        self.assertFalse(p.exists())

    def test_merged_worktree_with_leftovers_is_saved_then_deleted(self):
        # owner 4 Dec 2026: a task's worktree goes as soon as its PR merges; a worker's leftover edits are kept as a patch
        p = self.worktree('done')
        (p / 'a').write_text('changed')
        (p / 'new.txt').write_text('untracked')
        keep = Path(self.tmp.name) / 'leftovers'
        out = self.run_cap('--save-leftovers', str(keep), merged='done')
        self.assertIn('deleted', out)
        self.assertFalse(p.exists())
        patch = next(keep.glob('done-*.patch')).read_text()
        self.assertIn('changed', patch)
        self.assertIn('untracked', patch)

    def test_a_merged_design_session_stays_while_its_ticket_is_open(self):
        # 6 Dec: the design doc PR of paino#165 merged, and wt-cap deleted paino-165-grill and stopped its design session while the
        # ticket was still being built; ADR 0026 keeps a design session open until its ticket is done
        p = self.worktree('o/paino-165-grill')
        out = self.run_cap(merged='o/paino-165-grill', open_issue='165')
        self.assertIn('ticket still open', out)
        self.assertTrue(p.exists())

    def test_a_merged_worktree_goes_once_its_ticket_is_closed(self):
        p = self.worktree('o/paino-165-build')
        self.assertIn('deleted', self.run_cap(merged='o/paino-165-build', open_issue='999'))
        self.assertFalse(p.exists())

    def test_unmerged_worktree_with_leftovers_is_kept_even_with_save_leftovers(self):
        p = self.worktree('wip')
        (p / 'a').write_text('changed')
        out = self.run_cap('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'))
        self.assertIn('refuse', out)
        self.assertTrue(p.exists())

    def test_merged_worktree_with_leftovers_is_kept_without_the_flag(self):
        p = self.worktree('done')
        (p / 'a').write_text('changed')
        self.assertIn('uncommitted files', self.run_cap(merged='done'))
        self.assertTrue(p.exists())

    def test_orca_removes_the_worktree_and_its_session(self):
        p = self.worktree('done')
        orca = Path(self.tmp.name) / 'orca'
        orca.write_text('#!/bin/sh\necho "$@" > "$ORCA_LOG"\ngit -C "$REPO" worktree remove "${4#path:}"\n')
        orca.chmod(0o755)
        env = dict(os.environ, WT_CAP_GH=str(self.gh), MERGED_BRANCH='done', WT_CAP_ORCA=str(orca), ORCA_LOG=str(Path(self.tmp.name) / 'log'),
                   REPO=str(self.repo))
        out = subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca'], capture_output=True, text=True, env=env).stdout
        self.assertIn('and its Orca session', out)
        self.assertIn(f'worktree rm --worktree path:{p}', (Path(self.tmp.name) / 'log').read_text())
        self.assertFalse(p.exists())

    def test_orca_failure_falls_back_to_git(self):
        p = self.worktree('done')
        env = dict(os.environ, WT_CAP_GH=str(self.gh), MERGED_BRANCH='done', WT_CAP_ORCA=shutil.which('false'))
        out = subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca'], capture_output=True, text=True, env=env).stdout
        self.assertIn('deleted', out)
        self.assertFalse(p.exists())

    def test_orca_never_removes_a_refused_worktree(self):
        p = self.worktree('open')
        env = dict(os.environ, WT_CAP_GH=str(self.gh), WT_CAP_ORCA=shutil.which('true'))
        subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca'], capture_output=True, text=True, env=env)
        self.assertTrue(p.exists())

    def test_refuses_unpushed_commits(self):
        p = self.worktree('wip')
        (p / 'more').write_text('x')
        git(p, 'add', '.')
        git(p, 'commit', '-m', 'more')
        out = self.run_cap(merged='wip')
        self.assertIn('unpushed commits', out)
        self.assertTrue(p.exists())

    def test_refuses_no_upstream(self):
        p = self.worktree('local', push=False)
        self.assertIn('no upstream', self.run_cap(merged='local'))
        self.assertTrue(p.exists())

    def test_refuses_uncommitted_files(self):
        p = self.worktree('dirty')
        (p / 'junk').write_text('x')
        self.assertIn('uncommitted files', self.run_cap(merged='dirty'))
        self.assertTrue(p.exists())

    def test_refuses_unmerged_pr(self):
        p = self.worktree('open')
        self.assertIn('PR not merged', self.run_cap())
        self.assertTrue(p.exists())

    def test_dry_run_changes_nothing(self):
        p = self.worktree('done')
        out = self.run_cap('--dry-run', merged='done')
        self.assertIn('would delete', out)
        self.assertTrue(p.exists())

    def test_reports_over_cap(self):
        self.worktree('a1')
        self.assertIn('over cap', self.run_cap('--cap', '1'))


if __name__ == '__main__':
    unittest.main()
