"""ao/worker-rules.md tells a worker what to do when AO says its PR has merge conflicts.

AO's daemon sends that message itself when GitHub marks the PR conflicting. These rules are what keep the fix safe: the lease, the gate,
no merge, the new head reported to the owner and a cap on attempts. A rewrite that drops one of them fails here.
"""

import re
import unittest
from pathlib import Path

RULES = Path(__file__).resolve().parent.parent / 'ao' / 'worker-rules.md'


def conflict_section():
    text = RULES.read_text()
    match = re.search(r'^# When AO says your PR has merge conflicts\n(.*?)(?=^# |\Z)', text, re.DOTALL | re.MULTILINE)
    if not match:
        raise AssertionError('ao/worker-rules.md has no merge-conflict section')
    return match.group(1)


class ConflictRules(unittest.TestCase):
    def test_quotes_the_message_ao_sends(self):
        # The daemon's text (lifecycle/reactions.go): "There are merge conflicts on PR #N ... Rebase onto the base branch and resolve them."
        self.assertIn('There are merge conflicts on PR', conflict_section())

    def test_pushes_only_with_a_lease_pinned_to_the_old_head(self):
        section = conflict_section()
        self.assertIn('--force-with-lease=<branch>:<old-head-sha>', section)
        self.assertIn('Never use plain `--force`', section)

    def test_gate_runs_before_the_push(self):
        section = conflict_section()
        self.assertLess(section.index('bin/ship gate'), section.index('--force-with-lease'))

    def test_never_merges(self):
        self.assertIn('Never merge', conflict_section())

    def test_reports_the_new_head_to_the_owner(self):
        section = conflict_section()
        self.assertIn('old and new SHAs', section)
        self.assertIn('no longer counts', section)

    def test_caps_attempts_and_asks_for_input(self):
        section = conflict_section()
        self.assertIn('Two attempts per conflict', section)
        self.assertIn('ao report --needs-input', section)


class ReviewPageRules(unittest.TestCase):
    """A review page without the Merge link for its head (PR #82) came from a hand-written page and the old deepseek-stack copy of ship."""

    def test_names_the_repo_ship_and_never_the_old_copy_as_the_one_to_use(self):
        text = RULES.read_text()
        self.assertIn("Use software-factory's `bin/ship`", text)
        self.assertIn('bin/ship-local --pr <N> --page <page.html>', text)
        self.assertIn('makes no GitHub call', text)
        self.assertIn('never `~/Workspace/deepseek-stack/bin/ship`', text)

    def test_ship_local_posts_the_page_before_and_after_the_gate(self):
        text = RULES.read_text()
        self.assertIn('posts the page with the local Merge link for that head to this thread while the gate waits', text)
        self.assertIn('posts the page again with the result', text)
        self.assertIn('ship/publish.mjs', text)
        self.assertIn('--pr <N>', text)


if __name__ == '__main__':
    unittest.main()
