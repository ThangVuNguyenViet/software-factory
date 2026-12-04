"""A worker's question that lands in the loop terminal's Orca mail is never read by a person. Each round the loop reads that mail
(`orca orchestration check`) and relays every question to GOD's chat as a card (#597). Plain code, no model call."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

from . import cards, frontdesk, ledger

TYPES = 'ask,escalation,decision_gate'     # mail that needs a person; worker_done and heartbeats are the router's


def read_mail() -> list:
    done = subprocess.run(['orca', 'orchestration', 'check', '--types', TYPES, '--json'], capture_output=True, text=True, check=False)
    if done.returncode:
        return []
    try:
        data = json.loads(done.stdout)
    except ValueError:
        return []
    found = (data.get('result') or data) if isinstance(data, dict) else data
    return found.get('messages', []) if isinstance(found, dict) else found if isinstance(found, list) else []


def _text(msg: dict) -> str:
    parts = [msg.get('subject'), msg.get('body'), msg.get('question'), (msg.get('payload') or {}).get('question') if isinstance(msg.get('payload'), dict) else None]
    return ' '.join(str(p) for p in parts if p).strip()


def relay(config, state: Path, mail: Optional[list] = None) -> list:
    """Write one outbox card per question; returns [(task id, first line)]. A question from a worker no task owns goes on a card for the home repo."""
    mail = read_mail() if mail is None else mail
    tasks = ledger.load(config.repos, config) if mail else []
    out = []
    for msg in mail:
        if not isinstance(msg, dict):
            continue
        text = _text(msg)
        ctx = frontdesk.DISPATCH.search(json.dumps(msg))
        task, ref = frontdesk.owning(tasks, ctx.group(0) if ctx else None)
        task = task or SimpleNamespace(repo=config.home_repo, number=0, id=f'{config.home_repo}#0', title='Worker question')
        first = re.sub(r'\s+', ' ', text)[:200] or 'A worker asked a question.'
        who = f'{ref.role} worker' if ref else 'a worker'
        card = {'task': task.id, 'title': task.title, 'gate': None,
                'context': cards.clip(f'Question from {who}: {cards.scrub(first)}\nIt was sent to the loop, which no person reads. Answer on the grill or review page.', cards.MAX_CONTEXT),
                'asks': [], 'files': [], 'refs': [f'https://github.com/{task.repo}/issues/{task.number}'] if task.number else []}
        kind = f'ask-{msg.get("id") or hashlib.sha1(first.encode()).hexdigest()[:10]}'
        cards.write(state / 'outbox', task, card, kind=kind)
        out.append((task.id, first))
    return out
