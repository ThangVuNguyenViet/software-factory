"""sf-step's read-only asks follow the run's harness (sf#345): claude or codex as launched, claude when the harness cannot ask (Pi), never a
hard-coded `--agent claude`. runpane is a fake that records its arguments."""

import importlib.machinery
import importlib.util
import json
import os
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAKE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    args = [a for a in sys.argv[1:] if a != '--json']
    if args[:2] == ['profiles', 'runs']:
        print(json.dumps({'runs': [{'id': 'r1', 'paneId': 'p1', 'state': 'running', 'harness': json.loads(os.environ['FAKE_HARNESS'])}]}))
    else:
        open(os.environ['FAKE_LOG'], 'a').write(json.dumps(args) + '\\n')
        print(json.dumps({'ok': True, 'answer': 'fine'}))
""")


def load(env):
    os.environ.update(env)
    loader = importlib.machinery.SourceFileLoader('sf_step', str(ROOT / 'pane' / 'steps' / 'sf-step'))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('sf_step', loader))
    loader.exec_module(module)
    return module


class AskFollowsTheHarness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        fake = root / 'runpane'
        fake.write_text(FAKE)
        fake.chmod(0o755)
        self.log = root / 'log'
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        self.env = {'PANE_RUNPANE_BIN': str(fake), 'FAKE_LOG': str(self.log), 'PANE_SESSION_ID': 'p1', 'PANE_SCRATCH_DIR': str(root / 's')}

    def asked(self, harness):
        step = load({**self.env, 'FAKE_HARNESS': json.dumps(harness)})
        self.assertEqual(step.ask('graphs', 'draw it'), 'fine')
        return json.loads(self.log.read_text().splitlines()[-1])

    def test_a_codex_run_asks_codex(self):
        call = self.asked({'code-reviewer': 'codex/gpt-6', 'implementer': 'claude'})
        self.assertEqual(call[call.index('--agent') + 1], 'codex')

    def test_a_claude_run_asks_claude_with_its_model_stripped(self):
        call = self.asked({'code-reviewer': 'claude/claude-opus-5-5'})
        self.assertEqual(call[call.index('--agent') + 1], 'claude')

    def test_a_pi_run_cannot_ask_so_claude_answers(self):
        call = self.asked({'code-reviewer': 'pi/claude-opus-5-5'})
        self.assertEqual(call[call.index('--agent') + 1], 'claude')

    def test_no_recorded_harness_asks_the_profile_default(self):
        call = self.asked({})
        self.assertEqual(call[call.index('--agent') + 1], 'claude')


if __name__ == '__main__':
    unittest.main()
