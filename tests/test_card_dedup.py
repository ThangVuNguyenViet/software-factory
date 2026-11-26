"""One card per question per Session (owner, 2026-11-26: two panels posted the identical Carehub grill card 160 s apart).
pane/card_dedup.py keys a card by its normalised title and questions, reads Pane's open cards from its approvals ledger (any panel,
any process), and holds a per-Session lock around check-then-post. A fake ledger (a SQLite file in Pane's schema) stands in for Pane."""

import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))

import card_dedup
import cards

CAREHUB = '__orchestration_session_79e4d422-03f9-41a1-a645-7ffa2ec2108f__'
BARON = '__orchestration_session_464027ee-a1e5-40f0-92f2-97bc84f4c7c0__'
CHOICES = [{'label': 'Email it', 'recommended': True}, {'label': 'Skip it'}, {'label': 'Ask later'}]


class Ledger:
    """Pane's approvals table, cut to the columns the guard reads; post() is what notify does."""

    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE approvals (id TEXT PRIMARY KEY, connected_id TEXT, state TEXT, item_json TEXT, created_at INTEGER)')

    def post(self, session, title, choices=None, questions=None):
        ident = f'in-{time.time_ns()}'
        item = {'id': ident, 'title': title, **({'questions': questions} if questions else {'choices': choices})}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO approvals VALUES (?, ?, ?, ?, ?)', (ident, session, 'waiting', json.dumps(item), 0))
        return ident

    def close(self, ident, state='answered'):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE approvals SET state = ? WHERE id = ?', (state, ident))

    def count(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute("SELECT count(*) FROM approvals WHERE state = 'waiting'").fetchone()[0]


class Guard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = Ledger(Path(self.tmp.name) / 'sessions.db')
        self.env = {'SF_PANE_LEDGER': str(self.ledger.path), 'SF_CARD_LOCKS': str(Path(self.tmp.name) / 'locks')}
        self.logged = []

    def post(self, session, title, choices=CHOICES, questions=None, delay=0.0):
        def posting():
            time.sleep(delay)
            return self.ledger.post(session, title, choices, questions)

        return card_dedup.once(session, title, choices=choices, questions=questions, post=posting, env=self.env, log=self.logged.append)

    def test_the_second_identical_post_is_a_no_op_returning_the_first_cards_id(self):
        first = self.post(CAREHUB, 'Grill round 2: when does a Staff question enter the email?')
        second = self.post(CAREHUB, '  grill round 2:  When does a Staff question enter the email? ')
        self.assertEqual(second, {'duplicate': first})
        self.assertEqual(self.ledger.count(), 1)
        self.assertIn(f'duplicate of {first}', self.logged[-1])

    def test_a_different_question_or_answer_label_posts(self):
        self.post(CAREHUB, 'Which fix?')
        self.post(CAREHUB, 'Which fix, again?')
        self.post(CAREHUB, 'Which fix?', choices=[*CHOICES[:2], {'label': 'Ask next week'}])
        qs = [{'title': 'A?', 'choices': CHOICES}, {'title': 'B?', 'choices': CHOICES}]
        self.post(CAREHUB, 'Two questions', questions=qs)
        self.post(CAREHUB, 'Two questions', questions=[qs[0], {'title': 'C?', 'choices': CHOICES}])
        self.assertEqual(self.ledger.count(), 5)

    def test_the_same_card_in_another_session_posts(self):
        self.post(CAREHUB, 'Which fix?')
        self.post(BARON, 'Which fix?')
        self.assertEqual(self.ledger.count(), 2)

    def test_once_the_first_card_is_closed_or_answered_posting_again_works(self):
        first = self.post(CAREHUB, 'Which fix?')
        self.ledger.close(first, 'answered')
        second = self.post(CAREHUB, 'Which fix?')
        self.assertNotEqual(second, {'duplicate': first})
        self.ledger.close(second, 'expired')
        self.post(CAREHUB, 'Which fix?')
        self.assertEqual(self.ledger.count(), 1)

    def test_two_concurrent_posts_make_one_card(self):
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.post(CAREHUB, 'Which fix?', delay=0.2))) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.ledger.count(), 1)
        self.assertEqual(sum(1 for r in results if isinstance(r, dict) and 'duplicate' in r), 1)

    def test_no_session_or_no_ledger_never_blocks_a_card(self):
        self.assertEqual(self.post(None, 'Which fix?')[:3], 'in-')
        env = {**self.env, 'SF_PANE_LEDGER': str(Path(self.tmp.name) / 'missing.db')}
        found = card_dedup.once(CAREHUB, 'X', choices=CHOICES, post=lambda: 'posted', env=env, log=self.logged.append)
        self.assertEqual(found, 'posted')


class ThroughCards(unittest.TestCase):
    """cards.ask (notify) and cards.relay (a Session worker's blocked report) go through the guard: a duplicate is not posted and
    the caller is told which open card already asks it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = Ledger(Path(self.tmp.name) / 'sessions.db')
        self.saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.saved)))
        for key in [k for k in os.environ if k.startswith('PANE_')]:
            del os.environ[key]
        os.environ.update({'SF_PANE_LEDGER': str(self.ledger.path), 'SF_CARD_LOCKS': str(Path(self.tmp.name) / 'locks')})
        self.calls = []
        original = cards.notify
        cards.notify = lambda *a: self.calls.append(a) or {'answer': 'Email it'}
        self.addCleanup(lambda: setattr(cards, 'notify', original))

    def test_ask_in_a_session_posts_nothing_when_that_session_has_the_card_open(self):
        os.environ['PANE_ORCHESTRATION_SESSION_ID'] = CAREHUB
        first = self.ledger.post(CAREHUB, 'Which fix?', CHOICES)
        args = ['--ui', 'options', '--title', 'Which fix?', '--choices', json.dumps(CHOICES)]
        with self.assertRaises(cards.Duplicate) as raised:
            cards.ask(args)
        self.assertEqual(raised.exception.card, first)
        self.assertEqual(self.calls, [])
        self.ledger.close(first)
        self.assertEqual(cards.ask(args), {'answer': 'Email it'})

    def relay_stubs(self):
        posts, waits = [], []
        originals = (cards.runpane_json, cards.wait_for_answer)
        cards.runpane_json = lambda *a: posts.append(a) or {'sessionIds': [CAREHUB], 'panelId': 'p1', 'report': {'reportedAt': 't'}}
        cards.wait_for_answer = lambda *a: waits.append(a) or {'by': cards.PERSON, 'answer': 'Email it'}
        self.addCleanup(lambda: (setattr(cards, 'runpane_json', originals[0]), setattr(cards, 'wait_for_answer', originals[1])))
        os.environ['PANE_SESSION_DIR'] = f'/x/sessions/{CAREHUB}'
        return posts, waits

    def test_relay_posts_nothing_when_the_session_has_the_card_open(self):
        posts, _ = self.relay_stubs()
        first = self.ledger.post(CAREHUB, 'Which fix?', CHOICES)
        status = Path(self.tmp.name) / 'status.json'
        with self.assertRaises(cards.Duplicate) as raised:
            cards.relay('Which fix?', status_path=status, choices=CHOICES)
        self.assertEqual(raised.exception.card, first)
        self.assertEqual(posts, [])

    def test_relay_resuming_its_own_open_card_waits_and_never_posts_again(self):
        posts, waits = self.relay_stubs()
        first = self.ledger.post(CAREHUB, 'Which fix?', CHOICES)
        recorded = []
        resume = {'session': CAREHUB, 'panel': 'p1', 'asked_at': 't', 'item': first}
        status = Path(self.tmp.name) / 'status.json'
        got = cards.relay('Which fix?', status_path=status, choices=CHOICES, resume=resume, on_posted=recorded.append)
        self.assertEqual(got['answer'], 'Email it')
        self.assertEqual(posts, [])
        self.assertEqual(recorded, [])
        self.assertEqual(waits[0][-1], first)

    def test_relay_hands_each_post_to_on_posted(self):
        posts, _ = self.relay_stubs()
        recorded = []
        cards.relay('Which fix?', status_path=Path(self.tmp.name) / 's.json', choices=CHOICES, on_posted=recorded.append)
        self.assertEqual(len(posts), 1)
        self.assertEqual(recorded, [{'session': CAREHUB, 'panel': 'p1', 'asked_at': 't'}])

    def test_the_session_of_a_card_is_its_caller_or_the_one_it_names(self):
        self.assertEqual(card_dedup.session_of({'PANE_ORCHESTRATION_SESSION_ID': CAREHUB}), CAREHUB)
        self.assertEqual(card_dedup.session_of({'PANE_SESSION_DIR': f'/x/sessions/{BARON}'}), BARON)
        self.assertEqual(card_dedup.session_of({}, ['--about-session', BARON]), BARON)
        self.assertIsNone(card_dedup.session_of({}))


if __name__ == '__main__':
    unittest.main()
