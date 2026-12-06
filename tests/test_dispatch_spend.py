"""#652: every state comment carries the writing session's Spend line (tokens and Pi's own USD figure, from its session log), and a task
whose spend since the owner's last reset reaches max_spend_usd stops for the owner, the same way max_rework does (Warp's circuit breaker)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import ledger, metrics, steps  # noqa: E402

CONFIG = steps.parse({'steps': [{'name': 'grill', 'kind': 'owner-gate', 'gate': 'grill', 'next': 'build'},
                                {'name': 'build', 'kind': 'worker', 'role': 'build', 'requires': ['issue-spec'], 'next': 'done'}],
                      'max_spend_usd': 20})


def spend(session, usd):
    return {'body': f'<!-- dispatch:state -->\nState at worker-done, 2026-12-06.\nDecided: x\nDone: y\nNext: z\n'
                    f'Spend: session {session} on vm (pi claude-opus-5-5): 1,000 tokens, ${usd:.2f} in this session so far.'}


def task(*comments):
    return ledger.parse_task('a/b', {'number': 7, 'title': 'T', 'body': 'the spec', 'labels': [{'name': 'step:build'}, {'name': 'approved:grill'}],
                                     'comments': list(comments)}, CONFIG)


class SpendCap(unittest.TestCase):
    def test_the_config_reads_the_cap(self):
        self.assertEqual(CONFIG.max_spend_usd, 20)
        self.assertEqual(steps.parse({'steps': [{'name': 'a', 'kind': 'owner-gate', 'gate': 'grill', 'next': 'done'}]}).max_spend_usd, 0)

    def test_the_latest_figure_of_each_session_adds_up(self):
        self.assertEqual(task(spend('s1', 5), spend('s2', 8), spend('s2', 14)).spend_usd, 19.0)

    def test_a_task_over_the_cap_stops_for_the_owner(self):
        act = steps.next_action(task(spend('s1', 5), spend('s2', 16)), CONFIG)
        self.assertIsInstance(act, steps.StopTask)
        self.assertEqual(act.reasons, ('spend: $21.00 since the last reset, over the $20 cap',))
        # the owner's reset starts the spend again: $14 since the reset
        self.assertNotIsInstance(steps.next_action(task(spend('s1', 5), spend('s2', 16), {'body': ledger.RESET}, spend('s2', 30)), CONFIG),
                                 steps.StopTask)
        # no cap, no stop
        config = steps.parse({'steps': [{'name': 'build', 'kind': 'worker', 'role': 'build', 'next': 'done'}]})
        t = ledger.parse_task('a/b', {'number': 7, 'title': 'T', 'body': 'x', 'labels': [{'name': 'step:build'}], 'comments': [spend('s1', 500)]}, config)
        self.assertNotIsInstance(steps.next_action(t, config), steps.StopTask)


class SpendLine(unittest.TestCase):
    def test_the_line_from_a_pi_session_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '2026-12-06T07-17-30-545Z_abc.jsonl'
            usage = {'input': 100, 'output': 400, 'cacheRead': 1000, 'cacheWrite': 0, 'totalTokens': 1500, 'cost': {'total': 0.25}}
            path.write_text('\n'.join(json.dumps(e) for e in [
                {'type': 'session', 'id': 'abc'},
                {'type': 'message', 'id': 'm1', 'message': {'role': 'assistant', 'model': 'claude-opus-5-5', 'provider': 'anthropic', 'usage': usage}},
                {'type': 'message', 'id': 'm1', 'message': {'role': 'assistant', 'model': 'claude-opus-5-5', 'provider': 'anthropic', 'usage': usage}},
            ]) + '\n')
            self.assertEqual(metrics.spend_line(path, 'brother-vm'),
                             'Spend: session abc on brother-vm (pi claude-opus-5-5): 1,500 tokens, $0.25 in this session so far.')
        self.assertEqual(metrics.spend_line(None, 'mac'), '')       # no session file, no line

    def test_the_line_round_trips_through_task_facts(self):
        line = 'Spend: session abc on brother-vm (pi claude-opus-5-5): 1,500 tokens, $0.25 in this session so far.'
        self.assertEqual(metrics.parse_spend(line), [('abc', 'brother-vm', 'pi claude-opus-5-5', 1500, 0.25)])


if __name__ == '__main__':
    unittest.main()
