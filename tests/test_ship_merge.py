"""bin/ship-merge, the terminal ship command (sf#165): pinned to the reviewed head, through the SDLC merge gate, then the loop's merge
event. GitHub, the gate and the loop are fakes; nothing runs for real."""

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))


def load():
    loader = importlib.machinery.SourceFileLoader('ship_merge', str(ROOT / 'bin' / 'ship-merge'))
    spec = importlib.util.spec_from_loader('ship_merge', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


ship_merge = load()
HEAD = 'a' * 40


class FakeGitHub:
    def __init__(self, **pull):
        self.pull = {'state': 'open', 'merged': False, 'draft': False, 'head': {'sha': HEAD}, **pull}
        self.calls = []
        self.merge_answer = (True, {'merged': True, 'sha': 'm' * 40})

    def __call__(self, *args, stdin=None):
        self.calls.append((args[1], args[2], json.loads(stdin) if stdin else None))
        if args[1] == 'GET':
            return True, self.pull
        if args[2].endswith('/merge'):
            return self.merge_answer
        return True, {}


class ShipMerge(unittest.TestCase):
    def ship(self, gh, notes=(), commit=None, ready=None):
        self.fired, self.said = [], []

        def fire(repo, pr, wait=False):
            self.fired.append((repo, pr, wait))
            return {'fired': 'merge', 'log': 'merge-events.log'}

        return ship_merge.ship('o/r', 7, commit, gh=gh, notes_of=lambda repo, pr: list(notes), fire=fire, ready=ready, out=self.said.append)

    def test_merges_the_head_pinned_and_fires_the_loop(self):
        gh = FakeGitHub()
        done = self.ship(gh, commit=HEAD[:9])
        self.assertEqual(done['merged'], HEAD)
        merge = [c for c in gh.calls if c[1].endswith('/merge')]
        self.assertEqual(merge, [('PUT', 'repos/o/r/pulls/7/merge', {'sha': HEAD, 'merge_method': 'merge'})])
        self.assertEqual(self.fired, [('o/r', 7, False)])
        self.assertFalse([c for c in gh.calls if c[1].endswith('/comments')], 'a passing gate needs no note')

    def test_a_missing_stage_is_a_note_on_the_pr_not_a_refusal(self):
        gh = FakeGitHub()
        self.ship(gh, notes=['missing: research (Research checked and saved)'])
        comment = [c for c in gh.calls if c[1].endswith('/comments')]
        self.assertEqual(len(comment), 1)
        self.assertIn('missing: research', comment[0][2]['body'])
        self.assertIn('Note: missing: research (Research checked and saved)', self.said)
        self.assertEqual(len(self.fired), 1)

    def test_a_head_that_moved_after_the_page_is_refused_and_nothing_merges(self):
        gh = FakeGitHub()
        with self.assertRaisesRegex(ship_merge.Refused, 'moved on to aaaaaaaaa after the page you saw'):
            self.ship(gh, commit='b' * 40)
        self.assertEqual([c[0] for c in gh.calls], ['GET'])
        self.assertEqual(self.fired, [])

    def test_a_closed_pr_is_refused_and_a_merged_one_only_fires_the_loop(self):
        with self.assertRaisesRegex(ship_merge.Refused, 'the PR is closed'):
            self.ship(FakeGitHub(state='closed'))
        gh = FakeGitHub(state='closed', merged=True, merge_commit_sha='c' * 40)
        done = self.ship(gh)
        self.assertTrue(done['already'])
        self.assertEqual([c[0] for c in gh.calls], ['GET'])
        self.assertEqual(self.fired, [('o/r', 7, False)])

    def test_a_draft_is_marked_ready_first(self):
        readied = []
        self.ship(FakeGitHub(draft=True), ready=lambda: readied.append(1) or subprocess.CompletedProcess([], 0, '', ''))
        self.assertEqual(readied, [1])
        self.assertIn('Note: the PR was a draft; it is marked ready to merge.', self.said)

    def test_a_refused_merge_says_why_and_fires_nothing(self):
        gh = FakeGitHub()
        gh.merge_answer = (False, 'HTTP 409: Head branch was modified')
        with self.assertRaisesRegex(ship_merge.Refused, 'Head branch was modified. Nothing merged'):
            self.ship(gh)
        self.assertEqual(self.fired, [])

    def test_the_gate_result_reads_as_notes(self):
        def fake(code, out):
            return lambda *a, **k: subprocess.CompletedProcess(a, code, out, '')

        original = ship_merge.run
        try:
            ship_merge.run = fake(0, 'ok')
            self.assertEqual(ship_merge.sdlc_notes('o/r', 7), [])
            ship_merge.run = fake(1, 'o/r#7 may not merge:\n  missing: ticket\n')
            self.assertEqual(ship_merge.sdlc_notes('o/r', 7), ['o/r#7 may not merge:', 'missing: ticket'])
            ship_merge.run = fake(2, 'GitHub could not be read')
            self.assertEqual(ship_merge.sdlc_notes('o/r', 7), ['the SDLC merge gate could not run (GitHub could not be read)'])
        finally:
            ship_merge.run = original


if __name__ == '__main__':
    unittest.main()
