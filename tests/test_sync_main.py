"""libexec/sync-main keeps a clone at origin/main by fast-forward only, and is never a blocker (real git in temp folders)."""

import contextlib
import importlib.machinery
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / 'libexec' / 'sync-main'


def git(cwd, *args):
    return subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


class SyncMain(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        # Every run here, including ship-merge's sync_mirror, logs under a temp HOME, never the real ~/.local/state/software-factory.
        env = mock.patch.dict(os.environ, {'HOME': str(self.tmp)})
        env.start()
        self.addCleanup(env.stop)
        for name in ('SF_SYNC_LOG', 'XDG_STATE_HOME'):
            os.environ.pop(name, None)
        self.up = self.tmp / 'up'
        self.up.mkdir()
        git(self.up, 'init', '-q', '-b', 'main')
        (self.up / 'a').write_text('1')
        git(self.up, 'add', '.')
        git(self.up, 'commit', '-qm', 'one')
        self.mirror = self.tmp / 'mirror'
        git(self.tmp, 'clone', '-q', str(self.up), 'mirror')

    def run_sync(self):
        env = {k: v for k, v in os.environ.items() if k not in ('SF_SYNC_LOG', 'XDG_STATE_HOME')}
        env['HOME'] = str(self.tmp)
        done = subprocess.run(['sh', str(SCRIPT), str(self.mirror)], capture_output=True, text=True, check=False, env=env)
        log = (self.tmp / '.local' / 'state' / 'software-factory' / 'mirror.sync.log').read_text().splitlines()[-1]
        return done, log

    def push_upstream(self, name):
        (self.up / name).write_text(name)
        git(self.up, 'add', '.')
        git(self.up, 'commit', '-qm', name)

    def test_log_goes_to_the_state_folder_not_next_to_the_clone(self):
        self.run_sync()
        self.assertFalse((self.tmp / 'mirror.sync.log').exists())

    def test_fast_forwards_and_logs_old_and_new_sha(self):
        old = git(self.mirror, 'rev-parse', '--short', 'HEAD')
        self.push_upstream('b')
        done, log = self.run_sync()
        self.assertEqual(done.returncode, 0)
        new = git(self.mirror, 'rev-parse', '--short', 'HEAD')
        self.assertNotEqual(old, new)
        self.assertIn(f'{old} -> {new} ok', log)

    def test_unchanged_run_logs_a_line_and_prints_nothing(self):
        done, log = self.run_sync()
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        self.assertIn('unchanged', log)

    def test_local_commit_means_a_warning_and_no_change(self):
        (self.mirror / 'local').write_text('x')
        git(self.mirror, 'add', '.')
        git(self.mirror, 'commit', '-qm', 'local')
        before = git(self.mirror, 'rev-parse', 'HEAD')
        self.push_upstream('b')
        done, log = self.run_sync()
        self.assertEqual(done.returncode, 0)
        self.assertIn('WARNING', done.stderr)
        self.assertIn('cannot fast-forward', log)
        self.assertEqual(git(self.mirror, 'rev-parse', 'HEAD'), before)

    def test_changed_tracked_file_is_kept_and_warned(self):
        (self.mirror / 'a').write_text('edited')
        self.push_upstream('b')
        done, _ = self.run_sync()
        self.assertEqual(done.returncode, 0)
        self.assertIn('WARNING', done.stderr)
        self.assertEqual((self.mirror / 'a').read_text(), 'edited')

    def test_missing_clone_is_a_warning_not_a_failure(self):
        done = subprocess.run(['sh', str(SCRIPT), str(self.tmp / 'nope')], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0)
        self.assertIn('skipped', (self.tmp / '.local' / 'state' / 'software-factory' / 'nope.sync.log').read_text())

    def test_ship_merge_runs_it_after_a_merge_and_a_failure_is_only_a_note(self):
        loader = importlib.machinery.SourceFileLoader('ship_merge_sync', str(SCRIPT.parent / 'ship-merge'))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('ship_merge_sync', loader))
        loader.exec_module(mod)
        self.push_upstream('b')
        os.environ['SF_MIRROR'] = str(self.mirror)
        os.environ.pop('SHIP_MERGE_NO_SYNC', None)
        try:
            mod.sync_mirror()
            self.assertTrue((self.mirror / 'b').exists())
            (self.mirror / 'a').write_text('edited')
            self.push_upstream('c')
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                mod.sync_mirror()
            self.assertIn('not synced', err.getvalue())
        finally:
            os.environ.pop('SF_MIRROR', None)


if __name__ == '__main__':
    unittest.main()
