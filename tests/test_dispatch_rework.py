"""#559: a task stops after max_rework returns to a step, with one ask page (#646: no card); the owner's Send back resets the count."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import askpage, ledger, steps  # noqa: E402
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_frontdesk import ORCA_WITH_ITEMS  # noqa: E402
from test_dispatch_tracer import REPO  # noqa: E402


def fail(n, why=None):
    return {'body': f'dispatch: verify -> build: verify failed: {why or f"check {n} broke"}', 'url': f'https://x/issues/7#issuecomment-{200 + n}'}


def note(body):
    return {'body': body, 'url': 'https://x/issues/7#issuecomment-300'}


class Rework(unittest.TestCase):
    config = steps.load_config()

    def count(self, *extra):
        return len(ledger.returns_of(list(extra), self.config))

    def test_failed_verifies_and_send_backs_count(self):
        self.assertEqual(self.count(fail(1), note('Owner answered "Send back":\n\n> fix the label'), note('Owner answered "Hold".')), 2)

    def test_a_forward_move_is_not_a_return(self):
        self.assertEqual(self.count(note('dispatch: build -> verify: build done')), 0)

    def test_the_reset_starts_the_count_again(self):
        self.assertEqual(self.count(fail(1), fail(2), note(ledger.RESET), fail(3)), 1)

    def test_default_and_configured_cap(self):
        self.assertEqual(self.config.max_rework, 3)
        with self.assertRaises(steps.ConfigError):
            steps.parse({'steps': [{'name': 'a', 'kind': 'owner-gate', 'gate': 'grill', 'next': 'done'}], 'max_rework': 0})


class Stop(__import__('test_dispatch_tracer').Dispatch):
    def setUp(self):
        super().setUp()
        (self.bin / 'orca').write_text(ORCA_WITH_ITEMS)

    def seed_build(self, fails, extra=(), labels=()):
        ref = {**worker('build', 'build'), 'sent': ['build']}
        self.seed(issue(step='build', labels=['approved:grill', *labels], comments=[block([ref], {'pr': '12'}), *[fail(n) for n in range(fails)], *extra]),
                  prs={'12': pr()})

    def stopped_ask(self):
        asks = [a for a in askpage.all_asks(self.home) if a['kind'] == 'stopped']
        self.assertEqual(len(asks), 1)
        return asks[0]

    def answer(self, label):
        """The owner's Send on the stopped task's page at localhost:8765/ask/<id>/: the page server saves it in the ask's session and
        runs the dispatcher's `page-event` on that session."""
        from dispatcher import askgrill
        ask = self.stopped_ask()
        session = askgrill.create(self.home, ask)
        letter = chr(65 + [o['label'] for o in ask['options']].index(label))
        send = {'seq': 1, 'type': 'send', 'actions': [{'type': 'answer', 'q': 'q1', 'kind': 'option', 'option': letter}]}
        (session / 'events.jsonl').write_text(json.dumps(send) + '\n')
        done = self.run_cli('page-event', str(session))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_three_failed_reviews_stop_with_one_ask_page_and_no_fourth_worker(self):
        self.seed_build(3)
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['stop'])
        self.assertIn('needs:owner', self.labels())
        self.assertEqual(self.starts(), [])
        ask = self.stopped_ask()
        self.assertEqual([o['label'] for o in ask['options']], ['Send back', 'Hold', 'Close'])
        for n in range(3):
            self.assertIn(f'check {n} broke', ask['context'])
        self.assertFalse((self.home / 'outbox').exists())
        again = self.actions(self.run_cli('tick'))
        self.assertEqual([a['action'] for a in again], ['wait'])
        self.assertEqual(self.starts(), [])

    def test_two_failed_reviews_keep_going(self):
        self.seed_build(2)
        self.assertNotIn('stop', [a['action'] for a in self.actions(self.run_cli('tick'))])
        self.assertNotIn('needs:owner', self.labels())

    def test_verify_failed_moves_back_to_build_and_the_third_stops(self):
        ref = worker('verifier', 'verify', done=True)
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([ref], {'pr': '12'}), fail(1), fail(2)]), prs={'12': pr()})
        done = self.run_cli('verify-failed', f'{REPO}#7', '--why', 'the export drops the header row')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.labels(), {'step:build', 'approved:grill'})
        self.assertEqual([a['action'] for a in self.actions(self.run_cli('tick'))], ['stop'])

    def test_send_back_on_the_page_resets_and_the_worker_is_told_again(self):
        self.seed_build(3)
        self.run_cli('tick')
        self.answer('Send back')
        self.assertNotIn('needs:owner', self.labels())
        self.run_cli('tick')        # sf#807: the page records and wakes the loop; the loop's tick tells the worker
        self.assertEqual(self.starts(), [])
        self.assertTrue(self.calls('orca', 'orchestration', 'send'))         # the build worker is resumed with the task again
        self.assertEqual(len(ledger.returns_of(self.db()['issues'][0]['comments'], steps.load_config(self.config))), 0)

    def test_close_on_the_page_closes_the_issue(self):
        self.seed_build(3)
        self.run_cli('tick')
        self.answer('Close')
        self.assertTrue(self.db()['issues'][0].get('closed'))


if __name__ == '__main__':
    unittest.main()
