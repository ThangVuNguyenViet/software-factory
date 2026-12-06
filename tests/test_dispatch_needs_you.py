"""The waiting list and Orca's Needs you are one list (owner, 6 Dec 2026): what waits on a page is planned as Needs you on its item, and
leaves it in the next sync once the page is answered, both ways (a gate page that stops waiting, an ask answered on its page)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, needsyou  # noqa: E402


class Sync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        (self.state / 'ask-server.json').write_text(json.dumps({'url': 'http://localhost:9/c/'}))

    def apply(self, item_for):
        ops = needsyou.plan(self.state)
        needsyou.applied(self.state, [{**o, 'item': o.get('item') or item_for, 'ok': True} for o in ops])
        return ops

    def test_a_gate_page_opens_needs_you_once_and_closes_it_when_it_stops_waiting(self):
        askpage.write_waiting(self.state, [{'key': 'grill:a/b#7', 'task': 'a/b#7', 'title': 'Add export', 'url': 'http://127.0.0.1:5/',
                                            'what': 'the design session'}])
        ops = self.apply('44')
        self.assertEqual([(o['op'], o['key'], o['item']) for o in ops], [('open', 'grill:a/b#7', None)])
        self.assertEqual(ops[0]['line'], 'Waiting on you: the design session for "Add export". Open the page to answer.')
        self.assertEqual(ops[0]['url'], 'http://127.0.0.1:5/')
        self.assertEqual(needsyou.plan(self.state), [])                  # mirrored: nothing to do, the precheck stays quiet
        self.assertFalse(needsyou.pending(self.state))
        askpage.write_waiting(self.state, [])                            # the owner answered the grill page
        self.assertEqual([(o['op'], o['item']) for o in self.apply(None)], [('close', '44')])
        self.assertEqual(needsyou.mirrored(self.state), {})

    def test_an_ask_page_is_mirrored_on_its_tasks_item_and_closes_when_answered(self):
        ask = askpage.create(self.state, 'gate:prototype:a/b#9', 'gate', 'Build it?', askpage.options_of(['Go', 'Change']), task='a/b#9',
                             title='Hand prototype')
        (self.state / 'items.json').write_text(json.dumps({'a/b#9': '51'}))
        ops = self.apply(None)
        self.assertEqual([(o['op'], o['item'], o['url']) for o in ops], [('open', '51', f'http://localhost:9/c/ask/{ask["id"]}')])
        askpage.mark_answered(self.state, ask['id'], 'Go')
        self.assertEqual([(o['op'], o['item']) for o in self.apply(None)], [('close', '51')])

    def test_a_session_page_waits_until_its_grill_session_is_finished(self):
        # 6 Dec 2026: the rule audit was a file:// page; a session's grill page must be served and listed like any other
        session = self.state / 'audit-session'
        session.mkdir()
        (session / 'state.json').write_text(json.dumps({'questions': []}))
        askpage.add_page(self.state, 'page:rule-audit', 'Rule audit', 'your keep, guidance or delete calls', 'http://127.0.0.1:7/', session)
        ops = self.apply('60')
        self.assertEqual([(o['op'], o['key'], o['url']) for o in ops], [('open', 'page:rule-audit', 'http://127.0.0.1:7/')])
        (session / 'state.json').write_text(json.dumps({'questions': [], 'finished': {'at': 'now'}}))
        self.assertEqual([(o['op'], o['item']) for o in self.apply(None)], [('close', '60')])

    def test_a_failed_op_stays_planned(self):
        askpage.write_waiting(self.state, [{'key': 'merge:a/b#3', 'task': 'a/b#3', 'title': 'x', 'url': 'u', 'what': 'review and merge'}])
        ops = needsyou.plan(self.state)
        needsyou.applied(self.state, [{**ops[0], 'item': None, 'ok': False}])
        self.assertEqual(len(needsyou.plan(self.state)), 1)


if __name__ == '__main__':
    unittest.main()
