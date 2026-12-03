"""bin/worktree-tidy: removes only the known generated untracked paths of the current worktree, names them, and never touches work."""

import subprocess
import tempfile
import unittest
from pathlib import Path

TIDY = Path(__file__).resolve().parent.parent / 'bin' / 'worktree-tidy'


def git(cwd, *args):
    return subprocess.run(
        ['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout


class WorktreeTidy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        git(self.root, 'init', '-q', '-b', 'main')
        (self.root / 'tracked.txt').write_text('a')
        (self.root / 'sub').mkdir()
        (self.root / 'sub' / 'pnpm-lock.yaml').write_text('tracked sub lock')
        git(self.root, 'add', '-A')
        git(self.root, 'commit', '-qm', 'base')

    def put(self, path, text='x'):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def tidy(self, *args):
        done = subprocess.run([str(TIDY), *args], cwd=self.root, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_removes_the_known_generated_paths_and_names_each(self):
        for path in (
            '.DS_Store',
            'docs/.DS_Store',
            '.archify/x/a.json',
            'pkg/.archify/b.html',
            'test-results/r.xml',
            'playwright-report/i.html',
            'pnpm-lock.yaml',
        ):
            self.put(path)
        out = self.tidy()
        for name in ('.DS_Store', 'docs/.DS_Store', '.archify/', 'pkg/.archify/', 'test-results/', 'playwright-report/', 'pnpm-lock.yaml'):
            self.assertIn(f'removed {name}', out)
        self.assertEqual(git(self.root, 'status', '--porcelain'), '')
        self.assertIn('nothing uncommitted is left', out)

    def test_never_touches_work_tracked_files_or_review_outputs(self):
        for path in (
            'notes.md',
            'analysis/a.ts',
            'docs/handoffs/clip.mp4',
            'plans/reports/page.html',
            'review-manifest.json',
            '.review-evidence/s.mjs',
            'sub/other-pnpm-lock.yaml',
        ):
            self.put(path)
        self.put('tracked.txt', 'modified')
        self.put('sub/pnpm-lock.yaml', 'modified tracked lock')
        self.put('.DS_Store')
        out = self.tidy()
        self.assertIn('removed .DS_Store', out)
        for path in (
            'notes.md',
            'analysis/a.ts',
            'docs/handoffs/clip.mp4',
            'plans/reports/page.html',
            'review-manifest.json',
            '.review-evidence/s.mjs',
            'sub/other-pnpm-lock.yaml',
        ):
            self.assertTrue((self.root / path).exists(), path)
        self.assertEqual((self.root / 'tracked.txt').read_text(), 'modified')
        self.assertEqual((self.root / 'sub' / 'pnpm-lock.yaml').read_text(), 'modified tracked lock')
        self.assertIn('look like work', out)
        self.assertIn('M tracked.txt', out)

    def test_a_root_lockfile_the_repo_tracks_is_never_touched(self):
        self.put('pnpm-lock.yaml')
        git(self.root, 'add', 'pnpm-lock.yaml')
        git(self.root, 'commit', '-qm', 'lock')
        self.put('pnpm-lock.yaml', 'edited')
        self.tidy()
        self.assertEqual((self.root / 'pnpm-lock.yaml').read_text(), 'edited')

    def test_dry_run_changes_nothing(self):
        self.put('.archify/x.json')
        out = self.tidy('-n')
        self.assertIn('would remove .archify/', out)
        self.assertTrue((self.root / '.archify' / 'x.json').exists())

    def test_ignored_files_are_left_alone(self):
        self.put('.gitignore', 'test-results/\n')
        git(self.root, 'add', '.gitignore')
        git(self.root, 'commit', '-qm', 'ignore')
        self.put('test-results/r.xml')
        self.tidy()
        self.assertTrue((self.root / 'test-results' / 'r.xml').exists())

    def test_outside_a_repository_it_only_says_so(self):
        with tempfile.TemporaryDirectory() as plain:
            done = subprocess.run([str(TIDY)], cwd=plain, capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0)
            self.assertIn('not in a git worktree', done.stderr)


if __name__ == '__main__':
    unittest.main()
