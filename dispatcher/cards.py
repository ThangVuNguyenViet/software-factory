"""The card outbox: one JSON file per task that the front desk posts word for word. Limits are Orca's own lint (docs/research/
orca-dispatcher-facts-261204.md): question 140 characters ending in ?, context 300 characters and 5 lines, no ids or hashes."""
from __future__ import annotations

import json
from pathlib import Path

from . import fmt

MAX_QUESTION, MAX_CONTEXT, MAX_LINES = 140, 300, 5


class CardError(Exception):
    pass


def lint(card: dict, limits: fmt.Limits = fmt.Limits()) -> list:
    return fmt.check_card(card, limits)


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def gate_card(task, gate: str) -> dict:
    """The tracer's card: one confirm ask for the gate (the grill round, the prototype preview, or the review page)."""
    verbs = {'grill': ('Start work on', 'Go | start the build as the issue says', 'Change | reply with what to change'),
             'prototype': ('Build', 'Go | the preview is right, build it', 'Change | send the prototype back'),
             'merge': ('Merge', 'Merge | merge the reviewed PR', 'Send back | the worker fixes it first')}
    verb, go, change = verbs[gate]
    ask = {'question': _fit(verb, task.title),
           'options': [dict(zip(('label', 'detail'), o.split(' | '))) for o in (go, change, 'Hold | not now')], 'recommended': 0}
    return {'task': task.id, 'title': task.title, 'gate': gate, 'context': f'{clip(task.title, 200)}\nStep: {gate}.',
            'asks': [ask], 'files': [], 'refs': refs(task)}


def refs(task) -> list:
    out = [f'https://github.com/{task.repo}/issues/{task.number}']
    if task.artifacts.get('pr'):
        out.append(f'https://github.com/{task.repo}/pull/{task.artifacts["pr"]}')
    if task.artifacts.get('review-page'):
        out.append(task.artifacts['review-page'])
    return out


def _fit(verb: str, title: str) -> str:
    room = MAX_QUESTION - len(verb) - 4
    return f'{verb} "{clip(title, room)}"?'


def path_for(outbox: Path, task, kind: str = '') -> Path:
    return Path(outbox) / f'{task.repo.replace("/", "__")}-{task.number}{"-" + kind if kind else ""}.json'


def report_card(task, text: str, report_file: Path) -> dict:
    """A relayed worker report: the first line is the card, the full report is attached as a file, refs come from the Refs: line."""
    body, refs = fmt.split_refs(text)
    first = next(l.strip() for l in body.splitlines() if l.strip())
    return {'task': task.id, 'title': task.title, 'gate': None, 'context': clip(first, MAX_CONTEXT), 'asks': [],
            'files': [str(report_file)], 'refs': [r.strip() for r in refs.split(':', 1)[1].split(',')] if refs else []}


def write(outbox: Path, task, card: dict, limits: fmt.Limits = fmt.Limits(), kind: str = '') -> bool:
    """Write the card; False when the same card is already there. Refuses a card Orca's lint would flag."""
    problems = lint(card, limits)
    if problems:
        raise CardError(f'{task.id}: ' + '; '.join(problems))
    path = path_for(outbox, task, kind)
    text = json.dumps(card, indent=1, sort_keys=True) + '\n'
    if path.exists() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True
