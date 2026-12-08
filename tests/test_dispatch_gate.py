"""The tick's change gate (owner, 5 Dec 2026): a tick over unchanged state wakes nothing (no start, no send, no classifier call) and a task
whose facts did not change since a quiet tick is skipped; a changed task wakes exactly one agent; a full pass every 15 minutes ignores the
gate; `dispatch stats` counts ticks, quiet ticks and wake-ups."""

import json
from pathlib import Path
import unittest

from tests.test_dispatch_tracer import REPO, Dispatch, issue, worker_block
from dispatcher import gate

PRIMARY = 'ctx_abc123def456'


class Gate(Dispatch):
    def thread_at(self, step, labels):
        block = worker_block((PRIMARY, 'grill' if step == 'grill' else 'build', step))      # ADR 0024: the build is the implementor's
        block['body'] = block['body'].replace('{"pr": "https://x/pull/9"}', '{}')       # no PR yet
        self.seed(issue(step=step, labels=labels, extra=[block]))
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {PRIMARY: {'dispatchId': PRIMARY, 'runId': 'run_0123456789ab', 'state': 'ready',
                                                                         'stage': 'input_accepted', 'liveness': 'live', 'terminal': 'term_1'}}}
        self.state_file.write_text(json.dumps(db))

    def wakes(self):
        return (self.calls('orca', 'orchestration', 'worker-start') + self.calls('orca', 'orchestration', 'send')
                + [c for c in self.db()['calls'] if c[0] == 'classifier'])

    def summary(self, done):
        return [json.loads(l) for l in done.stderr.splitlines() if l.startswith('{"action": "tick"')][-1]

    def test_a_tick_over_unchanged_state_wakes_nothing_and_skips_the_task(self):
        self.thread_at('build', ['approved:grill'])          # the thread was told about build already: the tick only waits
        first = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(first)], ['wait'], first.stderr)
        before = len(self.wakes())
        second = self.run_cli('tick')
        self.assertEqual(self.actions(second), [])          # nothing per task
        self.assertEqual(self.summary(second), {'action': 'tick', 'checked': 0, 'changed': 0, 'skipped': 1, 'full': False, 'woke': False})
        self.assertEqual(len(self.wakes()), before)
        self.assertEqual(self.wakes(), [])

    def test_a_changed_task_wakes_exactly_one_agent(self):
        self.thread_at('grill', [])
        self.run_cli('tick')
        self.run_cli('tick')
        self.assertEqual(self.wakes(), [])
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        done = self.run_cli('tick')
        self.assertEqual(self.summary(done)['checked'], 1)
        self.assertEqual(self.calls('orca', 'orchestration', 'send'), [], done.stdout)
        self.assertEqual(len(self.calls('orca', 'orchestration', 'worker-start')), 1)    # ADR 0024: the implementor starts, fresh
        classifier = [c for c in self.db()['calls'] if c[0] == 'classifier']
        self.assertEqual(len(classifier), 1)                 # no session fact, no PR: asked once whether it has screens
        self.run_cli('tick')
        self.assertEqual(len([c for c in self.db()['calls'] if c[0] == 'classifier']), 1)    # never asked again

    def test_a_worker_whose_orca_state_changed_is_ticked_again(self):
        self.thread_at('build', ['approved:grill'])
        self.run_cli('tick')
        db = self.db()
        db['orca']['workers'][PRIMARY]['stage'] = 'awaiting_agent'
        self.state_file.write_text(json.dumps(db))
        self.assertEqual(self.summary(self.run_cli('tick'))['checked'], 1)

    def test_the_full_pass_ignores_the_gate(self):
        self.thread_at('build', ['approved:grill'])
        self.run_cli('tick')
        path = self.home / 'state' / 'fingerprints.json'
        data = json.loads(path.read_text())
        data['full_at'] = 0
        path.write_text(json.dumps(data))
        self.assertEqual(self.summary(self.run_cli('tick'))['checked'], 1)

    def test_stats(self):
        self.thread_at('grill', [])
        self.run_cli('tick')
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.run_cli('tick')
        got = json.loads(self.run_cli('stats', '--since', '1h').stdout)
        self.assertEqual(got['ticks'], 3)
        self.assertEqual(got['quiet_ticks'], 2)
        self.assertEqual(got['per_task'][f'{REPO}#7'], {'wake_ups': 2, 'sessions': 1, 'classifier': 1})
        self.assertEqual(got['classifier_calls'], 1)


class MailTurns(unittest.TestCase):
    def test_worker_mail_is_counted_per_session(self):
        import tempfile, time
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'state').mkdir()
            now = time.time()
            rows = [{'at': now, 'session': '/w/a', 'turn': True}, {'at': now, 'session': '/w/a', 'turn': False},
                    {'at': now, 'session': '/w/b', 'turn': False}, {'at': now - 7200, 'session': '/w/a', 'turn': True}]
            (Path(d) / 'state' / 'mail-turns.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows) + 'broken\n')
            self.assertEqual(gate.mail_turns(Path(d), 3600, now), {'/w/a': {'turns': 1, 'dropped': 1}, '/w/b': {'turns': 0, 'dropped': 1}})


class Parse(unittest.TestCase):
    def test_since(self):
        self.assertEqual(gate.parse_since('30m'), 1800)
        self.assertEqual(gate.parse_since('2d'), 172800)


if __name__ == '__main__':
    unittest.main()
