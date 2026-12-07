"""libexec/ui_baseline.py against real git (moved from the deleted tests/test_ship_merge.py, sf#782): the reviewed after images of the
screens a PR touches become the baseline in one commit on the PR branch, and the CLI the dispatcher's merge step runs prints the result."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))

import ui_baseline  # noqa: E402


def git(*args, cwd):
    # sf#768: never the GIT_DIR a hook exported, so `git config user.name t` stays in the temp clone
    env = {k: v for k, v in os.environ.items() if k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE')}
    done = subprocess.run(['git', *args], cwd=cwd, text=True, capture_output=True, check=False, env=env)
    if done.returncode:
        raise AssertionError(f'git {args}: {done.stderr}')
    return done.stdout.strip()


class PromoteBaseline(unittest.TestCase):
    """libexec/ui_baseline.promote against real git: a bare origin, a PR branch, the author's worktree with its after images, and stand-ins
    for the project's two node scripts (baron has the real ones)."""

    AFFECTED = "console.log(JSON.stringify({affected: process.env.AFFECTED.split(',')}))"
    PROMOTE = """
import fs from 'node:fs'; import path from 'node:path';
const a = process.argv.slice(2), dir = a[0], pr = a[a.indexOf('--pr') + 1], commit = a[a.indexOf('--commit') + 1];
const manifest = fs.existsSync('docs/ui/baseline/manifest.json') ? JSON.parse(fs.readFileSync('docs/ui/baseline/manifest.json')) : {images: {}};
for (const f of fs.readdirSync(dir, {recursive: true}).filter((f) => f.endsWith('-actual.png'))) {
  const [testDir, screen, file] = f.split('/');
  const name = `${screen}/${file.replace('-actual.png', '')}-${testDir.split('-').pop()}.png`;
  fs.mkdirSync(path.join('docs/ui/baseline', screen), {recursive: true});
  fs.copyFileSync(path.join(dir, f), path.join('docs/ui/baseline', name));
  manifest.images[name] = {pr, commit};
}
fs.writeFileSync('docs/ui/baseline/manifest.json', JSON.stringify(manifest, null, 2));
"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.origin, self.checkout, self.author = root / 'origin.git', root / 'checkout', root / 'author'
        git('init', '-q', '--bare', '-b', 'main', str(self.origin), cwd=root)
        git('clone', '-q', str(self.origin), str(self.checkout), cwd=root)
        for key, value in (('user.name', 't'), ('user.email', 't@t'), ('commit.gpgsign', 'false')):
            git('config', key, value, cwd=self.checkout)
        (self.checkout / 'docs/ui/baseline/pairing').mkdir(parents=True)
        (self.checkout / 'docs/ui/baseline/home').mkdir(parents=True)
        (self.checkout / 'scripts/ui').mkdir(parents=True)
        (self.checkout / 'docs/ui/journeys.json').write_text(json.dumps({'screens': [{'id': 'pairing'}, {'id': 'home'}]}))
        (self.checkout / 'docs/ui/baseline/pairing/default-1440.png').write_text('old pairing')
        (self.checkout / 'docs/ui/baseline/home/default-1440.png').write_text('old home')
        (self.checkout / 'scripts/ui/affected-screens.mjs').write_text(self.AFFECTED)
        (self.checkout / 'scripts/ui/promote-baseline.mjs').write_text(self.PROMOTE)
        git('add', '.', cwd=self.checkout)
        git('commit', '-qm', 'start', cwd=self.checkout)
        git('push', '-q', 'origin', 'main', cwd=self.checkout)
        git('switch', '-qc', 'feature', cwd=self.checkout)
        (self.checkout / 'change.txt').write_text('a screen change\n')
        git('add', '.', cwd=self.checkout)
        git('commit', '-qm', 'feature', cwd=self.checkout)
        git('push', '-q', 'origin', 'feature', cwd=self.checkout)
        self.head = git('rev-parse', 'HEAD', cwd=self.checkout)
        git('switch', '-q', 'main', cwd=self.checkout)
        git('worktree', 'add', '-q', str(self.author), 'feature', cwd=self.checkout)
        results = self.author / 'test-results'
        for test_dir, screen, text in (
            ('pairing-default-1440', 'pairing', 'new pairing'),
            ('screens--home-default-1440', 'home', 'new home'),
        ):
            (results / test_dir / screen).mkdir(parents=True)
            (results / test_dir / screen / 'default-actual.png').write_text(text)
            (results / test_dir / screen / 'default-expected.png').write_text('the baseline')

    def promote(self, affected):
        with mock.patch.dict(os.environ, {'AFFECTED': affected}):
            return ui_baseline.promote('o/r', 7, 'feature', 'main', self.head, self.checkout)

    def on_remote(self, path):
        return git('show', f'refs/heads/feature:{path}', cwd=self.origin)

    def test_only_the_images_of_touched_screens_are_promoted_and_pushed_to_the_pr_branch(self):
        done = self.promote('pairing')
        self.assertEqual(done['head'], git('rev-parse', 'refs/heads/feature', cwd=self.origin))
        self.assertEqual(self.on_remote('docs/ui/baseline/pairing/default-1440.png'), 'new pairing')
        self.assertEqual(self.on_remote('docs/ui/baseline/home/default-1440.png'), 'old home', 'an untouched screen keeps its bytes')
        manifest = json.loads(self.on_remote('docs/ui/baseline/manifest.json'))
        self.assertEqual(manifest['images'], {'pairing/default-1440.png': {'pr': '7', 'commit': self.head}})
        self.assertIn('left alone', done['note'])
        self.assertEqual(git('worktree', 'list', cwd=self.checkout).count('\n'), 1, 'only the author worktree remains besides the checkout')

    def test_a_repository_without_a_journey_map_prints_no_baseline(self):
        # the PR branch has no map
        (self.author / 'docs/ui/journeys.json').unlink()
        git('commit', '-qam', 'no map', cwd=self.author)
        git('push', '-q', 'origin', 'feature', cwd=self.author)
        head = git('rev-parse', 'HEAD', cwd=self.author)
        done = ui_baseline.promote('o/r', 7, 'feature', 'main', head, self.checkout)
        self.assertEqual(done, {'head': None, 'note': 'no baseline (docs/ui/journeys.json is not in this repository)'})

    def test_no_after_images_or_no_touched_screen_changes_nothing(self):
        done = self.promote('')
        self.assertIsNone(done['head'])
        self.assertIn('touches no screen', done['note'])
        for image in (self.author / 'test-results').rglob('*-actual.png'):
            image.unlink()
        self.assertIn('no actual images', self.promote('pairing')['note'])

    def test_a_failing_script_is_a_note_not_an_exception(self):
        done = ui_baseline.promote('o/r', 7, 'feature', 'main', self.head, None)
        self.assertEqual(done, {'head': None, 'note': 'no baseline: no checkout of the repository on this machine'})
        done = ui_baseline.promote('o/r', 7, 'feature', 'main', 'f' * 40, self.checkout)
        self.assertIsNone(done['head'])
        self.assertIn('not promoted', done['note'])

    def test_the_cli_prints_the_promotion_as_one_json_line_the_dispatcher_reads(self):
        # sf#782: the dispatcher's merge step runs `ui_baseline.py promote --repo --pr` and parses its last stdout line
        fake = Path(self.tmp.name) / 'bin'
        fake.mkdir()
        (fake / 'gh').write_text('#!/bin/sh\necho \'{"headRefName": "feature", "baseRefName": "main", "headRefOid": "%s"}\'\n' % self.head)
        (fake / 'gh').chmod(0o755)
        env = {**os.environ, 'PATH': f'{fake}:{os.environ["PATH"]}', 'AFFECTED': 'pairing'}
        env = {k: v for k, v in env.items() if k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE')}
        done = subprocess.run([sys.executable, str(ROOT / 'libexec' / 'ui_baseline.py'), 'promote', '--repo', 'o/r', '--pr', '7',
                               '--checkout', str(self.checkout)], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(got['head'], git('rev-parse', 'refs/heads/feature', cwd=self.origin))
        self.assertIn('promoted the reviewed UI baseline', got['note'])


if __name__ == '__main__':
    unittest.main()
