"""sf#768: the test suite leaves the real repo's .git/config unchanged when it runs inside a git hook.

A hook exports GIT_DIR; the old ship-merge test's `git config user.name t` in its temp clone then wrote `t <t@t>` into the shared checkout's
config (21 Nov), and every commit made there since carried that author. Run the real suite on that file with GIT_DIR set to a scratch
repo and compare the config's hash before and after (test_git_guards: its temp repos init and commit; ship merge and its test
were retired in sf#782)."""

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class SuiteInsideAHook(unittest.TestCase):
    def test_a_run_with_git_dir_exported_leaves_that_repo_config_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'shared'
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            config = repo / '.git' / 'config'
            before = hashlib.sha256(config.read_bytes()).hexdigest()
            env = {**os.environ, 'GIT_DIR': str(repo / '.git')}
            done = subprocess.run([sys.executable, str(ROOT / 'tests' / 'run_all.py'), 'test_git_guards'],
                                  capture_output=True, text=True, env=env, check=False, timeout=600)
            self.assertEqual(hashlib.sha256(config.read_bytes()).hexdigest(), before, config.read_text())
            self.assertEqual(done.returncode, 0, done.stdout[-2000:])


if __name__ == '__main__':
    unittest.main()
