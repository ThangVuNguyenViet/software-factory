"""Text the owner types in a task's Needs-you item reaches the task's worker (owner, 7 Dec 2026, sf#818, option A). The router hands the
items mail Orca sends GOD to `dispatch item-reply`, which runs `relay`: plain code, no model call. A comment on a task's item goes to the
task's live worker (the design session or the implementor) as a message; at the merge gate it is a comment on the review page, which
the worker answers on the page's thread. The text is never read for a decision: "merge" or "approve" typed there is only a message, and
the gates stay buttons on the pages. A task with no live worker gets one line back on its item saying which step holds it."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import frontdesk, ledger, needsyou, workers

# "- item 326 "<title>": commented (event e4509):" then the text between <<< and >>>; an answer to the item's question reads the same
ENTRY = re.compile(r'^- item (\d+) "[^\n]*?": (?:commented|answered your question \S+) \(event (\w+)\):\n<<<\n(.*?)\n>>>', re.M | re.S)
SEEN_KEEP = 500


def _seen_path(state) -> Path:
    return Path(state) / 'item-replies.json'


def entries(mail: str) -> list:
    """[(item, event, text)]: what the owner wrote in the mail, oldest first. Moves and status changes carry no text and are left out."""
    return [(m.group(1), m.group(2), m.group(3).strip()) for m in ENTRY.finditer(mail)]


def task_of_item(state, item: str, tasks):
    """The task whose item this is: items.json keys a task's item by its id, a gate page's by '<gate>:<task>', an ask's by its id."""
    by_id = {t.id: t for t in tasks}
    for key, number in frontdesk._items(Path(state)).items():
        if str(number) != str(item):
            continue
        for task_id in (key, key.split(':', 1)[-1], needsyou._task_of_ask(state, key)):
            if task_id in by_id:
                return by_id[task_id]
    return None


def no_worker_line(task) -> str:
    return f'No session works on this task now. Its step: {task.step.replace("-", " ")}.'


def relay(state, mail: str, tasks, deliver) -> dict:
    """{'handled', 'replies': [{item, text}]}. deliver(task, text) -> {'ok', 'error'?} sends the text to the task's live worker. handled is
    false when a comment is on an item no task owns (GOD's own items): that mail goes on to GOD as before."""
    try:
        seen = json.loads(_seen_path(state).read_text())
    except (OSError, ValueError):
        seen = []
    found = entries(mail)
    handled, replies = bool(found), []
    for item, event, text in found:
        task = task_of_item(state, item, tasks)
        if task is None:
            handled = False
            continue
        if event in seen:           # Orca may mail the same event again after a crash
            continue
        seen.append(event)
        ref = task.primary if task.primary and task.primary.dispatch != ledger.PENDING else None
        got = deliver(task, text) if ref is not None else {'ok': False}
        if got.get('ok'):
            continue
        why = str(got.get('error') or '')
        gone = ref is None or not why or workers.GONE.search(why)
        replies.append({'item': str(item), 'text': no_worker_line(task) if gone else f'Not delivered to the session ({why[:120]}). Write it again in a minute.'})
    Path(state).mkdir(parents=True, exist_ok=True)
    _seen_path(state).write_text(json.dumps(seen[-SEEN_KEEP:]) + '\n')
    return {'handled': handled, 'replies': replies}
