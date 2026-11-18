"""bin/machine session-archive: a session is archived only when its worktree has nothing to lose; otherwise its work is pushed to a rescue
branch first. Real git repositories with a bare origin; `ao` is a fake that records kills."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'libexec' / 'session-archive'

FAKE_AO = """#!/usr/bin/env python3
import json, os, sys
state = json.load(open(os.environ['FAKE_AO_STATE']))
args = sys.argv[1:]
if args[:2] == ['session', 'get']:
    print(json.dumps({'session': state['sessions'][args[2]]}))
elif args[:2] == ['session', 'kill']:
    state['killed'].append(args[2]); json.dump(state, open(os.environ['FAKE_AO_STATE'], 'w'))
else:
    sys.exit('unexpected ao ' + ' '.join(args))
"""


class SessionArchive(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='session-archive-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fake = self.root / 'bin' / 'ao'
        fake.parent.mkdir()
        fake.write_text(FAKE_AO)
        fake.chmod(0o755)
        self.env = {
            **os.environ,
            'AO': str(fake),
            'AO_DATA_DIR': str(self.root / 'data'),
            'FAKE_AO_STATE': str(self.root / 'ao.json'),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
            'GIT_CONFIG_GLOBAL': '/dev/null',
        }
        self.origin = self.root / 'origin.git'
        self.git(self.root, 'init', '--bare', '-b', 'main', str(self.origin))
        self.tree = self.root / 'data' / 'worktrees' / 'app' / 'app-4'
        self.git(self.root, 'clone', str(self.origin), str(self.tree))
        (self.tree / 'README.md').write_text('app\n')
        self.git(self.tree, 'add', 'README.md')
        self.git(self.tree, 'commit', '-m', 'first')
        self.git(self.tree, 'push', 'origin', 'HEAD:main')
        self.git(self.tree, 'checkout', '-b', 'ao/app-4/fix-login')
        self.save({'app-4': {'id': 'app-4', 'projectId': 'app', 'branch': 'ao/app-4/fix-login', 'status': 'idle', 'activity': 'idle'}})

    def git(self, cwd, *args):
        return subprocess.run(['git', '-C', str(cwd), *args], env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def save(self, sessions):
        (self.root / 'ao.json').write_text(json.dumps({'sessions': sessions, 'killed': []}))

    def killed(self):
        return json.loads((self.root / 'ao.json').read_text())['killed']

    def archive(self, *args):
        done = subprocess.run(
            [str(SCRIPT), '--json', *args, 'app-4'], env=self.env, capture_output=True, text=True, timeout=60, check=False
        )
        return done.returncode, json.loads(done.stdout.splitlines()[-1]), done.stderr

    def remote_branch(self, name):
        return self.git(self.origin, 'for-each-ref', '--format=%(objectname)', f'refs/heads/{name}')

    def test_dry_run_is_the_default_and_changes_nothing(self):
        (self.tree / 'notes.txt').write_text('unsaved\n')
        code, result, _ = self.archive()
        self.assertEqual((code, result['action'], result['rescue_branch']), (0, 'would-rescue', 'rescue/app-4-fix-login'))
        self.assertEqual(self.killed(), [])
        self.assertEqual(self.remote_branch('rescue/app-4-fix-login'), '')

    def test_a_dirty_tree_is_pushed_to_a_rescue_branch_then_archived_and_left_as_it_was(self):
        (self.tree / 'README.md').write_text('app, edited\n')
        (self.tree / 'notes.txt').write_text('unsaved\n')
        before = (self.git(self.tree, 'rev-parse', 'HEAD'), self.git(self.tree, 'status', '--porcelain'))
        code, result, _ = self.archive('--apply')
        self.assertEqual((code, result['action']), (0, 'rescued-and-archived'))
        self.assertEqual(self.remote_branch('rescue/app-4-fix-login'), result['rescue_commit'])
        saved = self.git(self.origin, 'show', f'{result["rescue_commit"]}:notes.txt')
        self.assertEqual(saved, 'unsaved')
        self.assertEqual(self.git(self.origin, 'show', f'{result["rescue_commit"]}:README.md'), 'app, edited')
        self.assertEqual(self.killed(), ['app-4'])
        self.assertEqual((self.git(self.tree, 'rev-parse', 'HEAD'), self.git(self.tree, 'status', '--porcelain')), before)

    def test_an_unpushed_commit_is_pushed_to_a_rescue_branch_then_archived(self):
        (self.tree / 'fix.txt').write_text('fix\n')
        self.git(self.tree, 'add', 'fix.txt')
        self.git(self.tree, 'commit', '-m', 'fix, never pushed')
        local = self.git(self.tree, 'rev-parse', 'HEAD')
        code, result, _ = self.archive('--apply')
        self.assertEqual((code, result['action']), (0, 'rescued-and-archived'))
        self.assertEqual(self.git(self.origin, 'rev-parse', f'{result["rescue_commit"]}^'), local)
        self.assertEqual(self.killed(), ['app-4'])

    def test_a_clean_pushed_tree_is_archived_with_no_rescue_branch(self):
        self.git(self.tree, 'push', 'origin', 'ao/app-4/fix-login')
        code, result, _ = self.archive('--apply')
        self.assertEqual((code, result['action'], result['rescue_branch']), (0, 'archived', None))
        self.assertEqual(self.killed(), ['app-4'])
        self.assertEqual(self.remote_branch('rescue/app-4-fix-login'), '')

    def test_when_the_rescue_push_fails_it_refuses_and_kills_nothing(self):
        (self.tree / 'notes.txt').write_text('unsaved\n')
        self.git(self.tree, 'remote', 'set-url', 'origin', str(self.root / 'gone.git'))
        code, result, stderr = self.archive('--apply')
        self.assertEqual((code, result['action']), (3, 'refused'))
        self.assertIn('rescue push', stderr)
        self.assertEqual(self.killed(), [])

    def hook(self):
        env = {**self.env, 'AO_WORKTREE_PATH': str(self.tree)}
        return subprocess.run(
            [str(SCRIPT), '--pre-remove'], env=env, cwd=self.tree, capture_output=True, text=True, timeout=60, check=False
        )

    def test_ao_pre_remove_hook_saves_a_dirty_tree_before_ao_deletes_it(self):
        (self.tree / 'notes.txt').write_text('unsaved\n')
        done = self.hook()
        self.assertEqual(done.returncode, 0, done.stderr)
        commit = self.remote_branch('rescue/app-4-fix-login')
        self.assertEqual(self.git(self.origin, 'show', f'{commit}:notes.txt'), 'unsaved')

    def test_ao_pre_remove_hook_fails_so_ao_keeps_the_tree_when_the_push_fails(self):
        (self.tree / 'notes.txt').write_text('unsaved\n')
        self.git(self.tree, 'remote', 'set-url', 'origin', str(self.root / 'gone.git'))
        self.assertEqual(self.hook().returncode, 3)

    def test_ao_pre_remove_hook_passes_a_clean_tree_without_pushing(self):
        self.git(self.tree, 'push', 'origin', 'ao/app-4/fix-login')
        self.assertEqual(self.hook().returncode, 0)
        self.assertEqual(self.remote_branch('rescue/app-4-fix-login'), '')

    def test_an_active_session_is_refused(self):
        self.save({'app-4': {'id': 'app-4', 'projectId': 'app', 'branch': 'ao/app-4/fix-login', 'status': 'working', 'activity': 'active'}})
        code, result, _ = self.archive('--apply')
        self.assertEqual((code, result['action']), (3, 'refused'))
        self.assertEqual(self.killed(), [])


if __name__ == '__main__':
    unittest.main()
