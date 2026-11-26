"""Pane Approvals cards, shared by the steps that ask the owner on them (grill-cards, sf#362; matt-batch decide, one card per PR).

    ask(card_args) -> result     one card, answered
    split(items) -> [[...]]      ⌈N/4⌉ cards of 2 to 4 (`notify --questions` takes 2 to 4)
    short(text, limit)           one line, cut with … (Pane refuses a title over 160 characters)
    picks(result, count)         the label picked for each question
    notes(result)                the note and any typed reply, as a list

`runpane notify` waits for the owner up to Pane's own limit, so a call has no timeout of ours. `waiting` goes on with --resume;
Pane giving up after a wait (unavailable after waiting) posts the card again, never drops it. Unavailable at once (Approvals
off, Pane not running, no result printed) raises Unavailable, which the step answers with its typed fallback; `ok: false` raises
Refused: the owner never saw the card, and the card is wrong, not Approvals off. PANE_RUNPANE_BIN names runpane (the tests use
a fake). The module parses on Python 3.9 (macOS's /usr/bin/python3).
"""

import json
import math
import os
import subprocess

PER_CARD = 4  # notify --questions takes 2 to 4
TITLE_MAX = 150  # Pane refuses a title over 160 characters


class Unavailable(Exception):
    """Notify went away; `record` holds what the step had answered before it did."""

    def __init__(self, why, record=None):
        super().__init__(why)
        self.record = record


class Refused(Exception):
    """Pane refused the card (`ok: false`): the owner never saw it, so it is not an answer."""


def runpane_bin():
    return os.environ.get('PANE_RUNPANE_BIN') or 'runpane'


def notify(*args):
    done = subprocess.run([runpane_bin(), 'notify', *args, '--json'], capture_output=True, text=True, check=False)
    try:
        result = json.JSONDecoder().raw_decode(done.stdout.lstrip())[0]
    except ValueError:
        raise Unavailable(f'runpane notify printed no result: {(done.stderr or done.stdout).strip()[-500:]}') from None
    if not isinstance(result, dict):
        raise Unavailable(f'runpane notify printed {json.dumps(result)[:300]}')
    if result.get('ok') is False or result.get('error'):
        error = result.get('error')
        why = (error.get('message') or error.get('code')) if isinstance(error, dict) else error
        raise Refused(f'Pane refused the card: {why or json.dumps(result)}')
    return result


def ask(card_args):
    """One card, answered. Waiting resumes; Pane giving up after a wait posts the card again; unavailable at once is Unavailable."""
    while True:
        result, waited = notify(*card_args), False
        while result.get('waiting') and result.get('id'):
            waited = True
            result = notify('--resume', str(result['id']))
        if result.get('unavailable'):
            if waited:
                print('Pane stopped waiting on the card; posting it again')
                continue
            reason = result['unavailable'] if isinstance(result['unavailable'], str) else ''
            raise Unavailable(reason or result.get('next') or 'notify is unavailable')
        return result


def split(items):
    """⌈N/4⌉ cards, as even as possible, so no card of a bigger set holds one item alone."""
    if not items:
        return []
    count = math.ceil(len(items) / PER_CARD)
    base, extra = divmod(len(items), count)
    cards, start = [], 0
    for k in range(count):
        size = base + (1 if k < extra else 0)
        cards.append(items[start : start + size])
        start += size
    return cards


def short(text, limit=TITLE_MAX):
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + '…'


def typed(result):
    """The owner typed a reply in the card's box instead of picking: its text is a note, never a pick."""
    return 'reply' in result


def picks(result, count):
    """The label picked for each question; a typed reply without picks leaves them empty."""
    given = result.get('answers') if isinstance(result.get('answers'), list) else result.get('picks')
    if isinstance(given, list):
        labels = [p if isinstance(p, str) else (p or {}).get('label') or (p or {}).get('answer') or '' for p in given]
    elif result.get('answer') and not typed(result):
        labels = [result['answer']]
    else:
        labels = []
    return (labels + [''] * count)[:count]


def notes(result):
    return [text.strip() for text in (result.get('note'), result.get('reply')) if isinstance(text, str) and text.strip()]
