"""A ship step for the detach tests: `step.py`, detached as bin/ship detaches, prints a line on each stream, writes its pid to
STEP_MARKER, waits for STEP_RELEASE (at most 60 s, so a broken test leaves nothing running), prints `done` and exits STEP_CODE."""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2].parent / 'libexec'))
import shiprun

shiprun.detach('test step')
print('out line', flush=True)
print('err line', file=sys.stderr, flush=True)
Path(os.environ['STEP_MARKER']).write_text(str(os.getpid()))
release, end = Path(os.environ['STEP_RELEASE']), time.time() + 60
while not release.exists() and time.time() < end:
    time.sleep(0.05)
print('done', flush=True)
sys.exit(int(os.environ.get('STEP_CODE', '7')))
