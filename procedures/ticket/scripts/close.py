"""The round's outcome from the keys it produced: reviewed (the page reached the owner), gate-failed or ui-fix, and what the owner does
next. A stopped round is never re-shipped on its own: the next round is a new run (sf#255 escalates a stopped one)."""

import json
from pathlib import Path

from common import answer, git, state


def failed_step(report):
    """Where the gate failed, its log and its last lines, from gate.json (sf#274), or '' when it names none."""
    try:
        gate = json.loads((Path(report) / 'gate.json').read_text())
    except (OSError, ValueError):
        return ''
    step = next((step for step in gate.get('steps', []) if step.get('exitCode')), None)
    if not step:
        return ''
    text = f' It failed at {step["step"]} (exit {step["exitCode"]})' + (f'; log {step["log"]}' if step.get('log') else '') + '.'
    return text + (f'\nLast lines of {step["step"]}:\n{step["tail"]}' if step.get('tail') else '')


given = state()
report, head = given['report'], git('rev-parse', 'HEAD')[:12]
if given.get('gate_result') == 'failed':
    answer(
        outcome='gate-failed',
        next=f'The gate failed on {head}: {report}/gate.json.{failed_step(report)}\nA fix and a new round start on your go.',
    )
elif given.get('ui_review') in ('fix', 'recapture'):
    answer(
        outcome='ui-fix', next=f'The UI review asks to {given["ui_review"]}: {report}/ui-review.md. A fix and a new round start on your go.'
    )
else:
    answer(outcome='reviewed', next=f'Review {given["page"]} and run its merge command, or ask for changes: they start a new round.')
