import json
import os
from unittest import mock
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

import after_merge
from on_github import merge_comment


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

    def test_the_comment_says_whether_the_reviewed_commit_merged_and_what_happened_to_the_worktree(self):
        same = {'record': {'reviewed': 'a' * 40, 'merged_head': 'a' * 40, 'matches': True}, 'worktree': '/w', 'removed': True}
        body = merge_comment(7, [], same)
        self.assertIn('the commit you reviewed (`aaaaaaaaa`)', body)
        self.assertIn('worktree is removed: `/w`', body)
        moved = {
            'record': {'reviewed': 'a' * 40, 'merged_head': 'b' * 40, 'matches': False},
            'worktree': '/w',
            'kept': ['it has uncommitted changes'],
        }
        body = merge_comment(7, [], moved)
        self.assertIn('merged unreviewed', body)
        self.assertIn('stays because it has uncommitted changes', body)
        self.assertNotIn('worktree', merge_comment(7, [], None))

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
    """The merge is the owner's verdict: the commit the page showed closes the ticket and the session; any other proposes a revert."""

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
            'propose_revert': self.fake('revert', {'revert': 'https://github.com/o/r/pull/2'}),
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

    def test_an_unseen_head_proposes_a_revert_and_closes_nothing(self):
        done = after_merge.settle('o/r', 7, self.PULL, 'b' * 40, Path('/c'))
        self.assertEqual((done['verdict'], done['revert']), ('unseen', 'https://github.com/o/r/pull/2'))
        self.assertEqual(self.calls, ['revert'])
        body = merge_comment(7, [], {'settled': done})
        self.assertIn('not the reviewed `bbbbbbbbb`', body)
        self.assertIn('Merge it to take them out, or close it to keep them', body)

    def test_a_revert_that_failed_is_tried_again_on_the_next_event(self):
        after_merge.propose_revert = self.fake('revert', {'revert_error': 'push: denied'})
        after_merge.settle('o/r', 7, self.PULL, 'b' * 40, Path('/c'))
        after_merge.settle('o/r', 7, self.PULL, 'b' * 40, Path('/c'))
        self.assertEqual(self.calls, ['revert', 'revert'])

    def test_without_a_review_on_record_nothing_is_closed_or_reverted(self):
        done = after_merge.settle('o/r', 7, self.PULL, None, Path('/c'))
        self.assertEqual((done['verdict'], self.calls), ('unknown', []))
        self.assertIn('No review page is on record', merge_comment(7, [], {'settled': done}))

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

    def test_the_comment_says_what_happened_to_the_ticket_and_the_session(self):
        done = {
            'verdict': 'seen',
            'reviewed': 'a' * 40,
            'merged_head': 'a' * 40,
            'closed': [9],
            'sessions': [{'id': 'software-factory-3', 'how': 'kill', 'ok': True}],
        }
        body = merge_comment(7, [], {'settled': done})
        self.assertIn('the commit you reviewed (`aaaaaaaaa`)', body)
        self.assertIn('Closed #9.', body)
        self.assertIn('AO session `software-factory-3` ended.', body)


class RevertForReal(unittest.TestCase):
    """propose_revert against a local origin: the merge is reverted on a new branch, pushed, and no checkout changes."""

    def test_the_revert_branch_undoes_the_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            origin, checkout = tmp / 'origin.git', tmp / 'checkout'
            env_git = lambda cwd, *a: subprocess.run(
                ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-C', str(cwd), *a], text=True, capture_output=True, check=True
            ).stdout.strip()
            subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(origin)], check=True)
            subprocess.run(['git', 'clone', '-q', str(origin), str(checkout)], check=True, capture_output=True)
            (checkout / 'a.txt').write_text('base\n')
            env_git(checkout, 'add', '.')
            env_git(checkout, 'commit', '-qm', 'base')
            env_git(checkout, 'push', '-q', 'origin', 'HEAD:main')
            env_git(checkout, 'switch', '-qc', 'feature')
            (checkout / 'a.txt').write_text('unseen\n')
            env_git(checkout, 'commit', '-qam', 'unseen change')
            env_git(checkout, 'switch', '-q', 'main')
            env_git(checkout, 'merge', '-q', '--no-ff', '-m', 'Merge PR 7', 'feature')
            env_git(checkout, 'push', '-q', 'origin', 'main')
            merge = env_git(checkout, 'rev-parse', 'HEAD')
            created = []
            saved = after_merge.run

            def run(*command, cwd=None):
                if command[:3] == ('gh', 'pr', 'list'):
                    return subprocess.CompletedProcess(command, 0, '', '')
                if command[:3] == ('gh', 'pr', 'create'):
                    created.append(command)
                    return subprocess.CompletedProcess(command, 0, 'https://github.com/o/r/pull/8\n', '')
                if command[:2] == ('git', '-C') and 'revert' in command:
                    command = ('git', '-c', 'user.name=t', '-c', 'user.email=t@t', *command[1:])
                return saved(*command, cwd=cwd)

            after_merge.run = run
            try:
                pull = {'headRefOid': 'b' * 40, 'mergeCommit': {'oid': merge}, 'baseRefName': 'main'}
                done = after_merge.propose_revert('o/r', 7, pull, 'a' * 40, checkout)
            finally:
                after_merge.run = saved
            self.assertEqual(done, {'revert': 'https://github.com/o/r/pull/8'})
            reverted = subprocess.run(
                ['git', '-C', str(origin), 'show', 'revert/pr-7:a.txt'], text=True, capture_output=True, check=True
            ).stdout
            self.assertEqual(reverted, 'base\n')
            self.assertEqual(env_git(checkout, 'rev-parse', 'HEAD'), merge)
            self.assertEqual(len(env_git(checkout, 'worktree', 'list').splitlines()), 1)
            self.assertIn('--base', created[0])
            self.assertIn('Nothing is reverted until you choose.', created[0][-1])


if __name__ == '__main__':
    unittest.main()
