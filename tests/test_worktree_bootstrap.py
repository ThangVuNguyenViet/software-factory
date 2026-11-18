"""bin/machine worktree-bootstrap and hooks/post-checkout with real git repositories in a temporary folder."""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOTSTRAP = ROOT / 'libexec' / 'worktree-bootstrap'


class WorktreeBootstrap(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='worktree-bootstrap-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.env = {
            **os.environ,
            'HOME': str(self.root),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.git(self.repo, 'init', '-b', 'main')
        (self.repo / '.gitignore').write_text('.env\n.env.*\n!.env.example\nnode_modules/\n')
        (self.repo / '.worktreeinclude').write_text('# local secrets\n.env\n.env.*\n.env.example\nmissing.txt\n')
        (self.repo / '.env.example').write_text('KEY=\n')
        (self.repo / 'pnpm-lock.yaml').write_text('lockfileVersion: 9\n')
        (self.repo / 'web').mkdir()
        (self.repo / 'web' / 'pnpm-lock.yaml').write_text('lockfileVersion: 9\n')
        (self.repo / 'app').mkdir()
        (self.repo / 'app' / 'package-lock.json').write_text('{}')
        self.git(self.repo, 'add', '.')
        self.git(self.repo, 'commit', '-m', 'first')
        (self.repo / '.env').write_text('SECRET=1\n')
        (self.repo / '.env.local').write_text('LOCAL=1\n')

    def git(self, cwd, *arguments):
        return subprocess.run(['git', '-C', str(cwd), *arguments], text=True, capture_output=True, env=self.env, check=True).stdout.strip()

    def add_worktree(self, name='wt'):
        path = self.root / name
        self.git(self.repo, 'worktree', 'add', '-b', name, str(path), 'main')
        return path

    def bootstrap(self, *arguments):
        return subprocess.run([str(BOOTSTRAP), *arguments], text=True, capture_output=True, env=self.env, check=False)

    def test_a_new_worktree_gets_the_listed_ignored_files_and_a_pending_line_per_pnpm_project(self):
        path = self.add_worktree()
        result = self.bootstrap(str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((path / '.env').read_text(), 'SECRET=1\n')
        self.assertEqual((path / '.env.local').read_text(), 'LOCAL=1\n')
        self.assertEqual(
            (path / '.bootstrap-pending').read_text().splitlines(),
            ['cd . && pnpm install --offline', 'cd web && pnpm install --offline'],
        )

    def test_the_note_and_the_copied_files_leave_the_worktree_clean(self):
        path = self.add_worktree()
        self.bootstrap(str(path))
        self.assertEqual(self.git(path, 'status', '--porcelain'), '')

    def test_a_file_that_is_not_listed_or_not_ignored_is_not_copied_and_an_existing_one_is_kept(self):
        (self.repo / 'unlisted.key').write_text('x')
        path = self.add_worktree()
        (path / '.env').write_text('MINE=1\n')
        self.bootstrap(str(path))
        self.assertFalse((path / 'unlisted.key').exists())
        self.assertEqual((path / '.env').read_text(), 'MINE=1\n')

    def test_a_listed_path_that_git_tracks_is_left_to_checkout(self):
        (self.repo / '.worktreeinclude').write_text('pnpm-lock.yaml\n')
        self.git(self.repo, 'commit', '-am', 'list a tracked file')
        path = self.add_worktree()
        (path / 'pnpm-lock.yaml').write_text('changed in the worktree\n')
        self.bootstrap(str(path))
        self.assertEqual((path / 'pnpm-lock.yaml').read_text(), 'changed in the worktree\n')

    def test_running_it_twice_changes_nothing(self):
        path = self.add_worktree()
        self.bootstrap(str(path))
        first = (path / '.bootstrap-pending').read_text()
        self.bootstrap(str(path))
        self.assertEqual((path / '.bootstrap-pending').read_text(), first)
        exclude = (self.repo / '.git' / 'info' / 'exclude').read_text().splitlines()
        self.assertEqual(exclude.count('.bootstrap-pending'), 1)

    def test_a_project_without_pnpm_gets_no_note(self):
        self.git(self.repo, 'rm', '-q', 'pnpm-lock.yaml', 'web/pnpm-lock.yaml')
        self.git(self.repo, 'commit', '-m', 'drop pnpm')
        path = self.add_worktree()
        self.bootstrap(str(path))
        self.assertFalse((path / '.bootstrap-pending').exists())

    def test_the_main_checkout_is_left_alone(self):
        result = self.bootstrap(str(self.repo))
        self.assertEqual(result.returncode, 0)
        self.assertFalse((self.repo / '.bootstrap-pending').exists())

    def test_run_executes_the_pending_installs_and_removes_the_note(self):
        fake = self.root / 'bin'
        fake.mkdir()
        calls = self.root / 'pnpm-calls'
        pnpm = fake / 'pnpm'
        pnpm.write_text(f'#!/bin/sh\necho "$(pwd | sed "s|.*/||") $*" >> {calls}\n')
        pnpm.chmod(pnpm.stat().st_mode | stat.S_IEXEC)
        self.env['PATH'] = f'{fake}:{self.env["PATH"]}'
        path = self.add_worktree()
        self.bootstrap(str(path))
        result = self.bootstrap('--run', str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls.read_text().splitlines(), ['wt install --offline', 'web install --offline'])
        self.assertFalse((path / '.bootstrap-pending').exists())

    def test_a_failing_install_keeps_the_note(self):
        fake = self.root / 'bin'
        fake.mkdir()
        pnpm = fake / 'pnpm'
        pnpm.write_text('#!/bin/sh\nexit 3\n')
        pnpm.chmod(pnpm.stat().st_mode | stat.S_IEXEC)
        self.env['PATH'] = f'{fake}:{self.env["PATH"]}'
        path = self.add_worktree()
        self.bootstrap(str(path))
        self.assertEqual(self.bootstrap('--run', str(path)).returncode, 3)
        self.assertTrue((path / '.bootstrap-pending').exists())

    def test_git_worktree_add_triggers_the_hook_by_itself(self):
        hooks = self.root / 'hooks'
        hooks.mkdir()
        shutil.copy(ROOT / 'hooks' / 'post-checkout', hooks / 'post-checkout')
        self.env['SOFTWARE_FACTORY'] = str(ROOT)
        self.git(self.repo, 'config', 'core.hooksPath', str(hooks))
        path = self.add_worktree()
        self.assertEqual((path / '.env').read_text(), 'SECRET=1\n')
        self.assertTrue((path / '.bootstrap-pending').exists())

    def test_switching_branches_does_not_trigger_the_hook(self):
        hooks = self.root / 'hooks'
        hooks.mkdir()
        shutil.copy(ROOT / 'hooks' / 'post-checkout', hooks / 'post-checkout')
        self.env['SOFTWARE_FACTORY'] = str(ROOT)
        path = self.add_worktree()
        self.git(self.repo, 'config', 'core.hooksPath', str(hooks))
        self.git(path, 'checkout', '-b', 'other')
        self.assertFalse((path / '.env').exists())


if __name__ == '__main__':
    unittest.main()
