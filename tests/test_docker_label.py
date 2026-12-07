"""libexec/docker-label (ADR 0035 item 10, sf#799): every Docker container a worker starts carries its task as a label, so the sweep
(libexec/proc-reap) can remove it once the task is done. Workers' `docker` is this script (~/.local/bin/docker, put there by
bin/sf-install): in a worktree it adds `--label sf.task=<owner/repo#n> --label sf.worktree=<worktree>` to `run` and `create`, and hands
everything else to the real docker unchanged. The real docker here is a fake later on PATH that records its arguments."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SHIM = ROOT / 'libexec' / 'docker-label'

REAL = '#!/bin/sh\nprintf "%s\\n" "$@" > "$DOCKER_ARGS"\nexit 3\n'


class Label(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))      # the Mac's /var is /private/var
        self.shim_bin, self.real_bin = self.tmp / '.local' / 'bin', self.tmp / 'usr-bin'
        self.shim_bin.mkdir(parents=True)
        self.real_bin.mkdir()
        (self.shim_bin / 'docker').symlink_to(SHIM)
        (self.real_bin / 'docker').write_text(REAL)
        (self.real_bin / 'docker').chmod(0o755)
        self.args = self.tmp / 'args'
        self.worktree = self.tmp / 'Workspace' / 'carehub' / 'worktrees' / 'carehub' / 'carehub-1157-build'
        (self.worktree / 'backend').mkdir(parents=True)
        git = ['git', '-C', str(self.worktree)]
        subprocess.run([*git, 'init', '-q'], check=True)
        subprocess.run([*git, 'remote', 'add', 'origin', 'git@github.com:Braise-Lab/carehub.git'], check=True)

    def docker(self, *argv, cwd):
        env = {**os.environ, 'HOME': str(self.tmp), 'PATH': f'{self.shim_bin}:{self.real_bin}:{os.environ["PATH"]}',
               'DOCKER_ARGS': str(self.args)}
        done = subprocess.run(['docker', *argv], cwd=cwd, env=env, capture_output=True, text=True, timeout=30)
        return done.returncode, self.args.read_text().splitlines()

    def test_run_and_create_in_a_worktree_carry_the_task_and_the_worktree(self):
        labels = ['--label', 'sf.task=Braise-Lab/carehub#1157', '--label', f'sf.worktree={self.worktree}']
        code, got = self.docker('run', '-d', '--rm', 'postgres:16', cwd=self.worktree / 'backend')
        self.assertEqual(code, 3)       # the real docker's exit code comes back
        self.assertEqual(got, ['run', *labels, '-d', '--rm', 'postgres:16'])
        _, got = self.docker('--context', 'colima', 'container', 'create', 'redis', cwd=self.worktree)
        self.assertEqual(got, ['--context', 'colima', 'container', 'create', *labels, 'redis'])

    def test_other_commands_and_other_folders_pass_through_unchanged(self):
        _, got = self.docker('ps', '-a', cwd=self.worktree)
        self.assertEqual(got, ['ps', '-a'])
        _, got = self.docker('run', '-d', 'postgres:16', cwd=self.tmp)
        self.assertEqual(got, ['run', '-d', 'postgres:16'])


class Install(unittest.TestCase):
    """bin/sf-install puts the label script in front of the real docker on each machine that has one."""

    def setUp(self):
        sys.path.insert(0, str(ROOT))
        from dispatcher import install
        self.install = install
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.local, self.real = self.tmp / '.local' / 'bin', self.tmp / 'usr-bin'
        self.real.mkdir()
        (self.real / 'docker').write_text(REAL)
        (self.real / 'docker').chmod(0o755)

    def items(self, path):
        with mock.patch.dict(os.environ, {'HOME': str(self.tmp), 'PATH': path}):
            return self.install.docker_items(ROOT)

    def test_a_missing_label_script_is_drift_and_the_fix_puts_it_before_the_real_docker(self):
        path = f'{self.local}:{self.real}:/usr/bin:/bin'
        items = self.items(path)
        self.assertEqual(len(items), 1, items)
        (what, why, fix), = items
        self.assertIn('docker', what)
        with mock.patch.dict(os.environ, {'HOME': str(self.tmp), 'PATH': path}):
            fix()
        self.assertEqual(os.path.realpath(self.local / 'docker'), str(SHIM))
        self.assertEqual(self.items(path), [])

    def test_a_path_with_the_real_docker_first_is_reported_without_a_fix(self):
        path = f'{self.real}:{self.local}:/usr/bin:/bin'
        self.local.mkdir(parents=True)
        (self.local / 'docker').symlink_to(SHIM)
        items = self.items(path)
        self.assertEqual(len(items), 1, items)
        (what, why, fix), = items
        self.assertIsNone(fix)
        self.assertIn(str(self.real), why)

    def test_no_docker_no_item(self):
        self.assertEqual(self.items(f'{self.local}:/nonexistent'), [])


if __name__ == '__main__':
    unittest.main()
