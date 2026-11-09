"""bin/worktree-sweep's idle, stale and cap rules with real git repositories in a temporary folder. HOME moves there too."""

import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SWEEP = ROOT / 'bin' / 'worktree-sweep'
DAY = 86400


class WorktreeSweep(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='worktree-sweep-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.env = {
            **os.environ,
            'HOME': str(self.root),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        origin = self.root / 'origin.git'
        subprocess.run(['git', 'init', '--bare', '-b', 'main', str(origin)], capture_output=True, check=True, env=self.env)
        self.repo = self.root / 'work' / 'repo'
        self.repo.parent.mkdir()
        subprocess.run(['git', 'clone', str(origin), str(self.repo)], capture_output=True, check=True, env=self.env)
        self.git(self.repo, 'checkout', '-b', 'main')
        (self.repo / '.gitignore').write_text('node_modules/\nbuild/\n.dart_tool/\n.env\nkeepsake/\n')
        self.git(self.repo, 'add', '.')
        self.git(self.repo, 'commit', '-m', 'first')
        self.git(self.repo, 'push', '-u', 'origin', 'main')
        self.git(self.repo, 'remote', 'set-head', 'origin', 'main')

    def git(self, cwd, *arguments):
        return subprocess.run(['git', '-C', str(cwd), *arguments], text=True, capture_output=True, env=self.env, check=True).stdout.strip()

    def worktree(self, name, pushed=True, idle_days=0.0, folders=('node_modules', 'build')):
        """A worktree with one commit of its own, pushed or not, whose last git activity was idle_days ago, with ignored folders."""
        path = self.root / 'work' / name
        self.git(self.repo, 'worktree', 'add', '-b', name, str(path), 'main')
        (path / f'{name}.txt').write_text(name)
        self.git(path, 'add', '.')
        self.git(path, 'commit', '-m', name)
        if pushed:
            self.git(path, 'push', '-u', 'origin', name)
        for folder in folders:
            (path / folder).mkdir()
            (path / folder / 'file').write_text('x')
        self.age(path, idle_days)
        return path

    def age(self, path, days):
        gitdir = Path(self.git(path, 'rev-parse', '--absolute-git-dir'))
        stamp = time.time() - days * DAY
        for name in ('index', 'HEAD', 'logs/HEAD'):
            if (gitdir / name).exists():
                os.utime(gitdir / name, (stamp, stamp))

    def sweep(self, *arguments, apply=False):
        command = [str(SWEEP), *(['--apply'] if apply else []), *arguments, str(self.repo)]
        return subprocess.run(command, text=True, capture_output=True, env=self.env, check=False).stdout

    def test_a_pushed_worktree_idle_over_seven_days_is_a_removal_candidate_and_nothing_is_removed_in_a_dry_run(self):
        old = self.worktree('old', idle_days=8)
        output = self.sweep()
        self.assertIn('remove repo: old: idle 8 days', output)
        self.assertTrue(old.exists())

    def test_apply_removes_it_and_keeps_the_branch(self):
        old = self.worktree('old', idle_days=8)
        self.sweep(apply=True)
        self.assertFalse(old.exists())
        self.assertIn('old', self.git(self.repo, 'branch', '--list', 'old'))

    def test_a_worktree_idle_over_48_hours_loses_node_modules_and_build_and_stays(self):
        path = self.worktree('idle', idle_days=3, folders=('node_modules', 'build', 'keepsake'))
        (path / 'keepsake' / 'file').write_text('x')
        output = self.sweep(apply=True)
        self.assertIn('evicted repo: idle', output)
        self.assertFalse((path / 'node_modules').exists())
        self.assertFalse((path / 'build').exists())
        self.assertTrue((path / 'keepsake').exists())
        self.assertTrue((path / 'idle.txt').exists())

    def test_eviction_notes_the_install_again(self):
        path = self.worktree('idle', idle_days=3)
        (path / 'pnpm-lock.yaml').write_text('lockfileVersion: 9\n')
        self.git(path, 'add', '.')
        self.git(path, 'commit', '-m', 'lock')
        self.git(path, 'push')
        self.age(path, 3)
        self.sweep(apply=True)
        self.assertEqual((path / '.bootstrap-pending').read_text(), 'cd . && pnpm install --offline\n')
        self.assertEqual(self.git(path, 'status', '--porcelain'), '')

    def test_a_dry_run_lists_the_eviction_without_doing_it(self):
        path = self.worktree('idle', idle_days=3)
        self.assertIn('evict  repo: idle: build, node_modules', self.sweep())
        self.assertTrue((path / 'node_modules').exists())

    def test_a_worktree_idle_under_48_hours_is_left_whole(self):
        path = self.worktree('busy', idle_days=1)
        output = self.sweep(apply=True)
        self.assertNotIn('evict', output)
        self.assertTrue((path / 'node_modules').exists())

    def test_a_dirty_worktree_is_never_touched_however_old(self):
        path = self.worktree('dirty', idle_days=30)
        (path / 'unsaved.txt').write_text('work in progress')
        self.age(path, 30)
        output = self.sweep(apply=True)
        self.assertIn('keep   repo: dirty: uncommitted changes', output)
        self.assertTrue((path / 'unsaved.txt').exists())
        self.assertTrue((path / 'node_modules').exists())

    def test_an_unpushed_worktree_is_never_touched_however_old(self):
        path = self.worktree('unpushed', pushed=False, idle_days=30)
        output = self.sweep(apply=True)
        self.assertIn('keep   repo: unpushed: commits no remote has', output)
        self.assertTrue((path / 'node_modules').exists())

    def test_a_worktree_with_a_process_in_it_is_never_touched(self):
        path = self.worktree('busy', idle_days=30)
        process = subprocess.Popen(['sleep', '60'], cwd=path)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        output = self.sweep(apply=True)
        self.assertIn('keep   repo: busy: a process is working in it', output)
        self.assertTrue(path.exists())

    def test_only_the_newest_worktrees_stay_whatever_their_idle_time(self):
        paths = {name: self.worktree(name, idle_days=days) for name, days in (('a', 0.1), ('b', 0.2), ('c', 0.3))}
        output = self.sweep('--keep-newest', '2', apply=True)
        self.assertIn('removed repo: c: over the newest 2', output)
        self.assertTrue(paths['a'].exists() and paths['b'].exists())
        self.assertFalse(paths['c'].exists())

    def test_a_removed_worktree_archives_the_ignored_files_that_cannot_be_rebuilt(self):
        path = self.worktree('old', idle_days=8, folders=())
        (path / '.env').write_text('SECRET=1\n')
        self.sweep(apply=True)
        self.assertFalse(path.exists())
        archives = list((self.root / 'Workspace/workspace-archives/worktree-sweep').glob('repo-old-*.tar.gz'))
        self.assertEqual(len(archives), 1)

    def test_a_full_run_prunes_the_docker_builder_and_the_pnpm_store_only_when_applied(self):
        fake = self.root / 'bin'
        fake.mkdir()
        calls = self.root / 'calls'
        for name in ('docker', 'pnpm'):
            tool = fake / name
            tool.write_text(f'#!/bin/sh\necho "{name} $*" >> {calls}\n')
            tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        self.env['PATH'] = f'{fake}:{self.env["PATH"]}'
        empty = self.root / 'empty'
        empty.mkdir()
        dry = subprocess.run([str(SWEEP), '--root', str(empty)], text=True, capture_output=True, env=self.env, check=False).stdout
        self.assertIn('would run docker builder prune --force --filter until=72h', dry)
        self.assertIn('would run pnpm store prune', dry)
        self.assertFalse(calls.exists())
        subprocess.run([str(SWEEP), '--apply', '--root', str(empty)], text=True, capture_output=True, env=self.env, check=False)
        self.assertEqual(calls.read_text().splitlines(), ['docker builder prune --force --filter until=72h', 'pnpm store prune'])

    def test_a_run_for_one_repository_does_not_prune_the_caches(self):
        self.assertNotIn('prune', self.sweep())


if __name__ == '__main__':
    unittest.main()
