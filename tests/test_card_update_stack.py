"""A card that comes back as a new version stays on the Autopilot stack (sf#409). Pane marks a stack entry done when its item is
answered, and `notify --update` puts the item back to waiting without reopening the entry, so the new version is waiting with
onStack false and Autopilot never brings it up. cards.update posts the new version and, while it waits, checks the item in
`runpane autopilot waiting` and pushes it back (`autopilot stack push --item`) when it is waiting and off the stack. Pane that
cannot be read is no crash and no second post. runpane is a fake on PATH that answers from a state file and logs calls."""

import json
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import cards

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys, time
    path = os.environ['FAKE_STATE']
    state = json.load(open(path))
    args = [a for a in sys.argv[1:] if a != '--json']
    state['calls'].append(args)
    json.dump(state, open(path, 'w'))
    if args[:2] == ['notify', '--update']:
        time.sleep(state.get('update_seconds', 0))
        print(json.dumps(state['update']))
    elif args[:2] == ['notify', '--resume']:
        print(json.dumps({'answer': 'Merge it', 'id': args[2]}))
    elif args[:2] == ['autopilot', 'waiting']:
        if state.get('waiting') is None:
            print('Error: Pane is not running', file=sys.stderr)
            sys.exit(1)
        print(json.dumps({'ok': True, 'items': state['waiting'], 'offline': [], 'cantSee': []}))
    elif args[:3] == ['autopilot', 'stack', 'push']:
        print(json.dumps(state.get('push', {'ok': True})))
    else:
        print(json.dumps({'ok': True}))
""")

ITEM = 'dcd8ece0-0000-4000-8000-000000000001'


class UpdateKeepsTheCardOnTheStack(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        fake = self.tmp / 'runpane'
        fake.write_text(FAKE_RUNPANE)
        fake.chmod(0o755)
        self.state_path = self.tmp / 'state.json'
        env = {'PANE_RUNPANE_BIN': str(fake), 'FAKE_STATE': str(self.state_path), 'SF_CARDS_STACK_SETTLE': '0.05'}
        for name in ('PANE_ORCHESTRATION_SESSION_ID', 'PANE_SESSION_DIR', 'PANE_PANEL_ID', 'PANE_SCRATCH_DIR'):
            env[name] = ''
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    def given(self, waiting, update=None, **more):
        self.state_path.write_text(json.dumps({'calls': [], 'waiting': waiting, 'update': update or {'waiting': True, 'id': ITEM}, **more}))

    def calls(self):
        return json.loads(self.state_path.read_text())['calls']

    def pushes(self):
        return [c for c in self.calls() if c[:3] == ['autopilot', 'stack', 'push']]

    def posts(self):
        return [c for c in self.calls() if c[:1] == ['notify'] and '--resume' not in c]

    def item(self, on_stack):
        return {'id': ITEM, 'title': 'Are these changes good?', 'kind': 'approval', 'onStack': on_stack}

    def test_a_new_version_off_the_stack_is_pushed_back_once(self):
        self.given([self.item(False)])
        result = cards.update(ITEM, 'Added: it can be undone from Settings', asked='Can it be undone?')
        self.assertEqual(result['answer'], 'Merge it')
        self.assertEqual(self.pushes(), [['autopilot', 'stack', 'push', '--item', ITEM]])
        self.assertEqual(len(self.posts()), 1)
        update = self.posts()[0]
        self.assertEqual(update[:3], ['notify', '--update', ITEM])
        self.assertIn('--asked', update)

    def test_the_check_runs_while_the_update_is_still_waiting(self):
        self.given([self.item(False)], update={'answer': 'Merge it', 'id': ITEM}, update_seconds=1)
        cards.update(ITEM, 'Reworded the second answer')
        self.assertEqual(self.pushes(), [['autopilot', 'stack', 'push', '--item', ITEM]])

    def test_a_card_still_on_the_stack_is_left_alone(self):
        self.given([self.item(True)])
        cards.update(ITEM, 'Added a link')
        self.assertEqual(self.pushes(), [])

    def test_a_card_no_longer_waiting_is_not_pushed(self):
        self.given([{**self.item(False), 'id': 'someone-else'}])
        cards.update(ITEM, 'Added a link')
        self.assertEqual(self.pushes(), [])

    def test_pane_that_cannot_be_read_is_no_crash_and_no_second_post(self):
        self.given(None)
        result = cards.update(ITEM, 'Added a link')
        self.assertEqual(result['answer'], 'Merge it')
        self.assertEqual(self.pushes(), [])
        self.assertEqual(len(self.posts()), 1)

    def test_a_refused_push_is_no_crash_and_is_not_retried(self):
        self.given([self.item(False)], push={'ok': False, 'error': {'code': 'AUTOPILOT_PAUSED'}})
        result = cards.update(ITEM, 'Added a link')
        self.assertEqual(result['answer'], 'Merge it')
        self.assertEqual(len(self.pushes()), 1)
        self.assertEqual(len(self.posts()), 1)

    def test_an_answer_before_the_check_needs_no_push(self):
        self.given([self.item(False)], update={'answer': 'Merge it', 'id': ITEM})
        os.environ['SF_CARDS_STACK_SETTLE'] = '5'
        cards.update(ITEM, 'Added a link')
        self.assertEqual(self.pushes(), [])


if __name__ == '__main__':
    unittest.main()
