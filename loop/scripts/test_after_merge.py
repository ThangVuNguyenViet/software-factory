import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import after_merge
from on_github import merge_comment


def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], text=True, capture_output=True, check=True).stdout


class AfterMerge(unittest.TestCase):
    def test_finds_the_worktree_of_the_merged_branch_and_skips_main_and_stale_ones(self):
        listing = ('worktree /r\nHEAD a\nbranch refs/heads/main\n\nworktree /old\nHEAD b\nbranch refs/heads/claude/x\nprunable gone\n\n'
                   'worktree /w\nHEAD c\nbranch refs/heads/claude/x\n\nworktree /other\nHEAD d\nbranch refs/heads/claude/y\n')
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
        moved = {'record': {'reviewed': 'a' * 40, 'merged_head': 'b' * 40, 'matches': False}, 'worktree': '/w', 'kept': ['it has uncommitted changes']}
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


if __name__ == '__main__':
    unittest.main()
