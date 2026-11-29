"""libexec/model-spend (sf#424, T-70): Pi spend by role and model in a window, from fixture session files."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / 'libexec' / 'model-spend'


def session(path, cwd, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [{'type': 'session', 'cwd': cwd}]
    for when, model, cost in rows:
        lines.append(
            {
                'type': 'message',
                'timestamp': when,
                'message': {'role': 'assistant', 'model': model, 'provider': 'claude-code', 'usage': {'cost': {'total': cost}}},
            }
        )
    path.write_text('\n'.join(json.dumps(line) for line in lines) + '\n')


class ModelSpend(unittest.TestCase):
    def test_ratio_and_opus_share_in_the_window(self):
        with tempfile.TemporaryDirectory() as home:
            sessions = Path(home) / '.pi' / 'agent' / 'sessions'
            session(
                sessions / 'o' / 'a.jsonl',
                '/x/.pane/sessions/__orchestration_session_1__',
                [('2026-11-27T05:00:00Z', 'claude-sonnet-5-5', 1.0), ('2026-11-26T05:00:00Z', 'claude-opus-5-5', 50.0)],
            )
            session(sessions / 'b' / 'b.jsonl', '/x/.orca/bots/god', [('2026-11-27T06:00:00Z', 'claude-opus-5-5', 1.0)])
            session(
                sessions / 'w' / 'c.jsonl',
                '/x/orca/workspaces/repo/fish',
                [('2026-11-27T07:00:00Z', 'claude-sonnet-5-5', 6.0), ('2026-11-27T08:00:00Z', 'default', 2.0)],
            )
            env = {**os.environ, 'HOME': home}
            out = subprocess.run(
                [str(TOOL), '2026-11-27T03:55:00Z', '2026-11-28T03:55:00Z'], capture_output=True, text=True, env=env, check=True
            )
            found = json.loads(out.stdout)
        self.assertEqual(found['orchestrator_usd'], 2.0)
        self.assertEqual(found['work_usd'], 8.0)
        self.assertEqual(found['ratio'], 0.25)
        self.assertEqual(found['claude_by_model_usd'], {'sonnet': 9.0, 'opus': 1.0})
        self.assertEqual(found['opus_share_of_claude'], 0.1)


if __name__ == '__main__':
    unittest.main()
