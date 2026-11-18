"""bin/machine start-context sums a headless start's prompt tokens per setup. A fake `claude` on PATH stands in for the real one."""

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
        # Fewer tokens for each piece a setup removes, so every row differs.
        claude = fake / 'claude'
        claude.write_text(
            '#!/bin/sh\n'
            f'echo "$PWD $*" >> {self.calls}\n'
            'n=1000\n'
            'case "$*" in *strict-mcp-config*) n=$((n-100));; esac\n'
            'case "$*" in *disable-slash-commands*) n=$((n-200));; esac\n'
            'case "$*" in *setting-sources*) n=$((n-300));; esac\n'
            'echo "{\\"usage\\":{\\"input_tokens\\":2,\\"cache_creation_input_tokens\\":$n,\\"cache_read_input_tokens\\":10}}"\n'
        )
        claude.chmod(claude.stat().st_mode | stat.S_IEXEC)
        (self.root / 'hackathon').mkdir()
        (self.root / 'factory').mkdir()
        self.env = {
            **os.environ,
            'PATH': f'{fake}:/usr/bin:/bin',
            'HACKATHON': str(self.root / 'hackathon'),
            'SOFTWARE_FACTORY': str(self.root / 'factory'),
        }

    def run_it(self, *args):
        return subprocess.run(['python3', str(SCRIPT), *args], check=False, env=self.env, capture_output=True, text=True)

    def test_each_setup_sums_input_cache_write_and_cache_read(self):
        out = self.root / 'out.jsonl'
        done = self.run_it('--label', 'before', '--json', str(out))
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(out.read_text())
        self.assertEqual(result['label'], 'before')
        self.assertEqual(
            result['tokens'],
            {'hackathon': 1012, 'software-factory': 1012, 'empty': 1012, 'no-mcp': 912, 'no-skills': 712, 'project-only': 412},
        )
        calls = self.calls.read_text()
        self.assertIn('--model haiku', calls)
        self.assertIn(str(self.root / 'hackathon'), calls)

    def test_runs_report_the_median_and_setup_narrows(self):
        done = self.run_it('--runs', '3', '--setup', 'no-mcp')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('no-mcp', done.stdout)
        self.assertEqual(len(self.calls.read_text().splitlines()), 3)

    def test_a_reply_without_usage_is_an_error(self):
        (self.root / 'bin' / 'claude').write_text('#!/bin/sh\necho "{}"\n')
        done = self.run_it('--setup', 'empty')
        self.assertEqual(done.returncode, 1)
        self.assertIn('no usage in the reply', done.stdout)

    def test_an_unknown_setup_is_refused(self):
        done = self.run_it('--setup', 'nope')
        self.assertEqual(done.returncode, 2)
        self.assertIn('unknown setup', done.stderr)


if __name__ == '__main__':
    unittest.main()
