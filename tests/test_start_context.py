"""bin/loop start-context reads the first turn's prompt tokens from transcripts already run; it starts no claude (owner, 2026-12-02)."""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'libexec' / 'start-context'


class StartContext(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='start-context-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fake = self.root / 'bin'
        fake.mkdir()
        self.calls = self.root / 'calls'
        # A `claude` on PATH that records any call: reading a transcript must never run it.
        claude = fake / 'claude'
        claude.write_text(f'#!/bin/sh\necho "$PWD $*" >> {self.calls}\n')
        claude.chmod(claude.stat().st_mode | stat.S_IEXEC)
        self.env = {**os.environ, 'PATH': f'{fake}:/usr/bin:/bin'}

    def run_it(self, *args):
        return subprocess.run(['python3', str(SCRIPT), *args], check=False, env=self.env, capture_output=True, text=True)

    def test_the_live_run_mode_is_gone(self):
        for args in ([], ['--runs', '3'], ['--setup', 'empty']):
            done = self.run_it(*args)
            self.assertEqual(done.returncode, 2, args)
        self.assertFalse(self.calls.exists(), 'no claude was started')

    def test_a_transcript_reports_its_first_turn_tokens(self):
        transcript = self.root / 'session.jsonl'
        lines = [
            {'type': 'user', 'message': {'role': 'user', 'content': 'Reply with one word: ok'}},
            {'type': 'assistant', 'message': {'model': '<synthetic>', 'usage': {'input_tokens': 0}}},
            {
                'type': 'assistant',
                'message': {
                    'model': 'claude-opus-5-5',
                    'usage': {'input_tokens': 2, 'cache_creation_input_tokens': 35335, 'cache_read_input_tokens': 55509},
                },
            },
            {'type': 'assistant', 'message': {'model': 'claude-opus-5-5', 'usage': {'input_tokens': 99999}}},
        ]
        transcript.write_text('\n'.join(json.dumps(line) for line in lines) + '\n')
        done = self.run_it('--transcript', str(transcript))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('90,846', done.stdout)
        self.assertFalse(self.calls.exists(), 'reading a transcript starts no claude')

    def test_a_transcript_without_usage_is_an_error(self):
        transcript = self.root / 'empty.jsonl'
        transcript.write_text(json.dumps({'type': 'user', 'message': {'content': 'hi'}}) + '\n')
        done = self.run_it('--transcript', str(transcript))
        self.assertEqual(done.returncode, 1)
        self.assertIn('no model reply', done.stdout)


if __name__ == '__main__':
    unittest.main()
