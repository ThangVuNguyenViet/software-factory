"""The waiting list and Orca's Needs you are one list (owner, 6 Dec 2026). The waiting list (askpage.waiting: gate pages and ask pages)
is the source; each entry is mirrored to its task's Orca item as Needs you with one line and the page link, and leaves Needs you in the
next sync once the page is answered. Only a bot's own process writes its items, so this module only plans: `dispatch needs-you --plan`
prints the operations, GOD's router extension runs them with the orca CLI from GOD's Pi process on a watch of the waiting list (no chat
message, no model turn; owner, 6 Dec 2026) and reports back with `dispatch needs-you --applied`."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from . import askpage, frontdesk

NUDGE = 'nudge: needs-you sync'      # the retired automation's prompt; GOD's router drops a leftover one


def _path(state) -> Path:
    return Path(state) / 'needs-you.json'


def mirrored(state) -> dict:
    try:
        return json.loads(_path(state).read_text())
    except (OSError, ValueError):
        return {}


def _base(state) -> str:
    try:
        return json.loads((Path(state) / 'ask-server.json').read_text()).get('url', '')
    except (OSError, ValueError):
        return ''


def line(entry: dict) -> str:
    """One line, ADR 0016: what waits, never the question list (the page holds the content)."""
    if entry.get('machine'):        # #767: nothing to answer; says what is dark and that it heals by itself
        return f'{entry.get("title", "A machine is not reachable")}: {entry.get("what", "")}'[:200]
    what = entry.get('what') or 'your answer'
    title = (entry.get('title') or '').strip()
    text = f'Waiting on you: {what}' + (f' for "{title[:70]}"' if title and title != what else '') + '. Open the page to answer.'
    return text[:200]


def desired(state) -> dict:
    out = {}
    base = _base(state)
    for e in askpage.waiting(state)['items']:
        url = e.get('url') or ''
        if url.startswith('ask/'):
            url = base + url
        elif e.get('machine'):
            url = base           # the waiting-list page, which shows the machine at the top
        out[e['key']] = {'key': e['key'], 'task': e.get('task') or _task_of_ask(state, e['key']), 'title': e.get('title', ''),
                         'line': line(e), 'url': url}
    return out


def _task_of_ask(state, ask_id: str) -> Optional[str]:
    try:
        return json.loads(askpage.path(state, ask_id).read_text()).get('task')
    except (OSError, ValueError, AttributeError):
        return None


def plan(state) -> list:
    """[{op: open|close, key, item?, task?, title?, line?, url?}]: open what waits and is not mirrored yet, close what is mirrored and no
    longer waits. A task's item comes from frontdesk's items.json; an entry with no item yet gets one (op add first, by the router)."""
    want, have = desired(state), mirrored(state)
    items = frontdesk._items(Path(state))
    ops = []
    for key, e in want.items():
        if key in have:
            continue
        item = items.get(e['task']) if e['task'] else items.get(key)
        ops.append({'op': 'open', **e, 'item': item, 'item_key': e['task'] or key})
    for key, row in have.items():
        if key not in want:
            ops.append({'op': 'close', 'key': key, 'item': row.get('item'), 'task': row.get('task')})
    return ops


def pending(state) -> bool:
    return bool(plan(state))


def applied(state, results: list) -> dict:
    """Record what the router did: [{op, key, item, task, ok}]. A failed op stays planned for the next sync."""
    have = mirrored(state)
    items = frontdesk._items(Path(state))
    done = 0
    for r in results:
        if not r.get('ok'):
            continue
        done += 1
        if r['op'] == 'open':
            have[r['key']] = {'item': str(r['item']), 'task': r.get('task'), 'at': time.time()}
            items.setdefault(r.get('item_key') or r.get('task') or r['key'], str(r['item']))
        elif r['op'] == 'close':
            have.pop(r['key'], None)
    _path(state).write_text(json.dumps(have, indent=1, sort_keys=True) + '\n')
    frontdesk._save_items(Path(state), items)
    return {'applied': done, 'mirrored': len(have)}
