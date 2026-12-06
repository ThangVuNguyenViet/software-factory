"""#516: the readable-format check (dispatcher/fmt.py, ADR 0016) and the bounce of an unreadable worker report, driven through
bin/dispatch with the fake gh and orca of tests/test_dispatch_tracer.py. The bad samples reproduce the cards the owner called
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

    def test_a_bare_number_names_its_repo(self):
        self.assertTrue(fmt.bare_numbers('Merged #1185 after the fix.'))
        self.assertFalse(fmt.bare_numbers('Merged carehub#1185 after the fix.\nRefs: Braise-Lab/carehub#1185'))
        # code's own text (a card built from an issue title) is never refused for it: sf#642, sf#644 raised tick errors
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

    def test_card_over_orcas_lint_fails_and_a_plain_card_passes(self):
        card = {'title': 'Add the export button', 'context': 'Export the table as CSV.\nStep: grill.',
                'asks': [{'question': 'Start work on "Add the export button"?', 'options': [{'label': 'Go', 'detail': 'start'}], 'recommended': 0}]}
        self.assertEqual(fmt.check_card(card), [])
        long_q = {**card, 'asks': [{**card['asks'][0], 'question': 'x' * 141 + '?'}]}
        self.assertIn('question is 142 characters', ' '.join(fmt.check_card(long_q)))
        self.assertIn('context is 301 characters', ' '.join(fmt.check_card({**card, 'context': 'a ' * 150 + 'b'})))
        wordy = {**card, 'asks': [{**card['asks'][0], 'options': [{'label': 'Go', 'detail': 'word ' * 70}] * 2}]}
        self.assertIn('card of', ' '.join(fmt.check_card(wordy)))
        self.assertIn('raw spec text', ' '.join(fmt.check_card({**card, 'title': '<!-- god-review-spec --> Spec'})))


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

    def test_a_well_formed_card_passes(self):
        self.assertEqual(fmt.check(GOOD), [])


class Bounce(Dispatch):
    def report(self, text, home=None):
        path = self.root / 'report.md'
        path.write_text(text)
        return self.run_cli('report', f'{REPO}#7', '--worker', 'ctx_abc123def456', '--run', 'run_0123456789ab', '--file', str(path), home=home)

    def test_bad_report_is_sent_back_once_with_the_reasons(self):
        self.seed(issue(step='build', labels=['approved:grill']))
        done = self.report(WALL)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([a['action'] for a in self.actions(done)], ['bounce'])
        sends = self.calls('orca', 'orchestration', 'send')
        self.assertEqual(len(sends), 1)
        self.assertIn('dispatch:ctx_abc123def456', sends[0])
        body = Path(sends[0][sends[0].index('--body-file') + 1]).read_text()
        self.assertIn('inline (1) (2) list', body)
        self.assertEqual(list((self.home / 'outbox').glob('*')) if (self.home / 'outbox').exists() else [], [])

        again = self.report(WALL)
        self.assertEqual(again.returncode, 1)
        self.assertEqual([a['action'] for a in self.actions(again)], ['report-unreadable'])
        self.assertEqual(len(self.calls('orca', 'orchestration', 'send')), 1)

    def test_good_report_becomes_a_card_with_the_report_attached_and_no_send(self):
        self.seed(issue(step='build', labels=['approved:grill']))
        done = self.report(GOOD)
        self.assertEqual([a['action'] for a in self.actions(done)], ['relay-report'])
        card = json.loads(next((self.home / 'outbox').glob('*-report.json')).read_text())
        self.assertEqual(card['title'], 'Add the export button')
        self.assertEqual(card['context'], 'Review of the spec is done and needs your call on the grill card.')
        self.assertEqual(card['files'], [str(self.root / 'report.md')])
        self.assertIn('software-factory#529', card['refs'][1])
        self.assertEqual(self.calls('orca'), [])

    def test_a_gate_card_with_a_raw_marker_title_is_refused_before_it_is_written(self):
        self.seed(issue(title='<!-- god-review-spec --> Spec'))
        self.run_cli('tick')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:4317/', '--session', self.grill_session())
        done = self.run_cli('tick')
        acts = self.actions(done)          # the grill thread is up; the card is refused, logged, and the tick goes on (#647)
        self.assertEqual([a for a in acts if a['action'] == 'error'], [])
        refused = [a for a in acts if a['action'] == 'card-refused']
        self.assertIn('raw spec text', ' '.join(refused[0]['reasons']))
        self.assertFalse((self.home / 'outbox').exists() and list((self.home / 'outbox').glob('*.json')))

    def test_a_task_titled_with_a_path_ticks_on_and_opens_its_grill_page(self):
        # #647: #646's title named ~/.orca/bots/god/outbox; the grill card was refused and the tick raised before the page opened
        self.seed(issue(title=TITLE_646))
        self.run_cli('tick')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:4317/', '--session', self.grill_session())
        done = self.run_cli('tick')
        self.assertEqual([a for a in self.actions(done) if a['action'] in ('error', 'card-refused')], [])
        self.assertIn('open-page', done.stderr)


TITLE_646 = 'The dispatcher still writes gate, stuck and rework cards to ~/.orca/bots/god/outbox that n'


class PathInATitle(unittest.TestCase):
    """#647: text the dispatcher does not write (an issue title) goes into a card cleaned: no path, hash or id, within the limits."""

    def task(self, title):
        from types import SimpleNamespace
        return SimpleNamespace(id=f'{REPO}#646', repo=REPO, number=646, title=title, artifacts={'grill-page': 'http://localhost:4317/'},
                               primary=None, session_name=lambda ref: 'software-factory-646-build')

    def lint(self, card, task):
        from dispatcher import cards
        return cards.lint(cards.name_repo(card, task.repo))

    def test_every_card_for_a_title_with_a_path_lints_clean_and_hides_the_path(self):
        from types import SimpleNamespace
        from dispatcher import cards
        task = self.task(TITLE_646)
        built = {g: cards.gate_card(task, g) for g in ('grill', 'prototype', 'merge')}
        built['rework'] = cards.rework_card(task, ('the suite failed',))
        built['stuck'] = cards.stuck_card(task, SimpleNamespace(role='build'), 'brother-vm', 'Trust this folder?')
        for kind, card in built.items():
            with self.subTest(kind=kind):
                self.assertEqual(self.lint(card, task), [])
                self.assertNotIn('~/.orca', json.dumps(card))

    def test_a_long_rework_title_with_a_bare_number_keeps_the_question_within_140(self):
        from dispatcher import cards
        task = self.task('The rework card for #605 ' + 'repeats what each worker said before the task stopped, ' * 2)
        question = cards.name_repo(cards.rework_card(task, ('x',)), task.repo)['asks'][0]['question']
        self.assertLessEqual(len(question), 140, question)


class BareNumberInACard(unittest.TestCase):
    def test_a_bare_number_in_a_task_title_is_named_with_its_repo_not_refused(self):
        # #643: carehub#1190's title said "PR #1185" and the card refused, raising the tick
        import tempfile
        from types import SimpleNamespace
        from dispatcher import cards
        task = SimpleNamespace(id='Braise-Lab/carehub#1190', repo='Braise-Lab/carehub', number=1190,
                               title='Retro carehub#1181: the Must-Fix on PR #1185 was a route open to other tenants', artifacts={})
        card = cards.gate_card(task, 'grill')
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(cards.write(Path(d), task, card))
            text = next(Path(d).glob('*.json')).read_text()
        self.assertIn('carehub#1185', text)
        self.assertNotIn(' #1185', text)


if __name__ == '__main__':
    unittest.main()
