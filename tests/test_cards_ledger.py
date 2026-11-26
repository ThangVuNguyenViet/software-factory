"""One ledger of posted cards (sf#408, retro bug 1): Pane relaunched ended profile-step tabs and reran their command, so one grilling
card went out from several tabs and the person answered round 2 card 1/3 three times. Every card posted through pane/cards.py is kept
in one per-Session ledger (pane/card_dedup.py, keyed by the normalised title and questions): an identical card from another tab while
the first is open posts nothing and waits on the first card's answer (its id is the first one); with a `scope` (a grill round's card)
a card already answered is never posted again and its answer comes back from the ledger. Pane's own approvals ledger is not involved:
a relayed card (a worker's blocked report) is not a `waiting` row there, which is why the guard of #417 alone let it through."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))

import card_dedup
import cards

SESSION = '__orchestration_session_fb307134-b422-4405-9e58-91cc788fc19a__'
CHOICES = [{'label': 'Email it', 'recommended': True}, {'label': 'Skip it'}, {'label': 'Ask later'}]


class Tabs(unittest.TestCase):
    """Each call runs as a tab of one Pane Session; runpane's report and the inbox wait are stubs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        for key in [k for k in os.environ if k.startswith('PANE_')]:
            del os.environ[key]
        os.environ.update({'SF_PANE_LEDGER': str(self.root / 'no-pane-ledger.db'), 'SF_CARD_LOCKS': str(self.root / 'locks'),
                           'PANE_SESSION_DIR': f'/x/sessions/{SESSION}'})  # fmt: skip
        self.posts, self.waits, self.answers = [], [], []
        originals = (cards.runpane_json, cards.wait_for_answer)
        self.addCleanup(lambda: (setattr(cards, 'runpane_json', originals[0]), setattr(cards, 'wait_for_answer', originals[1])))
        cards.runpane_json = self.report
        cards.wait_for_answer = self.wait

    def report(self, *args):
        n = len(self.posts)
        self.posts.append((os.environ.get('PANE_PANEL_ID'), args))
        return {'ok': True, 'sessionIds': [SESSION], 'panelId': os.environ.get('PANE_PANEL_ID'),
                'report': {'reportedAt': f'2026-11-26T19:{39 + n}:04.000Z'}}  # fmt: skip

    def wait(self, session, panel, title, asked_at, item=None):
        self.waits.append({'panel': panel, 'asked_at': asked_at, 'item': item, 'by_tab': os.environ.get('PANE_PANEL_ID')})
        if self.answers:
            return self.answers.pop(0)
        return {'by': cards.PERSON, 'answer': 'Email it'}

    def relay(self, panel, title='Grill round 2, card 1/3: Which fix?', **kw):
        os.environ['PANE_PANEL_ID'] = panel
        return cards.relay(title, status_path=self.root / f'{panel}.json', choices=CHOICES, **kw)

    def test_an_identical_card_from_another_tab_while_the_first_is_open_posts_nothing_and_waits_on_the_first(self):
        class Killed(Exception):
            pass

        def killed(*a, **k):  # tab e38e3733 posted, then Pane relaunched it: its process died with the card still open
            raise Killed

        cards.wait_for_answer = killed
        with self.assertRaises(Killed):
            self.relay('e38e3733')
        cards.wait_for_answer = self.wait
        got = self.relay('1be1e49b')
        self.assertEqual(len(self.posts), 1, 'the second tab posted the card again')
        self.assertEqual(got['answer'], 'Email it')
        self.assertEqual(self.waits[-1]['panel'], 'e38e3733', "the second tab waits on the first card's answer")
        self.assertEqual(self.waits[-1]['asked_at'], '2026-11-26T19:39:04.000Z')

    def test_the_guard_returns_the_first_cards_id_with_no_row_in_panes_ledger(self):
        record = lambda result: {'id': result, 'state': 'open'}  # noqa: E731
        first = card_dedup.once(SESSION, 'Which fix?', CHOICES, post=lambda: 'in-first', record=record, log=lambda _: None)
        second = card_dedup.once(SESSION, '  which FIX? ', CHOICES, post=lambda: 'in-second', record=record, log=lambda _: None)
        self.assertEqual(first, 'in-first')
        self.assertEqual(second['duplicate'], 'in-first')

    def test_a_scoped_card_already_answered_is_never_posted_again_and_its_answer_comes_back(self):
        scope = 'pane-1/round-2/card-1'
        first = self.relay('e38e3733', scope=scope)
        again = self.relay('a73d4218', scope=scope)
        self.assertEqual(len(self.posts), 1, 'an answered round card was posted again')
        self.assertEqual(again, first)

    def test_without_a_scope_an_answered_card_can_be_asked_again(self):
        self.relay('e38e3733')
        self.relay('e38e3733')
        self.assertEqual(len(self.posts), 2)

    def test_another_scope_posts_its_own_card(self):
        self.relay('e38e3733', scope='pane-1/round-2/card-1')
        self.relay('e38e3733', scope='pane-1/round-3/card-1')
        self.assertEqual(len(self.posts), 2)

    def test_a_card_answered_by_someone_else_is_asked_again_not_waited_on_forever(self):
        self.answers = [{'by': 'autopilot', 'answer': 'Skip it'}, {'by': cards.PERSON, 'answer': 'Email it'}]
        got = self.relay('e38e3733')
        self.assertEqual((got['answer'], got['by']), ('Email it', cards.PERSON))
        self.assertEqual(len(self.posts), 2)

    def test_a_closed_card_is_not_resumed_by_the_next_post(self):
        def closed(*a, **k):
            raise cards.Closed('closed')

        cards.wait_for_answer = closed
        with self.assertRaises(cards.Closed):
            self.relay('e38e3733', scope='s')
        cards.wait_for_answer = self.wait
        self.relay('1be1e49b', scope='s')
        self.assertEqual(len(self.posts), 2)

    def test_a_notify_card_answered_for_a_scope_is_not_asked_again(self):
        os.environ.pop('PANE_SESSION_DIR')
        os.environ['PANE_ORCHESTRATION_SESSION_ID'] = SESSION
        asked = []
        original = cards.notify
        cards.notify = lambda *a: asked.append(a) or {'id': 'n-1', 'answer': 'Email it'}
        self.addCleanup(lambda: setattr(cards, 'notify', original))
        args = ['--ui', 'options', '--title', 'Grill round 2, card 1/3: Which fix?', '--choices', json.dumps(CHOICES)]
        first = cards.ask(args, scope='pane-1/round-2/card-1')
        again = cards.ask(args, scope='pane-1/round-2/card-1')
        self.assertEqual(len(asked), 1)
        self.assertEqual(again, first)


if __name__ == '__main__':
    unittest.main()
