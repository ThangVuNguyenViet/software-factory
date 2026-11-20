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

    def test_the_gate_comes_before_the_push(self):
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
        self.assertIn('bin/ship --pr <N> --page <page.html>', text)
        self.assertIn('the one ship command', text)
        self.assertIn('makes no GitHub call', text)
        self.assertIn('never `~/Workspace/deepseek-stack/bin/ship`', text)

    def test_ship_local_posts_the_page_before_and_after_the_gate(self):
        text = RULES.read_text()
        self.assertIn('posts the page with the local Merge link for that head to this thread while the gate waits', text)
        self.assertIn('posts the page again with the result', text)
        self.assertIn('ship/publish.mjs', text)
        self.assertIn('--pr <N>', text)


class NarrationRule(unittest.TestCase):
    """pi workers wrote about 964 output tokens per call against 357 under Claude Code (owner, 2026-11-13). AO's own prompt says to
    narrate before each call and cannot be changed; this rule narrows it for turns nobody is watching."""

    SENTENCE = 'When nobody is watching (no owner message this turn), narrate once per batch of related tool calls, not before each call.'

    def test_the_rule_is_in_the_first_section_word_for_word(self):
        first = RULES.read_text().split('\n# ', 1)[0]
        self.assertIn(f'- {self.SENTENCE}\n', first)


class NoCloudRule(unittest.TestCase):
    """Owner, 2026-11-13 (item 14): review pages, artifacts, buttons and checks all run on this Mac."""

    SENTENCE = (
        'In Orchestrator, nothing goes through the cloud: no hosted artifact, no CDN, no hosted CI dependency; '
        'the review page and its Merge button are local. A session publishes the page through the publisher '
        "ship.json's `review.publisher` names (SHIP_PUBLISHER wins); the adapters live in `ship/publishers/`."
    )

    def test_the_rule_is_in_the_first_section_word_for_word(self):
        first = RULES.read_text().split('\n# ', 1)[0]
        self.assertIn(f'- {self.SENTENCE}\n', first)


class HostedCiRule(unittest.TestCase):
    """Owner, 2026-11-13, stated many times: the workflow must not depend on GitHub Actions, and a billing block is never a blocker."""

    SENTENCE = (
        'Hosted CI is optional and the local gate is the truth: a GitHub Actions job refused for billing or never started is CI not '
        'run, never a blocker; no status line or report calls it one.'
    )

    def test_the_rule_is_in_the_first_section_word_for_word(self):
        first = RULES.read_text().split('\n# ', 1)[0]
        self.assertIn(f'- {self.SENTENCE}\n', first)

    def test_the_owner_rule_table_names_the_gate_that_enforces_it(self):
        row = next(line for line in (RULES.parent / 'owner-rules.md').read_text().splitlines() if line.startswith('| W11 '))
        self.assertIn('worker-gate.mjs', row)


if __name__ == '__main__':
    unittest.main()
