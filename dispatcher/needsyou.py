"""The waiting list and Orca's Needs you are one list (owner, 6 Dec 2026). The waiting list (askpage.waiting: gate pages and ask pages)
is the source; each entry is mirrored to its task's Orca item as Needs you with one line and the page link, and leaves Needs you in the
next sync once the page is answered. Only a bot's own process writes its items, so this module only plans: `dispatch needs-you --plan`
prints the operations, GOD's router extension runs them with the orca CLI from GOD's Pi process on a watch of the waiting list (no chat
message, no model turn; owner, 6 Dec 2026) and reports back with `dispatch needs-you --applied`. The same sync links each task's item to
its live session and PR (sf#786): the tick writes task-links.json, the plan links what an item does not show yet."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from . import askpage, frontdesk, ledger, reviewsession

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
    what = entry.get('what') or 'your answer'
    title = (entry.get('title') or '').strip()
    if entry.get('kind') == 'stuck':        # nothing to answer: the task is stuck, and the line says why (sf#898)
        return ((f'Stuck: "{title[:60]}". ' if title else 'Stuck. ') + what)[:280]     # the night watch's sentence whole
    text = f'Waiting on you: {what}' + (f' for "{title[:70]}"' if title and title != what else '') + '. Open the page to answer.'
    return text[:200]


def _sessions_by_url(state) -> dict:
    """The review pages served now, url -> session folder (a merge gate's waiting entry names only its url)."""
    try:
        return {r['url']: r['session'] for r in reviewsession.current(Path(state)) if r.get('url') and r.get('session')}
    except (OSError, ValueError, KeyError):
        return {}


def lasting(state, url: str, session=None, base: str = '', by_url: Optional[dict] = None) -> str:
    """The link that goes on the item: the ask server's page/... link for a page this Mac can serve again, so the link outlives the page's
    own server (owner, 9 Dec 2026: items 364-370 linked ports nothing listened on); else the page's url as it is."""
    if not base:
        return url
    if url.startswith('ask/'):
        return base + url
    rel = reviewsession.stable_path(Path(state), session or (by_url or {}).get(url))
    return base + rel if rel else url


def desired(state) -> dict:
    out = {}
    base = _base(state)
    by_url = _sessions_by_url(state)
    for e in askpage.waiting(state)['items']:
        if e.get('sent'):       # the owner sent on its page: it waits on the worker or GOD, not on him (owner, 8 Dec 2026)
            continue
        url = lasting(state, e.get('url') or '', e.get('session'), base, by_url)
        out[e['key']] = {'key': e['key'], 'task': e.get('task') or _task_of_ask(state, e['key']), 'title': e.get('title', ''),
                         'line': line(e), 'url': url}
    return out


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


def _linked_path(state) -> Path:
    return Path(state) / 'item-links.json'


def _refused_path(state) -> Path:
    return Path(state) / 'item-links-refused.json'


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


def _finished_path(state) -> Path:
    return Path(state) / 'task-finished.json'


def _done_path(state) -> Path:
    return Path(state) / 'item-done.json'


def finish(state, task_id: str, line: str) -> None:
    """The task is over (merged, or closed on the owner's answer): its items leave In progress in the next sync (item 361, paino#204:
    merged, yet its items stayed In progress with the closed worker's 'failed' as the only state they showed)."""
    finished = _read(_finished_path(state))
    if finished.get(task_id) != line:
        finished[task_id] = line
        Path(state).mkdir(parents=True, exist_ok=True)
        _finished_path(state).write_text(json.dumps(finished, indent=1, sort_keys=True) + '\n')


def _dones(state, items: dict) -> list:
    """[{op: done, item, task, line}]: each item of a finished task ('a/b#7', 'merge:a/b#7', ...) not closed yet, once per item."""
    record = _read(_done_path(state))
    finished, closed, tries = _read(_finished_path(state)), set(record.get('items', [])), record.get('refused', {})
    ops, seen = [], set()
    for key, item in sorted(items.items()):
        task_id = key.split(':', 1)[-1]
        if task_id in finished and str(item) not in closed and str(item) not in seen and tries.get(str(item), 0) < GIVE_UP:
            seen.add(str(item))
            ops.append({'op': 'done', 'key': key, 'item': str(item), 'task': task_id, 'line': finished[task_id]})
    return ops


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


def plan(state) -> list:
    """[{op: open|link|close, key, item?, task?, title?, line?, url?, links?}]: open what waits and is not mirrored yet, link an item to
    its task's refs it does not show yet (refs), close what is mirrored and no longer waits. A task's item comes from frontdesk's
    items.json; an entry with no item yet gets one (op add first, by the router)."""
    want, have = desired(state), mirrored(state)
    items = frontdesk._items(Path(state))
    links, linked, refused = _read(_links_path(state)), _read(_linked_path(state)), _read(_refused_path(state))
    ops = []
    for key, e in want.items():
        if key in have:
            continue
        item = items.get(e['task']) if e['task'] else items.get(key)
        ops.append({'op': 'open', **e, 'item': item, 'item_key': e['task'] or key,
                    'links': _todo(links.get(e['task'] or _task_of_key(key, links)), item, linked, refused)})
    opening = {o['item_key'] for o in ops}
    for item_key, item in items.items():      # an item already open: link what is new, a fresh worker after a lost one (sf#702)
        task_id = _task_of_key(item_key, links)
        new = _todo(links.get(task_id), item, linked, refused)
        if new and item_key not in opening:
            ops.append({'op': 'link', 'item': str(item), 'item_key': item_key, 'task': task_id, 'links': new})
    sent = {e['key']: e['sent'] for e in askpage.waiting(state)['items'] if e.get('sent')}
    for key, row in have.items():
        if key not in want:
            ops.append({'op': 'close', 'key': key, 'item': row.get('item'), 'task': row.get('task'),
                        **({'note': f'Sent on the page; waiting on {sent[key]}.'} if key in sent else {})})
    return ops + _posts(state, items) + _dones(state, items)      # the merge line is posted before the item closes


def _task_of_key(key: str, links: dict) -> Optional[str]:
    """A gate page's item is keyed by its page ('grill:<task>', 'merge:<task>'; item 284 for carehub#1238), a task's by its id."""
    return key if key in links else key.split(':', 1)[-1] if key.split(':', 1)[-1] in links else None


GIVE_UP = 3      # a ref Orca refused this many times for an item (a worker it does not know) is not tried again


def _new(want, done) -> list:
    return [r for r in (want or []) if r not in (done or [])]


def _todo(want, item, linked: dict, refused: dict) -> list:
    tried = refused.get(str(item), {})
    return [r for r in _new(want, linked.get(str(item))) if tried.get(r, 0) < GIVE_UP]


def pending(state) -> bool:
    return bool(plan(state))


def applied(state, results: list) -> dict:
    """Record what the router did: [{op, key, item, task, ok, linked, unlinked}]. A failed op stays planned for the next sync; so does a link
    that failed under an open that worked (it is not in `linked`)."""
    have = mirrored(state)
    items = frontdesk._items(Path(state))
    linked, refused = _read(_linked_path(state)), _read(_refused_path(state))
    posted = _read(_posts_path(state))
    record = _read(_done_path(state))
    closed, tries = record.get('items', []), record.get('refused', {})
    done = 0
    for r in results:
        for ref in r.get('unlinked') or []:
            counts = refused.setdefault(str(r['item']), {})
            counts[ref] = counts.get(ref, 0) + 1
        got = r['linked'] if 'linked' in r else (r.get('links') if r.get('ok') else None)    # no `linked`: an op that worked linked all
        if r.get('item') and got:
            item = str(r['item'])
            linked[item] = linked.get(item, []) + _new(got, linked.get(item))
        if not r.get('ok'):
            if r['op'] == 'done' and r.get('item'):      # an item Orca will not close (closed by hand, deleted) is tried GIVE_UP times
                tries[str(r['item'])] = tries.get(str(r['item']), 0) + 1
            continue
        done += 1
        if r['op'] == 'open':
            have[r['key']] = {'item': str(r['item']), 'task': r.get('task'), 'at': time.time()}
            items.setdefault(r.get('item_key') or r.get('task') or r['key'], str(r['item']))
        elif r['op'] == 'close':
            have.pop(r['key'], None)
        elif r['op'] == 'post' and r.get('item'):
            keys = posted.setdefault(str(r['item']), [])
            if r['key'] not in keys:
                keys.append(r['key'])
        elif r['op'] == 'done' and r.get('item') and str(r['item']) not in closed:
            closed.append(str(r['item']))
    if closed or tries:
        _done_path(state).write_text(json.dumps({'items': closed, 'refused': tries}, indent=1, sort_keys=True) + '\n')
    if posted:
        _posts_path(state).write_text(json.dumps(posted, indent=1, sort_keys=True) + '\n')
    _path(state).write_text(json.dumps(have, indent=1, sort_keys=True) + '\n')
    frontdesk._save_items(Path(state), items)
    for path, data in ((_linked_path(state), linked), (_refused_path(state), refused)):
        if data:
            path.write_text(json.dumps(data, indent=1, sort_keys=True) + '\n')
    return {'applied': done, 'mirrored': len(have)}
