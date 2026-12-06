"""The front desk's plain code (spec #509 ticket 8, ADR 0006): worker mail -> task, outbox cards -> Orca items, the owner's quick
reply -> approved:<gate>. The router extension (god/extensions/god-router.ts) only forwards text to bin/dispatch; no model reads it."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Optional

HEADER = re.compile(r'From:\s*(?P<from>.+?)\s*\((?P<type>[a-z_]+)\)')
DISPATCH = re.compile(r'\bctx_[0-9a-f]+\b')
PR = re.compile(r'(?:/pull/|\bPR\s*#?)(\d+)')
PAGE = re.compile(r'(~?/[^\s,]*review-staging/[^\s,]+)')
APPROVES = {'Go': None, 'Merge': None}          # a quick reply with one of these labels approves the card's gate


class OrcaItemError(Exception):
    pass


MAIL_START = re.compile(r'^─+\s*From:\s*\S.*\([a-z_]+\)\s*─*\s*$', re.M)     # Orca's header line, one per mail in a delivery
TRAILER = re.compile(r'^\[Agent mail\.', re.M)                                  # Orca's note after the last mail: not a mail


def split_mail(text: str) -> list:
    """One Orca delivery -> its mails, in order (sf#656): each runs from its header line to the line before the next. Orca's trailing
    note is dropped; text before the first header stays with the first mail. Text with no header (a nudge, the owner's words) is one piece."""
    starts = [m.start() for m in MAIL_START.finditer(text)]
    if not starts:
        return [text]
    cuts = [0, *starts[1:], len(text)]
    pieces = [text[a:b] for a, b in zip(cuts, cuts[1:])]
    last = TRAILER.search(pieces[-1], starts[-1] - cuts[-2])
    if last:
        pieces[-1] = pieces[-1][:last.start()]
    return pieces


def parse_mail(text: str) -> dict:
    """The type from the `──── From: x (<type>) ────` header; nudges have no header. Dispatch id, PR and review page from the body."""
    head = HEADER.search(text)
    kind = head.group('type') if head else ('nudge' if re.search(r'nudge', text, re.I) else 'text')
    pr, page = PR.search(text), PAGE.search(text)
    return {'type': kind, 'dispatch': next(iter(DISPATCH.findall(text)), None), 'pr': pr.group(1) if pr else None,
            'review-page': page.group(1) if page else None}


def owning(tasks, dispatch: Optional[str]):
    for task in tasks:
        for ref in task.workers:
            if dispatch and ref.dispatch == dispatch:
                return task, ref
    return None, None


# ---- cards -> Orca items --------------------------------------------------------------------------------------------------------

def orca(*args) -> str:
    done = subprocess.run(['orca', *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise OrcaItemError(f'orca {" ".join(args[:3])}: {done.stderr.strip()}')
    return done.stdout + done.stderr


def _items(state: Path) -> dict:
    path = state / 'items.json'
    return json.loads(path.read_text()) if path.exists() else {}


def _save_items(state: Path, items: dict):
    (state / 'items.json').write_text(json.dumps(items, indent=1, sort_keys=True) + '\n')


def item_for(state: Path, task_id: str, title: str) -> str:
    """One Orca item per task, titled with the task title (spec: Cards)."""
    items = _items(state)
    if task_id not in items:
        out = json.loads(orca('bot', 'item', 'add', '--title', title, '--json'))
        found = out.get('number') or out.get('id') or (out.get('item') or {}).get('number') or (out.get('item') or {}).get('id')
        if found is None:
            raise OrcaItemError(f'orca bot item add gave no item number: {out}')
        items[task_id] = str(found)
        _save_items(state, items)
    return items[task_id]


def post(state: Path, errors: Optional[list] = None, notes_only: bool = False) -> list:
    """Post every outbox card not yet posted, word for word. Returns [(task, item, tip)]; a card is marked posted by its hash.
    With `errors`, a card Orca refuses ("Only a bot writes items") is appended there as (task, why) and stays unposted for the next
    call; without it the error is raised. notes_only: a card that asks something or names a gate stays in the outbox as the dispatcher's own
    record and is never posted (#605: every owner decision is a Chrome page, never a Needs-you card)."""
    posted = state / 'posted'
    posted.mkdir(parents=True, exist_ok=True)
    done = []
    for path in sorted((state / 'outbox').glob('*.json')):
        raw = path.read_text()
        mark = posted / path.name
        digest = hashlib.sha256(raw.encode()).hexdigest()
        if mark.exists() and mark.read_text() == digest:
            continue
        card = json.loads(raw)
        if notes_only and (card.get('asks') or card.get('gate')):
            continue
        try:
            item = item_for(state, card['task'], card['title'])
            out = _put(card, item)
        except OrcaItemError as err:
            if errors is None:
                raise
            errors.append((card['task'], str(err)))
            continue
        mark.write_text(digest)
        done.append((card['task'], item, 'Tip:' in out and out[out.index('Tip:'):].strip() or None))
    return done


def _put(card: dict, item: str) -> str:
    context = card['context'] + ''.join(f'\n{r}' for r in card.get('refs', []))
    files = [x for f in card.get('files', []) for x in ('--file', f)]
    if card.get('asks'):
        ask = card['asks'][0]
        opts = [x for o in ask['options'] for x in ('--option', f'{o["label"]} | {o["detail"]}')]
        out = orca('bot', 'item', 'set', item, '--status', 'needs-you', '--comment', context, '--ask', ask['question'], *opts,
                   '--recommended', str(ask.get('recommended', 0) + 1), *files)
    elif card.get('gate'):      # a gate card with no questions ("Grill ready": one line and the page link, ADR 0020)
        out = orca('bot', 'item', 'set', item, '--status', 'needs-you', '--comment', context, *files)
    else:
        out = orca('bot', 'item', 'comment', item, '--comment', context, *files)
    return out


# ---- the owner's reply -> approve -----------------------------------------------------------------------------------------------

def task_of_item(state: Path, item: str) -> Optional[str]:
    return next((t for t, n in _items(state).items() if n == str(item)), None)


def option_for(card: dict, answer: str) -> Optional[str]:
    """The card option an answer names: its label, with Orca's " (recommended)" or the " | detail" after it dropped. None = free text."""
    said = re.sub(r'\s*\(recommended\)\s*$', '', answer.split(' | ')[0].strip(), flags=re.I).strip().lower()
    for ask in card.get('asks', []):
        for opt in ask['options']:
            if opt['label'].lower() == said:
                return opt['label']
    return None
