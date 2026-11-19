"""The before/after captures, by the project's own command: ship.json `ui.capture`, run in the worktree with SHIP_REPORT (the report
folder, where it writes pairs/<pair>-before.png and -after.png) and SHIP_BASE, only when the change touches ship.json `ui.globs`.
Also the UI reviewer's brief, review/ui-review-brief.md from this pinned commit, with the pairs to open."""

import fnmatch
import json
import os
import subprocess
import sys
from pathlib import Path

from common import PIN, WORKDIR, answer, base, git, state

report = Path(state()['report'])
config_file = WORKDIR / 'ship.json'
ui = (json.loads(config_file.read_text()) if config_file.exists() else {}).get('ui') or {}
changed = git('diff', '--name-only', f'{base()}...HEAD').splitlines()
touched = [path for path in changed if any(fnmatch.fnmatch(path, glob) for glob in ui.get('globs') or [])]
if ui.get('capture') and touched:
    done = subprocess.run(
        ui['capture'], shell=True, cwd=WORKDIR, check=False, capture_output=True, text=True,
        env={**os.environ, 'SHIP_REPORT': str(report), 'SHIP_BASE': base()},
    )  # fmt: skip
    if done.returncode != 0:
        sys.exit(f'ship.json ui.capture exited with {done.returncode}:\n{(done.stdout + done.stderr).strip()[-3000:]}')
pairs = sorted(path.name[: -len('-after.png')] for path in (report / 'pairs').glob('*-after.png')) if touched else []
brief = (PIN / 'review' / 'ui-review-brief.md').read_text() if pairs else ''
if pairs:
    brief += '\n\n## The pairs to open\n\n' + '\n'.join(f'- {report}/pairs/{pair}-before.png and {pair}-after.png' for pair in pairs)
answer(pairs=pairs, screens='captured' if pairs else 'none', ui_brief=brief)
