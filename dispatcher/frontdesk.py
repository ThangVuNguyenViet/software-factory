"""The front desk's plain code (spec #509 ticket 8, ADR 0006): worker mail -> task, and the task -> Orca item map that the Needs-you
mirror (needsyou.py) keeps. The owner decides on pages, never on an item (#646). The router extension (god/extensions/god-router.ts)
only forwards text to bin/dispatch; no model reads it."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

HEADER = re.compile(r'From:\s*(?P<from>.+?)\s*\((?P<type>[a-z_]+)\)')
DISPATCH = re.compile(r'\bctx_[0-9a-f]+\b')
PR = re.compile(r'(?:/pull/|\bPR\s*#?)(\d+)')
PAGE = re.compile(r'(~?/[^\s,]*review-staging/[^\s,]+)')


MAIL_START = re.compile(r'^─+\s*From:\s*\S.*\([a-z_]+\)\s*─*\s*$', re.M)     # Orca's header line, one per mail in a delivery
TRAILER = re.compile(r'^\[Agent mail\.', re.M)                                  # Orca's note after the last mail: not a mail


def split_mail(text: str) -> list:
    """One Orca delivery -> its mails, in order (sf#656): each runs from its header line to the line before the next. Orca's trailing
    note is dropped; text before the first header stays with the first mail. Text with no header (a nudge, the owner's words) is one piece."""
    return split_delivery(text)[0]


def split_delivery(text: str) -> tuple:
    """split_mail's mails and Orca's trailing `[Agent mail. ...]` note apart ('' when there is none), so the mails left for GOD's model
    can be handed on with the note that tells it how to answer them (sf#655)."""
    starts = [m.start() for m in MAIL_START.finditer(text)]
    if not starts:
        return [text], ''
    cuts = [0, *starts[1:], len(text)]
    pieces = [text[a:b] for a, b in zip(cuts, cuts[1:])]
    last = TRAILER.search(pieces[-1], starts[-1] - cuts[-2])
    footer = ''
    if last:
        pieces[-1], footer = pieces[-1][:last.start()], pieces[-1][last.start():]
    return pieces, footer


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


# ---- task -> Orca item --------------------------------------------------------------------------------------------------------

def _items(state: Path) -> dict:
    path = state / 'items.json'
    return json.loads(path.read_text()) if path.exists() else {}


def _save_items(state: Path, items: dict):
    (state / 'items.json').write_text(json.dumps(items, indent=1, sort_keys=True) + '\n')
