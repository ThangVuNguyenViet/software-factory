"""The ticket loop runs on the Mac under macOS's /usr/bin/python3 (3.9; the Merge button that fires it, launchd/dev.dartdesk.merge-button.plist), not the gate's
Python. PR 70 used `datetime.UTC` (3.11+), so on_github.py stopped importing and every loop run failed. This imports
each loop script with the runner's Python."""

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'loop' / 'scripts'
PLIST = ROOT / 'launchd' / 'dev.dartdesk.merge-button.plist'
RUNNER_PYTHON = '/usr/bin/python3'
# Modules that run their step on import; they are only compiled.
STEPS = {'sweep', 'dispatch', 'needs_review', 'housekeep'}


@unittest.skipUnless(Path(RUNNER_PYTHON).exists() and shutil.which(RUNNER_PYTHON), 'no /usr/bin/python3 here')
class RunsOnTheRunnersPython(unittest.TestCase):
    def test_the_merge_button_runs_the_loop_with_this_python(self):
        self.assertIn(f'<string>{RUNNER_PYTHON}</string>', PLIST.read_text())

    def test_every_loop_script_imports_or_compiles_on_it(self):
        for script in sorted(SCRIPTS.glob('*.py')):
            if script.stem.startswith('test_'):
                continue
            code = (
                f'import {script.stem}' if script.stem not in STEPS else f'compile(open({str(script)!r}).read(), {script.name!r}, "exec")'
            )
            done = subprocess.run([RUNNER_PYTHON, '-c', code], cwd=SCRIPTS, text=True, capture_output=True, check=False)
            self.assertEqual(done.returncode, 0, f'{script.name}: {done.stderr.strip()[-400:]}')


if __name__ == '__main__':
    unittest.main()
