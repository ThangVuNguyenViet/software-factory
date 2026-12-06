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


class ClaudeCodeSpend(unittest.TestCase):
    """#662: a Claude Code session writes its Spend line too, from its own transcript (CLAUDE_CODE_SESSION_ID, under the config dir's
    projects/), priced per model with Pi's table (USD per million tokens: Opus 5.5 4 in, 20 out, 0.2 cache read, 5 cache write for 5
    minutes; a one-hour cache write is twice the input price). Worked by hand: Opus $0.066 + $0.02, Sonnet $0.014, Haiku (a subagent) $0.01."""

    def test_the_line_from_a_claude_code_transcript(self):
        def assistant(mid, model, out, inp=0, read=0, write5=0, write1h=0):
            return {'type': 'assistant', 'sessionId': 'c1', 'message': {'id': mid, 'model': model, 'role': 'assistant', 'usage': {
                'input_tokens': inp, 'output_tokens': out, 'cache_read_input_tokens': read, 'cache_creation_input_tokens': write5 + write1h,
                'cache_creation': {'ephemeral_5m_input_tokens': write5, 'ephemeral_1h_input_tokens': write1h}}}}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'projects' / '-home-me-repo'
            (folder / 'c1' / 'subagents').mkdir(parents=True)
            m1 = assistant('m1', 'claude-opus-5-5', 2000, inp=1000, read=10000, write5=4000)
            (folder / 'c1.jsonl').write_text('\n'.join(json.dumps(e) for e in [
                {'type': 'user', 'sessionId': 'c1', 'message': {'role': 'user', 'content': 'go'}},
                m1, m1,                                                       # one reply logged once per content block: counted once
                assistant('m2', 'claude-opus-5-5', 1000),
                assistant('m3', 'claude-sonnet-5-5', 1000, write1h=1000),
                assistant('m0', '<synthetic>', 0),
            ]) + '\n')
            (folder / 'c1' / 'subagents' / 'agent-a.jsonl').write_text(json.dumps(assistant('m4', 'claude-haiku-5-5', 20000)) + '\n')
            env = {'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'c1', 'CLAUDE_CONFIG_DIR': tmp, 'HOME': tmp}
            self.assertEqual(metrics.session_spend(env, 'mac'),
                             'Spend: session c1 on mac (claude-code claude-opus-5-5): 40,000 tokens, $0.11 in this session so far.')
            self.assertEqual(metrics.session_spend({**env, 'CLAUDE_CODE_SESSION_ID': 'gone'}, 'mac'), '')   # no transcript, no line
        self.assertEqual(metrics.session_spend({}, 'mac'), '')

    def test_each_model_has_its_own_price(self):
        # critic, PR #669: Haiku 4.5 is $1 in, $5 out per million in Pi's table, ten times Haiku 5.5; found under ~/.claude-x without
        # CLAUDE_CONFIG_DIR
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / '.claude-x' / 'projects' / '-repo'
            folder.mkdir(parents=True)
            folder.joinpath('h1.jsonl').write_text(json.dumps({'type': 'assistant', 'message': {
                'id': 'm1', 'model': 'claude-haiku-4-5-20251001', 'usage': {'input_tokens': 10000, 'output_tokens': 2000}}}) + '\n')
            self.assertEqual(metrics.session_spend({'CLAUDE_CODE_SESSION_ID': 'h1', 'HOME': tmp}, 'mac'),
                             'Spend: session h1 on mac (claude-code claude-haiku-4-5-20251001): 12,000 tokens, $0.02 in this session so far.')

    def test_a_pi_session_still_writes_its_own_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'x_abc.jsonl'
            usage = {'input': 100, 'output': 400, 'cacheRead': 0, 'cacheWrite': 0, 'totalTokens': 500, 'cost': {'total': 0.5}}
            path.write_text('\n'.join(json.dumps(e) for e in [
                {'type': 'session', 'id': 'abc'},
                {'type': 'message', 'id': 'm1', 'message': {'role': 'assistant', 'model': 'claude-opus-5-5', 'provider': 'anthropic', 'usage': usage}},
            ]) + '\n')
            self.assertEqual(metrics.session_spend({'PI_SESSION_FILE': str(path), 'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'c1'}, 'vm'),
                             'Spend: session abc on vm (pi claude-opus-5-5): 500 tokens, $0.50 in this session so far.')


if __name__ == '__main__':
    unittest.main()
