"""Autopilot's re-arming watcher (sf#410): one process that waits on Pane's journal forever with a kept cursor and types a wake line
into Autopilot's tab for every item.created, item.answered, session.created and session.archived, so Autopilot never goes blind
after its own one-shot watch returns or after Pane's three carry-ons (DRIVE_MAX_IN_A_ROW, autopilotManager.ts:120).

The runpane here is a fake with a fake clock: `watch --until-event` returns the first event after the cursor that happens within
its timeout (moving the clock to it), else moves the clock by the timeout and times out; `panels submit` records the clock."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
STEP = ROOT / 'pane' / 'steps' / 'autopilot-watch'
EPOCH = 'ep-410'
PANEL = '__autopilot_panel_run-1'

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    path = os.environ['FAKE_STATE']
    state = json.load(open(path))
    argv = sys.argv[1:]
    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default
    def save():
        json.dump(state, open(path, 'w'))
    state['calls'].append(argv)
    if argv[:1] == ['watch']:
        if opt('--epoch') != state['epoch']:
            print(json.dumps({'kind': '_reset', 'reason': 'epoch-changed', 'epoch': state['epoch'],
                              'generation': max([100] + [e['gen'] for e in state['events'] if e['at'] <= state['now']])}))
            if '--until-event' not in argv:
                save(); sys.exit(0)
        since, kinds = int(opt('--since', '0')), (opt('--kinds') or '').split(',')
        window = int(opt('--timeout-ms', '600000')) / 1000.0
        found = [e for e in state['events'] if e['gen'] > since and e['kind'] in kinds and e['at'] <= state['now'] + window]
        if found:
            event = dict(found[0])
            state['now'] = max(state['now'], event.pop('at'))
            print(json.dumps({**event, 'epoch': state['epoch']}))
            save(); sys.exit(0)
        state['now'] += window
        print(json.dumps({'kind': '_timeout'}))
        save(); sys.exit(124)
    if argv[:2] == ['autopilot', 'status']:
        print(json.dumps({'ok': True, 'state': state['autopilot'], 'panelId': PANEL_ID}))
    elif argv[:2] == ['panels', 'submit']:
        ok = state['submit_fails'] <= 0
        state['submit_fails'] -= 1
        if ok:
            state['sent'].append({'at': state['now'], 'panel': opt('--panel'), 'text': opt('--text')})
        save()
        print(json.dumps({'ok': ok}))
        sys.exit(0 if ok else 1)
    else:
        sys.exit('fake runpane: %r' % argv)
""").replace('PANEL_ID', repr(PANEL))


def item(gen, at, kind, item_id, title):
    return {'gen': gen, 'at': at, 'kind': kind, 'itemId': item_id, 'reason': title, 'paneId': 'p-baron', 'sessionName': 'baron'}


class Watcher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'runpane').write_text(FAKE_RUNPANE)
        (self.root / 'runpane').chmod(0o755)
        self.state_path = self.root / 'state.json'
        self.state_dir = self.root / 'watch'

    def world(self, events_, autopilot='running', submit_fails=0):
        self.state_path.write_text(json.dumps({'now': 0.0, 'epoch': EPOCH, 'events': events_, 'calls': [], 'sent': [],
                                               'autopilot': autopilot, 'submit_fails': submit_fails}))  # fmt: skip

    def run_watch(self, wakes, heartbeat='60'):
        env = {**os.environ, 'FAKE_STATE': str(self.state_path), 'PANE_RUNPANE_BIN': str(self.root / 'runpane')}
        done = subprocess.run([sys.executable, str(STEP), 'run', '--state-dir', str(self.state_dir), '--heartbeat', heartbeat, '--retry', '0',
                               '--wakes', str(wakes)], env=env, capture_output=True, text=True, check=False, timeout=120)  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        return json.loads(self.state_path.read_text())

    def test_an_item_created_while_autopilot_is_idle_after_three_carry_ons_reaches_it_within_a_minute(self):
        # 18:00 in the retro: Pane's own wake-ups stopped after three carry-ons; card 8e7ffe46 is created 10 minutes later.
        self.world([item(101, 600.0, 'item.created', '8e7ffe46', 'Ship baron #105?'),
                    item(102, 1500.0, 'item.created', 'c0ffee01', 'Merge baron #106?'),
                    item(103, 2000.0, 'item.answered', '8e7ffe46', 'Ship baron #105?')])  # fmt: skip
        state = self.run_watch(wakes=60)
        sent = state['sent']
        self.assertEqual([s['panel'] for s in sent], [PANEL] * 3, sent)
        for line, (created, item_id, kind) in zip(sent, [(600.0, '8e7ffe46', 'item.created'), (1500.0, 'c0ffee01', 'item.created'),
                                                         (2000.0, '8e7ffe46', 'item.answered')]):  # fmt: skip
            self.assertLess(line['at'] - created, 60, f'{item_id} reached Autopilot {line["at"] - created}s after it was created')
            self.assertIn(item_id, line['text'])
            self.assertIn(kind, line['text'])
            self.assertIn('runpane autopilot waiting', line['text'])
        watches = [c for c in state['calls'] if c[:1] == ['watch'] and '--until-event' in c]
        self.assertGreater(len(watches), 3, 'the watch re-arms after each event instead of exiting after one')
        self.assertTrue(all('--as' not in c for c in watches), "an anonymous cursor: never takes over Autopilot's own --as autopilot")

    def test_a_restart_carries_on_from_the_kept_cursor_and_wakes_once_per_event(self):
        self.world([item(101, 30.0, 'item.created', 'a1', 'First'), item(102, 400.0, 'item.created', 'b2', 'Second')])
        self.run_watch(wakes=2)  # item a1 (after the head read), then one timeout
        state = self.run_watch(wakes=20)
        self.assertEqual([s['text'].count('a1') > 0 for s in state['sent']], [True, False])
        self.assertIn('b2', state['sent'][1]['text'])
        cursor = json.loads((self.state_dir / 'cursor.json').read_text())
        self.assertEqual((cursor['epoch'], cursor['gen']), (EPOCH, 102))

    def test_paused_or_stopped_autopilot_is_not_typed_into(self):
        for autopilot in ('paused', 'stopped'):
            with self.subTest(autopilot=autopilot):
                if self.state_dir.exists():
                    for f in self.state_dir.iterdir():
                        f.unlink()
                self.world([item(101, 30.0, 'item.created', 'a1', 'First')], autopilot=autopilot)
                state = self.run_watch(wakes=4)
                self.assertEqual(state['sent'], [])

    def test_a_failed_submit_is_retried_on_the_next_wake(self):
        self.world([item(101, 30.0, 'item.created', 'a1', 'First')], submit_fails=1)
        state = self.run_watch(wakes=4)
        self.assertEqual(len(state['sent']), 1, state['sent'])
        self.assertIn('a1', state['sent'][0]['text'])
        self.assertLess(state['sent'][0]['at'] - 30.0, 61)

    def test_a_second_start_exits_while_one_runs(self):
        import autopilot_watch

        self.state_dir.mkdir()
        held = autopilot_watch.lock(self.state_dir)
        self.assertIsNotNone(held)
        try:
            self.assertIsNone(autopilot_watch.lock(self.state_dir), 'one watcher per state dir')
        finally:
            held.close()
        again = autopilot_watch.lock(self.state_dir)
        self.assertIsNotNone(again)
        again.close()


class WakeLine(unittest.TestCase):
    def test_the_line_names_the_event_and_says_read_the_state_first(self):
        import autopilot_watch

        line = autopilot_watch.wake_line({'gen': 7, 'kind': 'item.answered', 'itemId': 'x9', 'reason': 'Ship it?', 'sessionName': 'baron'})
        self.assertFalse(line.startswith('[Pane · '), 'Pane drops its own control lines on restart; this is not one')
        for part in ('item.answered', 'x9', 'baron', 'Ship it?', 'runpane autopilot waiting --json', 'state'):
            self.assertIn(part, line)

    def test_the_module_parses_on_python_3_9(self):
        import ast

        for path in (ROOT / 'pane' / 'autopilot_watch.py', STEP):
            ast.parse(path.read_text(), feature_version=(3, 9))


if __name__ == '__main__':
    unittest.main()
