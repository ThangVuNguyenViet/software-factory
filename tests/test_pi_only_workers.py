"""Every worker is Pi (owner, 2026-11-26, sf#415): a launch with another agent is refused before runpane is asked, whichever door it
comes through (pane/workers.launch, the loop harness, the PATH shim an orchestrator's runpane resolves to). runpane is a fake that logs."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))
import harness
import pi_only
import proposals
import workers
from test_workers_join_session import FAKE, WithFake, approval

SHIM = ROOT / 'pane' / 'shim' / 'runpane'


class Guard(unittest.TestCase):
    def test_a_launch_naming_another_agent_is_refused_with_why(self):
        for args in (
            ['profiles', 'launch', 'sf-ticket', '--harness', 'claude'],
            ['panes', 'create', '--agent', 'claude'],
            ['agents', 'start', '--agent=codex', '--name', 'x'],
            ['profiles', 'launch', 'p', '--agent-harness', 'implementer=claude/opus'],
            ['panels', 'create', '--agent', 'claude-code'],
        ):
            with self.subTest(args=args), self.assertRaises(pi_only.NotPi) as raised:
                pi_only.require(args)
            self.assertIn('Pi', str(raised.exception))

    def test_pi_passes_with_or_without_a_model_and_other_commands_are_not_launches(self):
        for args in (
            ['agents', 'start', '--agent', 'pi', '--name', 'x'],
            ['profiles', 'launch', 'p', '--harness', 'pi/anthropic/claude-opus-5-5'],
            ['profiles', 'launch', 'p', '--yes'],
            ['ask', '--agent', 'claude', 'q'],
            ['report', '--state', 'ready'],
        ):
            with self.subTest(args=args):
                pi_only.require(args)


class Doors(WithFake):
    def test_workers_launch_refuses_a_claude_harness_and_launches_nothing(self):
        with self.assertRaises(pi_only.NotPi):
            workers.launch(str(self.bin), 'sf-ticket', 'do it', extra=['--harness', 'claude'], **approval())
        self.assertEqual(self.calls(), [])

    def test_workers_launch_passes_pi(self):
        _, done = workers.launch(str(self.bin), 'sf-ticket', 'do it', extra=['--harness', 'pi'], **approval())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.calls(['profiles', 'launch'])), 1)

    def test_the_loop_harness_refuses_a_claude_launch_without_calling_runpane(self):
        pane = harness.Pane(binary=str(self.bin), env={})
        done = pane.call('profiles', 'launch', 'sf-ticket', '--harness', 'claude', '--yes')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('Pi', done.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(pane.call('profiles', 'launch', 'sf-ticket', '--harness', 'pi', '--yes').returncode, 0)


class Shim(WithFake):
    def run_shim(self, *args):
        env = {**os.environ, 'SF_REAL_RUNPANE': str(self.bin)}
        return subprocess.run([sys.executable, str(SHIM), *args], capture_output=True, text=True, env=env)

    def test_the_shim_refuses_a_non_pi_agent_and_passes_everything_else_through(self):
        refused = self.run_shim('agents', 'start', '--agent', 'claude', '--name', 'x')
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('Pi', refused.stderr)
        self.assertEqual(self.calls(), [])
        passed = self.run_shim('profiles', 'launch', 'sf-ticket', '--harness', 'pi', '--json')
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(len(self.calls(['profiles', 'launch'])), 1)


if __name__ == '__main__':
    unittest.main()
