"""#516: the readable-format check (dispatcher/fmt.py, ADR 0016), and a task whose title is not readable text still opening its page
(driven through bin/dispatch with the fake gh and orca of tests/test_dispatch_tracer.py). The bad samples reproduce the cards the owner called
"a wall of unreadable text" on item 159 (3-4 Dec 2026, ADR 0016): one 150-250 word paragraph, inline "(1) (2)" lists, ids and
hashes in sentences, a Deep dive line first, a raw <!-- god-review-spec --> title. The item itself lives on the MacBook."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import fmt  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch, issue  # noqa: E402

WALL = ('Deep dive: worker ctx_0fcc2fbc16e7, session 9f3a1c7be2d4. ' + 'The review of the spec found that the dispatcher reads the ledger and ' * 4
        + 'so we need to decide (1) whether the tracer keeps the grill card or (2) whether it moves to the front desk, and the '
        'answer touches /Users/azuraith/orca/workspaces/software-factory/fmt-516/dispatcher/cards.py at commit e616db963192. ' * 3)
GOOD = '''Review of the spec is done and needs your call on the grill card.

- The tracer keeps one card per grill round.
- Two readers disagree on where it is posted.
- The recommendation is the front desk.

Refs: worker ctx_0fcc2fbc16e7, software-factory#529, ~/review-staging/software-factory-pr-529/'''


class Check(unittest.TestCase):
    def reasons(self, text):
        return ' | '.join(fmt.check(text))

    def test_item_159_style_comment_fails_with_every_reason(self):
        got = self.reasons(WALL)
        for want in ('paragraph of', 'inline (1) (2) list', 'outside the last Refs', '"Deep dive"', 'first line'):
            self.assertIn(want, got)
        self.assertIn('raw <!--', self.reasons('<!-- god-review-spec --> Spec review\n\nDone.'))

    def test_well_formed_report_passes_and_refs_may_hold_ids_hashes_and_paths(self):
        self.assertEqual(fmt.check(GOOD), [])

    def test_a_bare_number_in_codes_own_text_is_not_refused(self):
        # sf#642, sf#644: text built from an issue title raised tick errors
        self.assertEqual(fmt.check('Waiting: Retro of recsys#18 (PR #22) found invariants'), [])

    def test_six_bullets_fail_and_five_pass(self):
        five = 'Done.\n\n' + '\n'.join(f'- fact {i}' for i in range(5))
        self.assertEqual(fmt.check(five), [])
        self.assertIn('6 bullets', self.reasons(five + '\n- fact 6'))

    def test_paragraph_limit_is_sixty_words(self):
        self.assertEqual(fmt.check('Done.\n\n' + 'word ' * 60), [])
        self.assertIn('61 words', self.reasons('Done.\n\n' + 'word ' * 61))

    def test_plain_words_and_urls_are_not_ids_or_paths(self):
        self.assertEqual(fmt.check('Merged https://github.com/acme/app/pull/7 and added/removed the face and/or the defaced one.'), [])
        self.assertIn('hash', self.reasons('Merged e616db9 into main.'))

    def test_markdown_bold_and_links_are_allowed(self):
        self.assertEqual(fmt.check('**Merged** the export button.\n\n- see [the PR](https://github.com/acme/app/pull/7)'), [])

    def test_limits_come_from_the_config(self):
        self.assertIn('2 bullets (max 1)', self.reasons_with('Done.\n\n- a\n- b', {'max_bullets': 1}))

    def reasons_with(self, text, limits):
        return ' | '.join(fmt.check(text, fmt.Limits.from_dict(limits)))


class Item159(unittest.TestCase):
    """The real comments on item 159 (3-4 Dec 2026), copied from the owner's Mac: tests/fixtures/item159-comments.json."""
    comments = json.loads((ROOT / 'tests' / 'fixtures' / 'item159-comments.json').read_text())

    def test_every_long_relayed_report_fails(self):
        long = [c for c in self.comments if len(c['text'].split()) > 60]
        self.assertGreaterEqual(len(long), 15)
        for c in long:
            self.assertTrue(fmt.check(c['text']), c['text'][:80])

    def test_the_wall_comments_fail_for_the_reasons_the_owner_named(self):
        reasons = ' | '.join(r for c in self.comments for r in fmt.check(c['text']))
        for want in ('paragraph of', 'inline (1) (2) list', '"Deep dive"', 'outside the last Refs'):
            self.assertIn(want, reasons)

    def test_a_well_formed_report_passes(self):
        self.assertEqual(fmt.check(GOOD), [])


class TitleTicks(Dispatch):
    def test_a_raw_marker_title_ticks_on_and_opens_its_grill_page(self):
        self.seed(issue(title='<!-- god-review-spec --> Spec'))
        self.run_cli('tick')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:4317/', '--session', self.grill_session())
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['gate-open'])      # #647: the title never stops the tick

    def test_a_task_titled_with_a_path_ticks_on_and_opens_its_grill_page(self):
        # #647: #646's title named ~/.orca/bots/god/outbox; a card built from it was refused and the tick raised before the page opened
        self.seed(issue(title=TITLE_646))
        self.run_cli('tick')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:4317/', '--session', self.grill_session())
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['gate-open'])


TITLE_646 = 'The dispatcher still writes gate, stuck and rework cards to ~/.orca/bots/god/outbox that n'


if __name__ == '__main__':
    unittest.main()
