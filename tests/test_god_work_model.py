"""The model of `god work`'s one worker (owner, 10 Dec 2026, cost decision: "small single-worker jobs from 'god work' should run on
anthropic/claude-sonnet-5-5 at high effort, not Opus medium. Keep Opus (medium) for design, diagnosis and review. Keep 'god sweep' and
the Factory chats as they are").

god/bin/god runs with Orca and ssh faked; the test reads the worker-start Orca was given, on this Mac and on another machine (--on)."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def god_python():
    """A python god can run (it imports dispatcher, which needs yaml): this one if it has yaml, else GOD's real venv python. A symlink
    to a venv python loses the venv's site-packages (pyvenv.cfg is found next to the path it was started by), so the fake venv gets a
    wrapper that execs the real path. None when neither has yaml."""
    for py in (sys.executable, str(Path.home() / '.orca' / 'bots' / 'god' / 'venv' / 'bin' / 'python')):
        if Path(py).exists() and subprocess.run([py, '-c', 'import yaml'], capture_output=True).returncode == 0:
            return py
    return None


PYTHON = god_python()

FAKE_ORCA = """#!/bin/sh
printf '%s\\n' "$*" >> "$HOME/orca.log"
case "$1 $2 $3" in
  "bot item add") echo '{"result": {"item": {"id": 400}}}' ;;
  "project setups --environment") echo "repo_vm project:github:braise-lab/carehub ready" ;;
  "orchestration worker-start --on"|"orchestration worker-start --agent") echo "dispatchId=ctx_0000000000aa" ;;
  "orchestration send --to") echo "messageId=msg_00000000aa" ;;
esac
"""


@unittest.skipIf(PYTHON is None, 'no python with yaml here (neither this one nor ~/.orca/bots/god/venv)')
class GodWorkModel(unittest.TestCase):

    def run_god(self, *args):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (tmp / 'Workspace').mkdir()
        (tmp / 'Workspace' / 'software-factory').symlink_to(ROOT)
        venv = tmp / '.orca' / 'bots' / 'god' / 'venv' / 'bin'
        venv.mkdir(parents=True)
        (venv / 'python').write_text(f'#!/bin/sh\nexec "{PYTHON}" "$@"\n')
        (venv / 'python').chmod(0o755)
        bin_ = tmp / 'bin'
        bin_.mkdir()
        (bin_ / 'orca').write_text(FAKE_ORCA)
        (bin_ / 'ssh').write_text('#!/bin/sh\nexit 255\n')     # no other machine answers: the load placement keeps the Mac
        (bin_ / 'gh').write_text('#!/bin/sh\nexit 1\n')         # the request issue cannot be filed; the worker still starts
        for f in bin_.iterdir():
            f.chmod(0o755)
        env = {**os.environ, 'HOME': str(tmp), 'PATH': f'{bin_}:{os.environ["PATH"]}', 'TMPDIR': str(tmp)}
        got = subprocess.run(['sh', str(ROOT / 'god' / 'bin' / 'god'), *args], capture_output=True, text=True, env=env, timeout=120)
        log = (tmp / 'orca.log').read_text() if (tmp / 'orca.log').exists() else ''
        return got, [l.split() for l in log.splitlines() if l.startswith('orchestration worker-start')], log

    def assert_sonnet_high(self, start):
        self.assertEqual(start[start.index('--model') + 1], 'anthropic/claude-sonnet-5-5', start)
        self.assertEqual(start[start.index('--effort') + 1], 'high', start)
        self.assertEqual(start.count('--model'), 1, start)

    def test_a_job_on_this_mac_starts_sonnet_at_high_effort(self):
        got, starts, _ = self.run_god('work', 'merge PR 958, the owner said go', '--repo', 'Braise-Lab/carehub')
        self.assertEqual(got.returncode, 0, got.stderr)
        [start] = starts
        self.assertNotIn('--on', start)
        self.assert_sonnet_high(start)

    def test_a_job_on_another_machine_starts_sonnet_at_high_effort(self):
        got, starts, _ = self.run_god('work', 'merge PR 958, the owner said go', '--repo', 'Braise-Lab/carehub', '--on', 'brother-vm')
        self.assertEqual(got.returncode, 0, got.stderr)
        [start] = starts
        self.assertEqual(start[start.index('--on') + 1], 'brother-vm')
        self.assert_sonnet_high(start)

    def test_a_sweep_starts_no_worker_and_goes_to_the_factory_chat_as_before(self):
        # god sweep is unchanged: a new Factory chat (on its own Opus settings) plans it; god itself starts no worker with a model
        got, starts, log = self.run_god('sweep', 'resume all red sessions on every machine')
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(starts, [])
        self.assertIn('orchestration send --to bot:Factory --chat new', log)


if __name__ == '__main__':
    unittest.main()
