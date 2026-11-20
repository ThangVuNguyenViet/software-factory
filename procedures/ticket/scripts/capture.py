"""The before/after captures, by the project's own command: ship.json `ui.capture`, run in the worktree with SHIP_REPORT (the report
folder, where it writes pairs/<pair>-before.png and -after.png) and SHIP_BASE, only when the change touches ship.json `ui.globs`.
Also the UI reviewer's brief, review/ui-review-brief.md from this pinned commit, with the pairs to open.

Skip unchanged (sf#320): when this change id (the PR's own diff) had its screens shipped by the UI reviewer on a merge base main has
since moved forward from, and main's move touches no `ui.globs` file, the pairs and the review are carried to this head (screens
`carried`, no capture and no reviewer). A move into `ui.globs` changes the before screens, so they are captured again."""

import json
import os
import subprocess
import sys
from pathlib import Path

from common import PIN, WORKDIR, answer, base, git, state

sys.path.insert(0, str(PIN / 'libexec'))
import carry
import gate_ledger

report = Path(state()['report'])
config_file = WORKDIR / 'ship.json'
ui = (json.loads(config_file.read_text()) if config_file.exists() else {}).get('ui') or {}
changed = git('-c', 'core.quotePath=false', 'diff', '--name-only', '--no-renames', f'{base()}...HEAD').splitlines()
touched = [path for path in changed if carry.ui_path(path, ui.get('globs'))]
os.chdir(WORKDIR)
change = gate_ledger.change_of(base())
earlier = carry.earlier_ui(change) if ui.get('capture') and touched else None
# A main move into ship.json may change the screens' globs or the capture itself, so it carries nothing.
if earlier and 'ship.json' not in earlier['moved'] and not any(carry.ui_path(path, ui.get('globs')) for path in earlier['moved']):
    pairs = carry.carry_ui(earlier, report, git('rev-parse', 'HEAD'), change['changeId'])
    answer(pairs=pairs, screens='carried', ui_brief='')
    sys.exit(0)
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
