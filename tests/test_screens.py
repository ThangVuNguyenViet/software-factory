"""pane/screens.py (owner D-2, 2026-11-26): a UI PR's screens are cheap. The reviewer's after images are shrunk and committed on the
branch, the before is the image the last merged PR committed, and scripts/ship/capture-pairs.mjs runs only when a screen has no
committed before. A PR that is not UI gets no screens, and only a changed screen is committed. A real git repo and real ImageMagick;
capture-pairs is a stand-in that records its calls."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import screens

ENV = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
GLOBS = ['web/**']


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def image(path, colour, size='1440x900'):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(['magick', '-size', size, f'xc:{colour}', str(path)], check=True)


@unittest.skipUnless(shutil.which('magick'), 'needs ImageMagick')
class Screens(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        git(self.repo, 'init', '-q', '-b', 'main')
        (self.repo / 'ship.json').write_text(json.dumps({'ui': {'globs': GLOBS}}))
        image(self.repo / screens.DEFAULT_STORE / 'inbox.png', 'white')  # the last merged PR's after
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'base')
        self.base = git(self.repo, 'rev-parse', 'HEAD')
        git(self.repo, 'checkout', '-qb', 'ticket')
        (self.repo / 'web').mkdir()
        (self.repo / 'web' / 'inbox.tsx').write_text('changed')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'ui change')
        self.scratch = self.root / 'scratch'
        self.folder = self.root / 'assets'
        self.captured = []

    def capture(self, repo, screens_yaml, folder, base):
        """capture-pairs.mjs's stand-in: writes a pair for every screen it is asked for, and records the call."""
        self.captured.append(str(screens_yaml))
        for name in self.wanted:
            image(Path(folder) / 'pairs' / f'{name}-before.png', 'gray')
            image(Path(folder) / 'pairs' / f'{name}-after.png', 'navy')
        return True, ''

    def prepare(self, changed=('web/inbox.tsx',), wanted=()):
        self.wanted = wanted
        if wanted:
            (self.scratch).mkdir(exist_ok=True)
            (self.scratch / 'screens.yaml').write_text('screens:\n' + ''.join(f'  - name: {n}\n    route: /{n}\n' for n in wanted))
        return screens.prepare(self.repo, self.base, self.scratch, self.folder, GLOBS, list(changed), capture=self.capture)

    def committed(self):
        return git(self.repo, 'show', '--name-only', '--format=', 'HEAD').split()

    def test_a_committed_before_means_no_capture_pairs(self):
        image(self.scratch / 'screens' / 'inbox.png', 'red')
        report = self.prepare(wanted=('inbox',))
        self.assertEqual(self.captured, [], 'the before came from the last merged PR; nothing was served')
        self.assertFalse(report['fallback'])
        self.assertEqual(report['pairs'], ['inbox'])
        self.assertTrue(
            (self.folder / 'pairs' / 'inbox-before.png').read_bytes().startswith(b'\x89PNG'), 'the before is the committed image'
        )
        self.assertEqual(self.committed(), [f'{screens.DEFAULT_STORE}/inbox.png'], 'the new after is committed for the next PR')

    def test_a_screen_with_no_committed_before_falls_back_to_capture_pairs(self):
        image(self.scratch / 'screens' / 'chat.png', 'red')
        report = self.prepare(wanted=('chat',))
        self.assertEqual(len(self.captured), 1)
        self.assertTrue(report['fallback'])
        self.assertIn('no committed before for chat', report['why'])
        self.assertEqual(report['pairs'], ['chat'])
        self.assertIn(f'{screens.DEFAULT_STORE}/chat.png', self.committed())

    def test_a_pr_that_is_not_ui_gets_no_screens(self):
        image(self.scratch / 'screens' / 'inbox.png', 'red')
        report = self.prepare(changed=('README.md',), wanted=('inbox',))
        self.assertEqual((report['pairs'], report['committed'], self.captured), ([], {}, []))
        self.assertEqual(self.committed(), ['web/inbox.tsx'], 'nothing committed')
        self.assertEqual(report['why'], 'not a UI PR: no screens')

    def test_a_repo_without_ui_globs_has_no_ui_prs(self):
        self.assertFalse(screens.is_ui(['web/inbox.tsx'], []))
        self.assertTrue(screens.is_ui(['web/inbox.tsx'], GLOBS))

    def test_an_unchanged_screen_is_not_committed(self):
        image(self.scratch / 'screens' / 'inbox.png', 'white')
        report = self.prepare(wanted=('inbox',))
        self.assertEqual(report['committed'], {})
        self.assertEqual(self.committed(), ['web/inbox.tsx'])
        self.assertEqual(screens.size_line(report), 'adds no image to the repository')

    def test_a_committed_screen_is_shrunk_and_its_size_is_said(self):
        image(self.scratch / 'screens' / 'inbox.png', 'red')
        report = self.prepare(wanted=('inbox',))
        stored = self.repo / screens.DEFAULT_STORE / 'inbox.png'
        width = subprocess.run(['magick', 'identify', '-format', '%w', str(stored)], capture_output=True, text=True, check=True).stdout
        self.assertEqual(int(width), screens.WIDTH)
        self.assertEqual(report['committed'], {'inbox': stored.stat().st_size})
        self.assertRegex(screens.size_line(report), r'^adds \d+ KB to the repository \(inbox \d+ KB\)$')

    def test_the_store_follows_ship_json(self):
        (self.repo / 'ship.json').write_text(json.dumps({'ui': {'globs': GLOBS, 'research': 'docs/ui-research'}}))
        self.assertEqual(screens.store(self.repo), 'docs/ui-research/screens')
        (self.repo / 'ship.json').write_text(json.dumps({'ui': {'globs': GLOBS, 'screens': 'design/shots/'}}))
        self.assertEqual(screens.store(self.repo), 'design/shots')


if __name__ == '__main__':
    unittest.main()
