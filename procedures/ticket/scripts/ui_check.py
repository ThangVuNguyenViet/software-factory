"""Writes the UI reviewer's answer to ui-review.md in the report and checks it with review/ui-review.mjs for this head: its disposition
(ship, fix or recapture) decides whether the page is built. A review that does not hold (wrong commit, a pair with no verdict, a
disposition its findings do not give) fails the step with every reason. A shipped review is kept with its pairs under the change id, so a
main merge that leaves the change and its screens alone carries them (sf#320)."""

import json
import os
import sys
from pathlib import Path

from common import PIN, WORKDIR, answer, base, git, run, state

sys.path.insert(0, str(PIN / 'libexec'))
import carry
import gate_ledger

given = state()
report = Path(given['report'])
(report / 'ui-review.md').write_text(given['ui_review_md'].strip() + '\n')
done = run(
    'node', str(PIN / 'review' / 'ui-review.mjs'), '--report', str(report), '--commit', git('rev-parse', 'HEAD'), '--json', check=False
)
if done.returncode != 0:
    sys.exit(f'ui-review.md does not hold: {done.stderr.strip()}')
disposition = json.loads(done.stdout)['disposition']
if disposition == 'ship':
    os.chdir(WORKDIR)
    carry.keep_ui(gate_ledger.change_of(base()), report, git('rev-parse', 'HEAD'))
answer(ui_review=disposition)
