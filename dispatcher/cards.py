"""The card outbox: one JSON file per task that the front desk posts word for word. Limits are Orca's own lint (docs/research/
orca-dispatcher-facts-261204.md): question 140 characters ending in ?, context 300 characters and 5 lines, no ids or hashes."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import fmt

MAX_QUESTION, MAX_CONTEXT, MAX_LINES = 140, 300, 5


class CardError(Exception):
    pass


def lint(card: dict, limits: fmt.Limits = fmt.Limits()) -> list:
    return fmt.check_card(card, limits)


def name_repo(value, repo: str):
    """A bare #N in a card (an issue title or a worker's words: "PR #1185") is the task's own repo's number, so the card names it
    (carehub#1185) instead of refusing and raising the tick (#643: carehub#1190's title)."""
    name = repo.split('/')[-1]
    if isinstance(value, str):
        return fmt.BARE_NUMBER.sub(lambda m: name + m.group(0), value)
    if isinstance(value, list):
        return [name_repo(v, repo) for v in value]
    if isinstance(value, dict):
        return {k: name_repo(v, repo) for k, v in value.items()}
    return value


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def shown_title(task, limit: int) -> str:
    """The task title as a card shows it (#647): the repo named on a bare #N, paths, hashes and ids replaced by '…', then clipped,
    so naming never pushes the text past its limit and a title like #646's (a ~/.orca path) never refuses the card."""
    return clip(scrub(name_repo(task.title, task.repo)), limit)


def gate_card(task, gate: str) -> dict:
    """The tracer's card: one confirm ask for the gate (the grill round, the prototype preview, or the review page)."""
    verbs = {'grill': ('Start work on', 'Go | start the build as the issue says', 'Change | reply with what to change'),
             'prototype': ('Build', 'Go | the preview is right, build it', 'Change | send the prototype back'),
             'merge': ('Merge', 'Merge | merge the reviewed PR', 'Send back | the worker fixes it first')}
    if gate == 'grill':     # ADR 0020: one line and the page link; the questions live on the page
        return {'task': task.id, 'title': shown_title(task, 200), 'gate': gate, 'context': f'Grill ready: {shown_title(task, 150)}',
                'asks': [], 'files': [], 'refs': refs(task, first=task.artifacts.get('grill-page'))}
    verb, go, change = verbs[gate]
    ask = {'question': _fit(verb, task),
           'options': [dict(zip(('label', 'detail'), o.split(' | '))) for o in (go, change, 'Hold | not now')], 'recommended': 0}
    session = f'\nSession to open: {task.session_name(task.primary)}' if task.primary else ''
    return {'task': task.id, 'title': shown_title(task, 200), 'gate': gate, 'context': f'{shown_title(task, 150)}\nStep: {gate}.{session}',
            'asks': [ask], 'files': [], 'refs': refs(task)}


def rework_card(task, reasons: tuple) -> dict:
    """#559: the task stopped after max_rework returns. What failed each time, then Send back / Hold / Close."""
    shown = ''.join(f'\n- {clip(scrub(r.splitlines()[0]), 70)}' for r in reasons[-3:])
    ask = {'question': _fit('Send back or close', task),
           'options': [{'label': 'Send back', 'detail': 'the count starts again'}, {'label': 'Hold', 'detail': 'leave it stopped'},
                       {'label': 'Close', 'detail': 'drop the task'}], 'recommended': 0}
    head = (f'Stopped, {reasons[-1][len("spend: "):]}' if reasons and reasons[-1].startswith('spend: ')
            else f'Stopped after {len(reasons)} tries')
    return {'task': task.id, 'title': shown_title(task, 200), 'gate': 'rework',
            'context': f'{head}: {shown_title(task, 80)}{shown}', 'asks': [ask], 'files': [], 'refs': refs(task)}


def refs(task, first=None) -> list:
    out = ([first] if first else []) + [f'https://github.com/{task.repo}/issues/{task.number}']
    if task.artifacts.get('pr'):
        out.append(f'https://github.com/{task.repo}/pull/{task.artifacts["pr"]}')
    if task.artifacts.get('review-page'):
        out.append(task.artifacts['review-page'])
    return out


def _fit(verb: str, task) -> str:
    room = MAX_QUESTION - len(verb) - 4
    return f'{verb} "{shown_title(task, room)}"?'


def path_for(outbox: Path, task, kind: str = '') -> Path:
    return Path(outbox) / f'{task.repo.replace("/", "__")}-{task.number}{"-" + kind if kind else ""}.json'


def clear(outbox: Path, task) -> None:
    """Drop the task's gate card: its open questions were answered (on the card or typed in the session), so they are replaced."""
    path_for(outbox, task).unlink(missing_ok=True)


def clear_rework(outbox: Path, task) -> None:
    path_for(outbox, task, 'rework').unlink(missing_ok=True)


def scrub(text: str) -> str:
    return fmt.PATH.sub('…', fmt.HASH.sub('…', text))


def stuck_card(task, ref, machine: str, prompt: str) -> dict:
    """The card for a worker parked on a prompt only the owner can answer (trust, sign-in, permission, a menu)."""
    shown = clip(' / '.join(l.strip() for l in scrub(prompt).splitlines() if l.strip()), 160)
    ask = {'question': 'A worker is waiting on a prompt. What now?',
           'options': [{'label': 'Open session', 'detail': 'answer the prompt there'},
                       {'label': 'Stop worker', 'detail': 'I will restart it myself'}, {'label': 'Hold', 'detail': 'not now'}],
           'recommended': 0}
    return {'task': task.id, 'title': shown_title(task, 200), 'gate': 'stuck',
            'context': f'{shown_title(task, 80)}\nWorker {ref.role} on {machine} shows: {shown}\nSession to open: {task.session_name(ref)}',
            'asks': [ask], 'files': [], 'refs': [f'https://github.com/{task.repo}/issues/{task.number}']}


def report_card(task, text: str, report_file: Path) -> dict:
    """A relayed worker report: the first line is the card, the full report is attached as a file, refs come from the Refs: line."""
    body, refs = fmt.split_refs(text)
    first = next(l.strip() for l in body.splitlines() if l.strip())
    return {'task': task.id, 'title': shown_title(task, 200), 'gate': None, 'context': clip(first, MAX_CONTEXT), 'asks': [],
            'files': [str(report_file)], 'refs': [r.strip() for r in refs.split(':', 1)[1].split(',')] if refs else []}


def write(outbox: Path, task, card: dict, limits: fmt.Limits = fmt.Limits(), kind: str = '') -> bool | list[str]:
    """Write the card: True written, False when the same card is already there. A card Orca's lint would flag is not written and
    its reasons come back as a list, never raised (#647: a refused card stopped the tick before the owner's page opened)."""
    card = name_repo(card, task.repo)
    problems = lint(card, limits)
    if problems:
        return problems
    path = path_for(outbox, task, kind)
    text = json.dumps(card, indent=1, sort_keys=True) + '\n'
    if path.exists() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


def prune(outbox: Path, open_tasks) -> list:
    """Audit B6 (owner, 6 Dec 2026): the owner decides on Chrome pages, never cards; a card left for a task that is closed is removed."""
    keep = {f'{t.repo.replace("/", "__")}-{t.number}' for t in open_tasks}
    repos = {t.repo.replace("/", "__") for t in open_tasks}
    gone = []
    for f in sorted(Path(outbox).glob('*.json')) if Path(outbox).is_dir() else []:
        m = re.match(r'(.+?-\d+)(?:-[a-z]+)?\.json$', f.name)
        if m and m.group(1).rsplit('-', 1)[0] in repos and m.group(1) not in keep:
            f.unlink(missing_ok=True)
            gone.append(f.name)
    return gone
