"""The ticket-loop workflow's step, run as the Mac's runner runs it, against a main checkout that is behind origin/main."""

import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parent.parent / '.github' / 'workflows' / 'ticket-loop.yml'
GIT_ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}


def run_block():
    lines = WORKFLOW.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == 'run: |')
    body = []
    for line in lines[start + 1 :]:
        if line.strip() and not line.startswith(' ' * 10):
            break
        body.append(line)
    return textwrap.dedent('\n'.join(body))


class RunsTheLoopItJustMerged(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.env = {**os.environ, **GIT_ENV}
        self.origin, self.checkout, self.log = root / 'origin', root / 'checkout', root / 'ran.log'
        self.git(root, 'init', '-q', '-b', 'main', str(self.origin))
        (self.origin / 'README.md').write_text('x\n')
        self.git(self.origin, 'add', '.')
        self.git(self.origin, 'commit', '-qm', 'before the loop moved here')
        self.git(root, 'clone', '-q', str(self.origin), str(self.checkout))

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, cwd, *args):
        subprocess.run(['git', *args], cwd=cwd, env=self.env, check=True, capture_output=True)

    def merge_the_loop(self):
        script = self.origin / 'loop' / 'scripts' / 'on_github.py'
        script.parent.mkdir(parents=True)
        script.write_text(f'import sys\nopen({str(self.log)!r}, "w").write(" ".join(sys.argv[1:]))\n')
        self.git(self.origin, 'add', '.')
        self.git(self.origin, 'commit', '-qm', 'the loop moves here')

    def step(self):
        env = {**self.env, 'LOOP_CHECKOUT': str(self.checkout), 'EVENT': 'merge', 'PR': '58', 'REPO': 'o/r'}
        return subprocess.run(['bash', '-e', '-c', run_block()], env=env, capture_output=True, text=True, check=False)

    def test_a_checkout_behind_main_fast_forwards_and_runs_the_merged_loop(self):
        self.merge_the_loop()
        done = self.step()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.log.read_text(), '--event merge --repo o/r --pr 58')

    def test_a_checkout_without_the_loop_fails_and_says_so(self):
        done = self.step()
        self.assertEqual(done.returncode, 1)
        self.assertIn('has no loop/scripts/on_github.py', done.stdout)


if __name__ == '__main__':
    unittest.main()
