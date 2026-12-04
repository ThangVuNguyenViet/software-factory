"""The card outbox: one JSON file per task that the front desk posts word for word. Limits are Orca's own lint (docs/research/
orca-dispatcher-facts-261204.md): question 140 characters ending in ?, context 300 characters and 5 lines, no ids or hashes."""
from __future__ import annotations

import json
import re
from pathlib import Path

MAX_QUESTION, MAX_CONTEXT, MAX_LINES = 140, 300, 5
OPAQUE = re.compile(r'\b[0-9a-f]{12,}\b|\b(?:ctx|task|msg|run)_[0-9a-f]{6,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')


class CardError(Exception):
    pass


def lint(card: dict) -> list:
    problems = []
    context = card.get('context', '')
    if len(context) > MAX_CONTEXT:
        problems.append(f'context is {len(context)} characters (max {MAX_CONTEXT})')
    if len([l for l in context.splitlines() if l.strip()]) > MAX_LINES:
        problems.append(f'context is over {MAX_LINES} lines')
    texts = [context]
    for ask in card.get('asks', []):
        q = ask.get('question', '')
        if len(q) > MAX_QUESTION:
            problems.append(f'question is {len(q)} characters (max {MAX_QUESTION})')
        if not q.endswith('?'):
            problems.append('question does not end with ?')
        if not ask.get('options'):
            problems.append('ask has no options')
        elif not 0 <= ask.get('recommended', -1) < len(ask['options']):
            problems.append('ask has no recommended option')
        texts += [q] + [o.get('label', '') + ' ' + o.get('detail', '') for o in ask.get('options', [])]
    if any(OPAQUE.search(t) for t in texts):
        problems.append('an id or hash is in the text (put it on refs)')
    return problems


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


def path_for(outbox: Path, task) -> Path:
    return Path(outbox) / f'{task.repo.replace("/", "__")}-{task.number}.json'


def write(outbox: Path, task, card: dict) -> bool:
    """Write the card; False when the same card is already there. Refuses a card Orca's lint would flag."""
    problems = lint(card)
    if problems:
        raise CardError(f'{task.id}: ' + '; '.join(problems))
    path = path_for(outbox, task)
    text = json.dumps(card, indent=1, sort_keys=True) + '\n'
    if path.exists() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True
