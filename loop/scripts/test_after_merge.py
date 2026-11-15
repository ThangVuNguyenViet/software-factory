import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

import after_merge
from after_merge import merge_lines


def notes(outcome):
    """The after-merge notes as the merge event prints them and records them in the ledger (nothing goes to GitHub)."""
    return '\n'.join(merge_lines(outcome))


def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], text=True, capture_output=True, check=True).stdout


class AfterMerge(unittest.TestCase):
    def test_finds_the_worktree_of_the_merged_branch_and_skips_main_and_stale_ones(self):
        listing = (
            'worktree /r\nHEAD a\nbranch refs/heads/main\n\nworktree /old\nHEAD b\nbranch refs/heads/claude/x\nprunable gone\n\n'
            'worktree /w\nHEAD c\nbranch refs/heads/claude/x\n\nworktree /other\nHEAD d\nbranch refs/heads/claude/y\n'
        )
        self.assertEqual(after_merge.find_worktree(listing, 'claude/x'), '/w')
        self.assertIsNone(after_merge.find_worktree(listing, 'main'))
        self.assertIsNone(after_merge.find_worktree(listing, 'claude/z'))

    def test_a_worktree_stays_while_anything_in_it_would_be_lost(self):
        self.assertEqual(after_merge.reasons_to_keep(False, False, [], False, False), [])
        kept = after_merge.reasons_to_keep(True, True, [12], True, True)
        self.assertEqual(len(kept), 5)
        self.assertIn('its branch still has open PR 12', kept)

    def test_the_review_folder_is_the_one_prepare_makes(self):
        self.assertEqual(after_merge.report_folder('/w', 'claude/ship-run-530'), Path('/w/plans/reports/ship-claude-ship-run-530'))

    def test_the_merge_is_recorded_beside_the_review_and_kept_in_the_main_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, 'wt/plans/reports/ship-claude-x')
            folder.mkdir(parents=True)
            (folder / 'request.json').write_text(json.dumps({'commit': 'a' * 40}))
            keep = Path(tmp, 'main/plans/reports')
            keep.mkdir(parents=True)
            seen = after_merge.record(folder, {'headRefOid': 'b' * 40, 'mergeCommit': {'oid': 'c' * 40}}, keep)
            self.assertFalse(seen['matches'])
            self.assertEqual(json.loads((folder / 'merged.json').read_text())['reviewed'], 'a' * 40)
            self.assertTrue((keep / 'ship-claude-x/merged.json').exists())

    def test_a_branch_without_a_review_records_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(after_merge.record(Path(tmp), {}, Path(tmp)), {'reviewed': None})

    def test_the_notes_say_whether_the_reviewed_commit_merged_and_what_happened_to_the_worktree(self):
        same = {'record': {'reviewed': 'a' * 40, 'merged_head': 'a' * 40, 'matches': True}, 'worktree': '/w', 'removed': True}
        body = notes(same)
        self.assertIn('the commit you reviewed (`aaaaaaaaa`)', body)
        self.assertIn('worktree is removed: `/w`', body)
        moved = {
            'record': {'reviewed': 'a' * 40, 'merged_head': 'b' * 40, 'matches': False},
            'worktree': '/w',
            'kept': ['it has uncommitted changes'],
        }
        body = notes(moved)
        self.assertIn('merged unreviewed', body)
        self.assertIn('stays because it has uncommitted changes', body)
        self.assertNotIn('worktree', notes(None))

    def test_the_checkout_of_a_repository_is_this_one_or_a_sibling_named_after_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = str(Path(tmp).resolve())  # git answers with the real path; macOS's temp folder is a symlink
            for name, url in (('hackathon', 'git@github.com:O/hackathon.git'), ('paino', 'https://github.com/B/paino.git')):
                Path(tmp, name).mkdir()
                git(Path(tmp, name), 'init', '-q')
                git(Path(tmp, name), 'remote', 'add', 'origin', url)
            root = Path(tmp, 'hackathon')
            self.assertEqual(after_merge.checkout_for('O/hackathon', root), root)
            self.assertEqual(after_merge.checkout_for('B/paino', root), Path(tmp, 'paino'))
            self.assertIsNone(after_merge.checkout_for('B/nestle-vn', root))


class Settle(unittest.TestCase):
    """The merge is the owner's verdict: the commit the page showed closes the ticket and the session; any other gets a note; nothing is ever reverted. revert."""

    PULL: ClassVar[dict] = {
        'headRefName': 'ao/x/root',
        'headRefOid': 'a' * 40,
        'mergeCommit': {'oid': 'm' * 40},
        'baseRefName': 'main',
        'closingIssuesReferences': [{'number': 9}],
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger_dir = Path(self.tmp.name) / 'ledger'
        self.env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': str(self.ledger_dir)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.calls = []
        patches = {
            'settle_seen': self.fake('seen', {'closed': [9]}),
        }
        self.saved = {name: getattr(after_merge, name) for name in patches}
        for name, value in patches.items():
            setattr(after_merge, name, value)

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(after_merge, name, value)
        self.tmp.cleanup()

    def fake(self, name, result):
        def call(*args):
            self.calls.append(name)
            return result

        return call

    def test_the_verdict_is_seen_unseen_or_unknown(self):
        self.assertEqual(after_merge.verdict('a', 'a'), 'seen')
        self.assertEqual(after_merge.verdict('b', 'a'), 'unseen')
        self.assertEqual(after_merge.verdict('b', None), 'unknown')

    def test_the_reviewed_commit_closes_the_ticket_and_settles_once(self):
        first = after_merge.settle('o/r', 7, self.PULL, 'a' * 40, Path('/c'))
        self.assertEqual((first['verdict'], first['closed']), ('seen', [9]))
        again = after_merge.settle('o/r', 7, self.PULL, 'a' * 40, Path('/c'))
        self.assertTrue(again['already'])
        self.assertEqual(self.calls, ['seen'])

    def test_an_unseen_head_gets_a_note_naming_both_commits_and_nothing_else(self):
        done = after_merge.settle('o/r', 7, self.PULL, 'b' * 40, Path('/c'))
        self.assertEqual(done['verdict'], 'unseen')
        self.assertEqual(done['note'], f'The review page showed `{"b" * 40}`; the merged head is `{"a" * 40}`.')
        self.assertEqual(self.calls, [])
        self.assertNotIn('revert', json.dumps(done).lower())
        self.assertTrue(after_merge.settle('o/r', 7, self.PULL, 'b' * 40, Path('/c'))['already'])  # one note per merge

    def test_without_a_review_on_record_nothing_is_closed_or_reverted(self):
        done = after_merge.settle('o/r', 7, self.PULL, None, Path('/c'))
        self.assertEqual((done['verdict'], self.calls), ('unknown', []))
        self.assertIn('No review page is on record', notes({'settled': done}))

    def test_a_dry_run_acts_on_nothing(self):
        self.assertTrue(after_merge.settle('o/r', 7, self.PULL, 'b' * 40, Path('/c'), dry=True)['dry'])
        self.assertEqual(self.calls, [])
        self.assertFalse(self.ledger_dir.exists())


class CloseOut(unittest.TestCase):
    def test_only_the_sessions_on_the_merged_branch_are_touched(self):
        sessions = [
            {'id': 's1', 'branch': 'ao/x/root'},
            {'id': 's2', 'branch': 'ao/y/root'},
            {'id': 's3', 'branch': 'ao/x/root', 'isTerminated': True},
        ]
        self.assertEqual([s['id'] for s in after_merge.owning_sessions(sessions, 'ao/x/root')], ['s1'])

    def test_an_idle_session_with_no_other_pr_is_killed_any_other_is_told(self):
        self.assertEqual(after_merge.close_out({'activity': 'idle', 'prs': [{'number': 7}]}, 7), 'kill')
        self.assertEqual(after_merge.close_out({'activity': 'active', 'prs': [{'number': 7}]}, 7), 'tell')
        self.assertEqual(after_merge.close_out({'activity': 'waiting_input', 'prs': []}, 7), 'tell')
        self.assertEqual(after_merge.close_out({'activity': 'idle', 'prs': [{'number': 7}, {'number': 8}]}, 7), 'tell')

    def test_the_notes_say_what_happened_to_the_ticket_and_the_session(self):
        done = {
            'verdict': 'seen',
            'reviewed': 'a' * 40,
            'merged_head': 'a' * 40,
            'closed': [9],
            'sessions': [{'id': 'software-factory-3', 'how': 'kill', 'ok': True}],
        }
        body = notes({'settled': done})
        self.assertIn('the commit you reviewed (`aaaaaaaaa`)', body)
        self.assertIn('Closed #9.', body)
        self.assertIn('AO session `software-factory-3` ended.', body)


class SharedRules(unittest.TestCase):
    """A software-factory merge brings every factory project's inline rules up to main (option A, owner 2026-11-13); other repos do not."""

    def setUp(self):
        self.ran = []
        self.saved = after_merge.run

        def fake_run(*command, cwd=None):
            if command[:2] == ('git', '-C'):
                return self.saved(*command, cwd=cwd)
            self.ran.append(command)
            return subprocess.CompletedProcess(command, 0, '## hackathon\n= config: the shared rules match\n', '')

        after_merge.run = fake_run
        self.addCleanup(setattr, after_merge, 'run', self.saved)
        self.slug = after_merge.repo_slug(after_merge.ROOT)

    def test_a_software_factory_merge_runs_sync_rules(self):
        outcome = after_merge.settle_claimed(self.slug, 7, 'b' * 40, 'a' * 40, 'm' * 40, pull={'headRefOid': 'b' * 40})
        self.assertEqual(
            [c[1:] for c in self.ran],
            [(str(after_merge.ROOT / 'bin' / 'loop'), 'factory-setup', '--sync-rules'), (str(after_merge.ROOT / 'bin' / 'sdlc'), 'sync', 'pull')],
        )
        self.assertTrue(outcome['rules_synced']['ok'])
        self.assertTrue(any(line.startswith('SDLC: ') for line in outcome['rules_synced']['lines']))

    def test_a_merge_in_another_repository_does_not(self):
        outcome = after_merge.settle_claimed('acme/app', 7, 'b' * 40, 'a' * 40, 'm' * 40, pull={'headRefOid': 'b' * 40})
        self.assertEqual(self.ran, [])
        self.assertNotIn('rules_synced', outcome)


if __name__ == '__main__':
    unittest.main()
