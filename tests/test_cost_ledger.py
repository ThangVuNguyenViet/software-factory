"""bin/cost-ledger: per role and task tokens and dollars from Pi session logs, no model call."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

LEDGER = Path(__file__).resolve().parent.parent / 'bin' / 'cost-ledger'
NOW = '2026-12-03T10:00:00.000Z'


def call(id_, tokens, cost):
    usage = {'input': tokens, 'output': 10, 'cacheRead': 100, 'cacheWrite': 5, 'totalTokens': tokens + 115, 'cost': {'total': cost}}
    return {
        'type': 'message',
        'id': id_,
        'timestamp': NOW,
        'message': {'role': 'assistant', 'model': 'claude-opus-5-5', 'provider': 'anthropic', 'usage': usage},
    }


def user(text, id_):
    return {'type': 'message', 'id': id_, 'timestamp': NOW, 'message': {'role': 'user', 'content': [{'type': 'text', 'text': text}]}}


def preamble(task, dispatch, spec):
    return f'You are a dispatched worker. Your task ID is: {task}\n--dispatch-id {dispatch}\n=== TASK ===\n{spec}'


class CostLedger(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sessions = self.root / 'sessions'

    def session(self, folder, name, entries, cwd='/work/repo'):
        directory = self.sessions / folder
        directory.mkdir(parents=True, exist_ok=True)
        lines = [{'type': 'session', 'id': name, 'cwd': cwd, 'timestamp': NOW}, *entries]
        (directory / f'2026-12-03T10-00-00_{name}.jsonl').write_text('\n'.join(json.dumps(e) for e in lines))

    def run_ledger(self, *args, god=None):
        log = self.root / 'step-tokens.jsonl'
        if god:
            log.write_text('\n'.join(json.dumps(row) for row in god))
        done = subprocess.run(
            [str(LEDGER), '--since', '2026-12-03T00:00:00Z', '--sessions-dir', str(self.sessions), '--god-log', str(log), '--json', *args],
            capture_output=True,
            text=True,
            check=True,
        )
        return {(r['role'], r['task']): r for r in json.loads(done.stdout)}

    def test_roles_from_the_spec_the_reviewer_opening_the_bot_home_and_the_god_log(self):
        self.session('a', 'a1', [user(preamble('task_r', 'ctx_r', 'Role: S1 research\nQuestion'), 'u1'), call('c1', 1000, 0.5)])
        self.session(
            'b', 'b1', [user(preamble('task_v', 'ctx_v', 'Independent review of PR 5 at frozen head x'), 'u2'), call('c2', 2000, 1.0)]
        )
        self.session('c', 'c1', [user(preamble('task_g', 'ctx_g', 'Role: explorer. Read only.'), 'u3'), call('c3', 10, 0.1)])
        self.session('d', 'd1', [call('c4', 5, 0.2)], cwd='/Users/me/.orca/bots/god')
        self.session('e', 'e1', [user(preamble('task_w', 'ctx_w', 'Build the thing'), 'u4'), call('c5', 7, 0.3)])
        self.session('f', 'f1', [user('hello', 'u5'), call('c6', 3, 0.05)])
        rows = self.run_ledger(god=[{'dispatch': 'ctx_w', 'role': 'S2 main', 'item': 151}])
        self.assertEqual(rows[('S1 research', 'task_r')]['input'], 1000)
        self.assertEqual(rows[('S3 review', 'task_v')]['usd'], 1.0)
        self.assertIn(('god explorer', 'task_g'), rows)
        self.assertIn(('bot:god', '-'), rows)
        self.assertIn(('S2 main', 'task_w'), rows)
        self.assertIn(('interactive', '-'), rows)

    def test_one_session_with_two_dispatches_is_two_rows_and_a_call_is_counted_once(self):
        entries = [
            user(preamble('task_1', 'ctx_1', 'first'), 'u1'),
            call('c1', 100, 0.1),
            call('c1', 100, 0.1),
            user(preamble('task_2', 'ctx_2', 'second'), 'u2'),
            call('c2', 200, 0.2),
        ]
        self.session('a', 'a1', entries)
        rows = self.run_ledger()
        self.assertEqual((rows[('worker (unlabelled)', 'task_1')]['turns'], rows[('worker (unlabelled)', 'task_1')]['input']), (1, 100))
        self.assertEqual(rows[('worker (unlabelled)', 'task_2')]['input'], 200)

    def test_an_unreadable_file_is_skipped_and_the_exit_code_is_zero(self):
        self.session('a', 'a1', [call('c1', 1, 0.01)])
        (self.sessions / 'a' / 'bad_b1.jsonl').write_text('{not json\n{"type":"x"}\n')
        self.run_ledger()


if __name__ == '__main__':
    unittest.main()
