"""#518: the front desk through bin/dispatch with fake gh and orca: worker mail reaches `dispatch event` with no model, an outbox card
becomes an item with its options, and the owner's quick reply becomes approved:<gate>."""
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.test_dispatch_tracer import FAKE_ORCA, REPO, Dispatch, issue  # noqa: E402

BOT_ITEMS = '''elif cmd == ['bot', 'item'] and args[2] == 'add':
    o['items'] = o.get('items', 0) + 1
    save()
    print(json.dumps({'ok': True, 'number': o['items']}))
elif cmd == ['bot', 'item']:
    save()
    print('Posted. Tip: ' + o['tip'] if o.get('tip') else 'Posted.')
else:
    save()
    sys.stderr.write('fake orca: unhandled'''
ORCA_WITH_ITEMS = FAKE_ORCA.replace("else:\n    save()\n    sys.stderr.write('fake orca: unhandled", BOT_ITEMS)


def mail(kind='worker_done', ctx='ctx_abc123def456', body='Done. PR opened.\n\nRefs: PR #12'):
    return f'──── From: worker ({kind}) ────\nDispatch {ctx}\n{body}\n'


class FrontDesk(Dispatch):
    def setUp(self):
        super().setUp()
        (self.bin / 'orca').write_text(ORCA_WITH_ITEMS)
        os.environ['DISPATCH_POST_CARDS'] = '1'      # these tests cover the card path itself; by default no card is posted (#605)
        self.addCleanup(os.environ.pop, 'DISPATCH_POST_CARDS', None)

    def run_stdin(self, text, *args):
        import os, subprocess
        env = {**os.environ, 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file), 'FAKE_CALLER': 'chat-1',
               'GOD_STATE_DIR': str(self.root / 'godstate'), 'DISPATCH_SHIP': str(self.bin / 'ship'),
               'GOD_SPAWN_GATE': str(self.root / 'gate.sh'), 'HOLD_TARGETS': ''}
        return subprocess.run([sys.executable, str(ROOT / 'bin' / 'dispatch'), '--config', str(self.config), '--state', str(self.home),
                               'event', *args], input=text, capture_output=True, text=True, env=env, check=False)

    def started(self):
        self.seed(issue())
        self.run_cli('tick')

    def started_with_confirm_card(self):
        """A task at a gate whose card carries one confirm ask (the review page's Merge card has the same shape)."""
        from dispatcher import cards
        self.started()
        (self.home / 'outbox').mkdir(parents=True, exist_ok=True)
        card = {'task': f'{REPO}#7', 'title': 'Add the export button', 'gate': 'grill', 'context': 'Add the export button\nStep: grill.',
                'asks': [{'question': 'Start work on "Add the export button"?', 'recommended': 0,
                          'options': [{'label': 'Go', 'detail': 'start'}, {'label': 'Change', 'detail': 'say what'},
                                      {'label': 'Hold', 'detail': 'not now'}]}], 'files': [], 'refs': []}
        cards.write(self.home / 'outbox', type('T', (), {'repo': REPO, 'number': 7})(), card)

    def test_the_grill_ready_card_is_one_needs_you_item_with_the_link_and_no_ask(self):
        self.started()
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:4317/?t=x', '--session', self.grill_session())
        self.run_cli('tick')
        done = self.run_cli('post-cards')
        self.assertEqual(done.returncode, 0, done.stderr)
        sets = self.calls('orca', 'bot', 'item', 'set')
        self.assertEqual(len(sets), 1)
        call = sets[0]
        self.assertEqual(call[call.index('--status') + 1], 'needs-you')
        self.assertIn('Grill ready: Add the export button', call[call.index('--comment') + 1])
        self.assertIn('http://localhost:4317/?t=x', call[call.index('--comment') + 1])
        self.assertNotIn('--ask', call)
        self.assertEqual(self.run_cli('post-cards').stdout, '')

    def test_worker_done_mail_records_the_role_and_ticks_without_a_model(self):
        self.started()
        done = self.run_stdin(mail())
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = self.actions(done)
        self.assertEqual(acts[0]['action'], 'worker-done')
        self.assertTrue(acts[0]['handled'])
        block = [c['body'] for c in self.db()['issues'][0]['comments'] if 'ctx_abc123def456' in c['body']][-1]
        self.assertIn('"pr": "12"', block)
        self.assertIn('"done": true', block)

    def test_an_ask_mail_is_not_handled_so_gods_chat_sees_it(self):
        self.started()
        done = self.run_stdin(mail('ask', body='Which table?'))
        self.assertEqual(self.actions(done), [{'action': 'event', 'type': 'ask', 'handled': False}])

    def test_worker_done_from_an_unknown_worker_is_not_handled(self):
        self.started()
        done = self.run_stdin(mail(ctx='ctx_ffffffffffff'))
        self.assertFalse(self.actions(done)[0]['handled'])

    def test_a_nudge_ticks_and_is_handled(self):
        self.started()
        done = self.run_stdin('Orca nudge: 1 worker idle')
        self.assertTrue(self.actions(done)[0]['handled'])

    def test_a_card_becomes_one_item_with_its_options_and_is_posted_once(self):
        self.started_with_confirm_card()
        first = self.run_cli('post-cards')
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(self.calls('orca', 'bot', 'item', 'add')[0][-3:-1], ['--title', 'Add the export button'])
        sets = self.calls('orca', 'bot', 'item', 'set')
        self.assertEqual(len(sets), 1)
        call = sets[0]
        self.assertEqual(call[call.index('--status') + 1], 'needs-you')
        self.assertTrue(call[call.index('--ask') + 1].endswith('?'))
        self.assertEqual(call.count('--option'), 3)
        self.assertEqual(call[call.index('--recommended') + 1], '1')
        self.assertEqual(self.run_cli('post-cards').stdout, '')           # unchanged card: not posted twice
        self.assertEqual(len(self.calls('orca', 'bot', 'item', 'set')), 1)

    def test_a_report_card_is_a_comment_with_the_file(self):
        self.started()
        report = self.root / 'r.md'
        report.write_text(f'Build finished and tests pass.\n- one change\n\nRefs: {REPO}#12\n')
        self.run_cli('report', f'{REPO}#7', '--worker', 'ctx_abc123def456', '--file', str(report))
        self.run_cli('post-cards')
        comment = self.calls('orca', 'bot', 'item', 'comment')[0]
        self.assertIn(str(report), comment)

    def test_orcas_tip_is_reported_not_swallowed(self):
        self.started_with_confirm_card()
        db = self.db()
        db['orca']['tip'] = 'long_question'
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('post-cards')
        self.assertIn('long_question', self.actions(done)[0]['tip'])

    def test_go_answer_records_the_approval_for_the_cards_gate_then_ticks(self):
        self.started_with_confirm_card()
        self.run_cli('post-cards')
        done = self.run_cli('reply', '--item', '1', '--answer', 'Go (recommended)', '--event', 'e1')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.actions(done)[0], {'task': f'{REPO}#7', 'action': 'approve', 'gate': 'grill', 'handled': True})
        self.assertIn('approved:grill', self.labels())

    def test_the_same_event_twice_approves_once(self):
        self.started_with_confirm_card()
        self.run_cli('post-cards')
        self.run_cli('reply', '--item', '1', '--answer', 'Go', '--event', 'e1')
        before = len(self.calls('gh', 'issue', 'comment'))
        again = self.run_cli('reply', '--item', '1', '--answer', 'Go', '--event', 'e1')
        self.assertEqual(self.actions(again)[0]['action'], 'reply-repeat')
        self.assertEqual(len(self.calls('gh', 'issue', 'comment')), before)

    def test_change_and_hold_pass_no_gate(self):
        self.started_with_confirm_card()
        self.run_cli('post-cards')
        for label in ('Change', 'Hold (recommended)'):
            done = self.run_cli('reply', '--item', '1', '--answer', label)
            self.assertEqual(self.actions(done)[0]['action'], 'reply-noted')
        self.assertNotIn('approved:grill', self.labels())

    def test_free_text_is_not_handled_and_records_nothing(self):
        self.started_with_confirm_card()
        self.run_cli('post-cards')
        done = self.run_cli('reply', '--item', '1', '--answer', 'Go ahead but only the CSV part', '--event', 'e9')
        self.assertFalse(self.actions(done)[0]['handled'])
        self.assertNotIn('approved:grill', self.labels())

    def test_an_answer_on_an_unknown_item_is_not_handled(self):
        self.started()
        done = self.run_cli('reply', '--item', '9', '--answer', 'Go')
        self.assertFalse(self.actions(done)[0]['handled'])


if __name__ == '__main__':
    unittest.main()
