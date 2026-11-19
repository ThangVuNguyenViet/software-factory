"""The round's outcome from the keys it produced: reviewed (the page reached the owner), gate-failed or ui-fix, and what the owner does
next. A stopped round is never re-shipped on its own: the next round is a new run (sf#255 escalates a stopped one)."""

from common import answer, git, state

given = state()
report, head = given['report'], git('rev-parse', 'HEAD')[:12]
if given.get('gate_result') == 'failed':
    answer(outcome='gate-failed', next=f'The gate failed on {head}: {report}/gate.json. A fix and a new round start on your go.')
elif given.get('ui_review') in ('fix', 'recapture'):
    answer(
        outcome='ui-fix', next=f'The UI review asks to {given["ui_review"]}: {report}/ui-review.md. A fix and a new round start on your go.'
    )
else:
    answer(outcome='reviewed', next=f'Review {given["page"]} and run its merge command, or ask for changes: they start a new round.')
