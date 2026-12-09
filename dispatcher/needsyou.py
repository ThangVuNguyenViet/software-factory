"""What a Needs-you item says and links (owner, 6 Dec 2026): one line per waiting page and its fixed address, each task's refs (its live
session and PR, sf#786, written by the tick to task-links.json) and the decisions posted on its item (sf#818). Which items open, move or
close is the minute check's (dispatcher/minute.py, ADR 0046): it reads the facts each minute, so nothing here mirrors Orca's list."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Optional

from . import askpage, frontdesk, ledger



def line(entry: dict) -> str:
    """One line, ADR 0016: what waits, never the question list (the page holds the content)."""
    what = entry.get('what') or 'your answer'
    title = (entry.get('title') or '').strip()
    if entry.get('kind') == 'stuck':        # nothing to answer: the task is stuck, and the line says why (sf#898)
        return ((f'Stuck: "{title[:60]}". ' if title else 'Stuck. ') + what)[:280]     # the night watch's sentence whole
    text = f'Waiting on you: {what}' + (f' for "{title[:70]}"' if title and title != what else '') + '. Open the page to answer.'
    return text[:200]


PAGES = 'http://localhost:8765'      # the one page server (ADR 0046; owner, 9 Dec 2026: every owner link on localhost:8765)


def page_link(entry: dict, task: Optional[str]) -> str:
    """The fixed address of the page on the one page server: its task's page, or the question page. '' for a page with neither."""
    if entry.get('ask') or (entry.get('url') or '').startswith('ask/'):
        return f'{PAGES}/{entry["url"].rstrip("/")}/' if entry.get('url') else ''
    gate = (entry.get('key') or '').split(':', 1)[0]
    if task and '#' in task and gate in ('grill', 'merge', 'prototype'):
        return f'{PAGES}/w/{task.replace("#", "/")}/{gate}/'
    if entry.get('session') and entry.get('key'):       # a page a session put up with no gate behind it (`dispatch page`)
        return f'{PAGES}/page/{urllib.parse.quote(entry["key"], safe="")}/'
    return ''


def _task_of_ask(state, ask_id: str) -> Optional[str]:
    try:
        return json.loads(askpage.path(state, ask_id).read_text()).get('task')
    except (OSError, ValueError, AttributeError):
        return None


def refs(task) -> list:
    """What links a task's item to its session thread and PR, like an item in default Orca (owner, 7 Dec 2026: item 284 for carehub#1238
    showed only GOD's Home Chat): dispatch:<the live design session or implementor> and pr:<repo#n>. A lost worker's replacement is
    appended after it with the same role (sf#702), so the newest ref of the primary's kind is the live one."""
    out = []
    primary = task.primary
    if primary is not None:
        design = primary.role in ledger.DESIGN_ROLES
        same = [w for w in task.workers if (w.role in ledger.DESIGN_ROLES) == design and (design or w.role == primary.role)
                and w.dispatch != ledger.PENDING]
        if same:
            out.append(f'dispatch:{same[-1].dispatch}')
    if task.artifacts.get('pr'):
        out.append(f'pr:{task.repo}#{task.artifacts["pr"]}')
    return out


def _links_path(state) -> Path:
    return Path(state) / 'task-links.json'


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def write_links(state, tasks) -> None:
    """The tick writes each task's refs; GOD's router watches the file and links what is new (plan). The same tick writes each task's
    decisions (write_events), which the plan posts on the task's item."""
    want = {t.id: refs(t) for t in tasks if refs(t)}
    if _read(_links_path(state)) != want:
        Path(state).mkdir(parents=True, exist_ok=True)
        _links_path(state).write_text(json.dumps(want, indent=1, sort_keys=True) + '\n')
    write_events(state, tasks)


# ---- the item is the task's thread (owner, 7 Dec 2026, sf#818) ---------------------------------------------------------------------

def _events_path(state) -> Path:
    return Path(state) / 'task-events.json'


def _posts_path(state) -> Path:
    return Path(state) / 'item-posts.json'


def rounds(task) -> list:
    """(key, line) for each grill round the owner answered in full on the task's grill page, read from its session (grill-with-ui's
    state.json): 'Round 2 answered: you chose B for q3'. A session on another machine, or none, gives nothing."""
    folder = task.artifacts.get('grill-session')
    try:
        questions = json.loads((Path(folder).expanduser() / 'state.json').read_text()).get('questions', []) if folder else []
    except (OSError, ValueError, AttributeError):
        return []
    by_round = {}
    for q in questions:
        by_round.setdefault(q.get('round') or 1, []).append(q)
    out = []
    for n in sorted(by_round):
        qs = by_round[n]
        if not all(q.get('status') == 'answered' and isinstance(q.get('answer'), dict) for q in qs):
            continue
        parts = [_said(q) for q in qs]
        out.append((f'round:{n}:' + '|'.join(parts), f'Round {n} answered: ' + ', '.join(parts) + '.'))
    return out


def _said(q: dict) -> str:
    a = q['answer']
    if a.get('kind') == 'accept':
        return f'you took the recommendation for {q["id"]}'
    if a.get('kind') == 'option':
        return f'you chose {" and ".join(a.get("options") or [a.get("option") or "?"])} for {q["id"]}'
    return f'you wrote your own answer for {q["id"]}'


def write_events(state, tasks) -> None:
    """task-events.json: {task: [[key, line], ...]}, the decisions to post on each task's item. A decision not posted yet is kept when
    its task leaves the list (closed at its merge), so a merge noted by `note` is still posted. The first write after install marks what
    is already on the issues as posted: those decisions are history, never a flood of comments on every open item."""
    old, posted, items = _read(_events_path(state)), _read(_posts_path(state)), frontdesk._items(Path(state))
    want = {t.id: [list(e) for e in (*t.events, *rounds(t))] for t in tasks}
    for task_id, events in old.items():
        have = {e[0] for e in want.get(task_id, [])}
        done = set(posted.get(str(items.get(task_id)), []))
        left = [e for e in events if e[0] not in have and e[0] not in done]
        if left and (task_id in want or task_id in items):
            want.setdefault(task_id, []).extend(left)
    want = {k: v for k, v in want.items() if v}
    Path(state).mkdir(parents=True, exist_ok=True)
    if not _posts_path(state).exists():
        seed = {}
        for task_id, events in want.items():
            if items.get(task_id):
                seed[str(items[task_id])] = [e[0] for e in events]
        _posts_path(state).write_text(json.dumps(seed, indent=1, sort_keys=True) + '\n')
    if old != want:
        _events_path(state).write_text(json.dumps(want, indent=1, sort_keys=True) + '\n')


def note(state, task_id: str, key: str, line: str) -> None:
    """A decision the dispatcher carried out that the issue will not show the next tick (the merge closes it): posted like the rest."""
    events = _read(_events_path(state))
    if key not in {e[0] for e in events.get(task_id, [])}:
        events.setdefault(task_id, []).append([key, line])
        Path(state).mkdir(parents=True, exist_ok=True)
        _events_path(state).write_text(json.dumps(events, indent=1, sort_keys=True) + '\n')


def _posts(state, items: dict) -> list:
    """[{op: post, item, task, key, line}]: each decision not yet posted on its task's item, oldest first. A task with no item yet keeps
    its decisions until one is opened for it."""
    posted = _read(_posts_path(state))
    ops = []
    for task_id, events in sorted(_read(_events_path(state)).items()):
        item = items.get(task_id)
        if not item:
            continue
        done = set(posted.get(str(item), []))
        ops += [{'op': 'post', 'item': str(item), 'task': task_id, 'key': key, 'line': line} for key, line in events if key not in done]
    return ops


def posts(state) -> list:
    """The decisions not yet posted on their tasks' items (GOD's router posts them with the minute check's plan)."""
    return _posts(state, frontdesk._items(Path(state)))


def applied(state, results: list) -> dict:
    """Record the posts the router made: [{op, item, key, ok}]. A failed post stays planned for the next minute."""
    posted = _read(_posts_path(state))
    done = 0
    for r in results:
        if r.get('op') == 'post' and r.get('ok') and r.get('item'):
            keys = posted.setdefault(str(r['item']), [])
            if r['key'] not in keys:
                keys.append(r['key'])
            done += 1
    if posted:
        _posts_path(state).write_text(json.dumps(posted, indent=1, sort_keys=True) + '\n')
    return {'applied': done}
