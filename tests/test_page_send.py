"""A Send on a grill page served by the one page server (ADR 0046): his words go in the Orca message to the session's agent, else to
Factory; a Send is delivered once; the waiting list then says it was sent, with his words, so the Needs-you item moves on."""
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatcher import askpage, grillpages  # noqa: E402


class Send(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / 'god'
        self.state.mkdir()
        self.addCleanup(setattr, grillpages, 'SENDS', grillpages.SENDS)
        grillpages.SENDS = self.state / 'page-sends.json'
        self.calls = self.root / 'calls.jsonl'
        self.orca = self.root / 'orca'
        self.fail_to = ''
        self.write_orca()
        self.session_dir = self.root / 'session'
        self.session_dir.mkdir()
        (self.session_dir / 'state.json').write_text(json.dumps({'topic': 'Onboarding', 'agent': {'handled': 0}, 'questions': [
            {'id': 'q1', 'title': 'Which plan comes first?'}, {'id': 'q2', 'title': 'Keep the trial?'}]}))
        (self.session_dir / 'events.jsonl').touch()
        (self.session_dir / 'orca.json').write_text(json.dumps({'agentSession': 'abc', 'terminal': 't1'}))
        self.session = grillpages.Session(self.session_dir, 'local', 'grill:a/b#7')
        askpage.write_waiting(self.state, [{'key': 'grill:a/b#7', 'task': 'a/b#7', 'title': 'Onboarding', 'url': 'http://localhost:8765/w/a/b/7/grill/',
                                            'what': 'the design session', 'since': time.time() - 60}])

    def write_orca(self, refuse: str = ''):
        """A fake orca CLI: records each call; refuses a send to `refuse`."""
        self.orca.write_text(f'#!{sys.executable}\nimport json, sys\nopen({str(self.calls)!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n'
                             f'sys.exit(1 if {refuse!r} and {refuse!r} in sys.argv else 0)\n')
        self.orca.chmod(self.orca.stat().st_mode | stat.S_IEXEC)

    def sent(self) -> list:
        return [json.loads(l) for l in self.calls.read_text().splitlines()] if self.calls.exists() else []

    def test_his_words_reach_the_agent_once_and_the_waiting_list_says_so(self):
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'},
                                            {'q': 'q2', 'type': 'thread', 'text': 'only for new shops'}])
        got = grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))
        self.assertEqual((got['seq'], got['to']), (1, 'worker'))
        (call,) = self.sent()
        self.assertEqual(call[call.index('--to') + 1], 'orca_session_id:abc')
        body = call[call.index('--body') + 1]
        self.assertIn('q1 (Which plan comes first?): answered A (the recommendation)', body)
        self.assertIn('q2 (Keep the trial?): "only for new shops"', body)
        self.assertIn('http://localhost:8765/w/a/b/7/', body)
        self.assertIsNone(grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca)))     # delivered once: a second pass sends nothing
        self.assertEqual(len(self.sent()), 1)
        (item,) = askpage.waiting(self.state)['items']
        self.assertEqual(item['sent'], 'the worker')
        self.assertIn('only for new shops', item['said'])

    def test_a_send_the_agent_cannot_take_goes_to_factory(self):
        self.write_orca(refuse='orca_session_id:abc')
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'answer', 'kind': 'text', 'text': 'Pro first'}])
        got = grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))
        self.assertEqual(got['to'], 'Factory')
        self.assertEqual([c[c.index('--to') + 1] for c in self.sent()], ['orca_session_id:abc', grillpages.FALLBACK])

    def test_a_send_nobody_took_is_delivered_by_a_later_pass(self):
        self.write_orca(refuse='--to')      # Orca is down: every send fails
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'answer', 'kind': 'text', 'text': 'Pro first'}])
        self.assertIsNone(grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca)))
        self.assertFalse(askpage.waiting(self.state)['items'][0].get('said'))
        self.write_orca()
        self.assertEqual(grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))['to'], 'worker')


if __name__ == '__main__':
    unittest.main()
