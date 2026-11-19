"""The round's report folder (one per head, under `ship path`), the diff, its stat and commits, and handoff.json: everything a fresh
reviewer gets besides the ticket, and nothing of the builder's conversation."""

import json
from pathlib import Path

from common import answer, base, git, ship, state, ticket_key

given = state()
head = git('rev-parse', 'HEAD')
report = Path(ship('path').stdout.strip()) / head[:12]
report.mkdir(parents=True, exist_ok=True)
compared = base()
ship('diff', '--report', str(report), '--base', compared)
stat = (report / 'diffstat.txt').read_text().strip() if (report / 'diffstat.txt').exists() else ''
commits = (report / 'commits.txt').read_text().strip() if (report / 'commits.txt').exists() else ''
handoff = {
    'ticket': ticket_key(given['ticket']),
    'summary': given['summary'],
    'head': head,
    'base': compared,
    'branch': git('branch', '--show-current'),
}
(report / 'handoff.json').write_text(json.dumps(handoff, indent=1))
answer(report=str(report), diff=f'Diff against {compared} ({report}/diff.patch):\n{stat}\n\nCommits:\n{commits}')
