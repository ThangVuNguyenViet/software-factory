"""#758 (ADR 0035): GitHub's branch update before the implementor, and one approved merge at a time per repo, oldest first."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import ledger, merge  # noqa: E402

REPO = 'acme/app'
HEAD = 'a' * 40


class BranchUpdate(unittest.TestCase):
    """GitHub's REST answers for PUT /repos/{repo}/pulls/{n}/update-branch: 202 Accepted, or 422 with its message."""

    def setUp(self):
        self.saved = ledger.gh
        self.addCleanup(setattr, ledger, 'gh', self.saved)
        self.calls = []

    def answer(self, err=None):
        def gh(*args):
            self.calls.append(args)
            if err:
                raise ledger.GhError(err)
            return '{"message": "Updating pull request branch.", "url": "https://github.com/acme/app/pull/12"}'
        ledger.gh = gh

    def test_github_accepts_the_update_pinned_to_the_head_read(self):
        self.answer()
        self.assertEqual(merge.update_branch(REPO, 12, HEAD), 'updated')
        self.assertEqual(self.calls, [('api', '-X', 'PUT', f'repos/{REPO}/pulls/12/update-branch', '-f', f'expected_head_sha={HEAD}')])

    def test_a_merge_conflict_is_a_real_overlap(self):
        self.answer('gh: merge conflict between base and head (HTTP 422)')
        self.assertEqual(merge.update_branch(REPO, 12, HEAD), 'conflict')

    def test_any_other_refusal_is_a_failure(self):
        for err in ('gh: expected_head_sha does not match the head of the pull request (HTTP 422)', 'HTTP 502', 'HTTP 403: Resource not accessible'):
            with self.subTest(err=err):
                self.answer(err)
                self.assertEqual(merge.update_branch(REPO, 12, HEAD), 'failed')


if __name__ == '__main__':
    unittest.main()
