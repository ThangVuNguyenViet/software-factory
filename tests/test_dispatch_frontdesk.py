"""#518: the front desk through bin/dispatch with fake gh and orca: worker mail reaches `dispatch event` with no model. The owner's
answers are made on pages, never on an Orca item (#646)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.test_dispatch_tracer import FAKE_ORCA, Dispatch, issue  # noqa: E402

# a fake orca that also answers `bot item` (the Needs-you mirror's calls), for tests that check nothing is posted there
BOT_ITEMS = '''elif cmd == ['bot', 'item'] and args[2] == 'add':
    o['items'] = o.get('items', 0) + 1
    save()
    print(json.dumps({'ok': True, 'number': o['items']}))
elif cmd == ['bot', 'item']:
    save()
    print('Posted.')
else:
    save()
    sys.stderr.write('fake orca: unhandled'''
ORCA_WITH_ITEMS = FAKE_ORCA.replace("else:\n    save()\n    sys.stderr.write('fake orca: unhandled", BOT_ITEMS)


def mail(kind='worker_done', ctx='ctx_abc123def456', body='Done. PR opened.\n\nRefs: PR #12'):
    return f'──── From: worker ({kind}) ────\nDispatch {ctx}\n{body}\n'


class FrontDesk(Dispatch):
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


if __name__ == '__main__':
    unittest.main()
