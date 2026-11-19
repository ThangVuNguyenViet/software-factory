"""Writes the UI reviewer's answer to ui-review.md in the report and checks it with review/ui-review.mjs for this head: its disposition
(ship, fix or recapture) decides whether the page is built. A review that does not hold (wrong commit, a pair with no verdict, a
disposition its findings do not give) fails the step with every reason."""

import json
import sys
from pathlib import Path

from common import PIN, answer, git, run, state

given = state()
report = Path(given['report'])
(report / 'ui-review.md').write_text(given['ui_review_md'].strip() + '\n')
done = run(
    'node', str(PIN / 'review' / 'ui-review.mjs'), '--report', str(report), '--commit', git('rev-parse', 'HEAD'), '--json', check=False
)
if done.returncode != 0:
    sys.exit(f'ui-review.md does not hold: {done.stderr.strip()}')
answer(ui_review=json.loads(done.stdout)['disposition'])
