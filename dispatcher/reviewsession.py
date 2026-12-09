"""The merge decision is a grill-with-ui session in review mode (#610, ADR 0021): grill-with-ui's server shows the review artifact full
width in its own layout, with Merge / Send back / Hold (Pick this if), the per-question thread and the Open in Orca button, the same as
every other owner page. A click is handled by plain code, not an agent and not a listener process (#717): the page server runs the
session's on-send hook (`dispatch page-event <session>`) on every saved Send, and every tick handles any Send still past agent.handled,
so a crash only delays a click to the next tick. `handle_pending` reads events.jsonl and calls the dispatcher's own handlers
(answer_review, comment_on_review); the worker's replies reach the thread from the tick. No model call."""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Callable, Optional


HOOK_FILE = 'on-send.json'   # grill-with-ui runs this argv on every saved Send (#717)
WHO_FILE = 'dispatch.json'   # what the session is for: {"kind": "review", "task", "head"} or {"kind": "ask", "ask"}
HANDLING = set()             # sessions this process is handling a click on: a merge that click starts never stops their page
CHOICES = ('merge', 'send-back', 'hold')
KEYS = {'A': 'merge', 'B': 'send-back', 'C': 'hold'}
LETTER = {v: k for k, v in KEYS.items()}
QUESTION = 'q1'
ANCHOR = re.compile(r'^\[([^\]]{1,140})\] (.*)$', re.S)


def grill_home() -> Path:
    return Path(os.environ.get('GRILL_WITH_UI') or Path.home() / '.agents' / 'skills' / 'grill-with-ui')


def node() -> str:
    return os.environ.get('DISPATCH_NODE') or shutil.which('node') or '/opt/homebrew/bin/node'


def _now() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def _write(path: Path, obj) -> None:
    tmp = Path(f'{path}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(obj, indent=2) + '\n')
    tmp.replace(path)


# ---- the thread file: the dispatcher's record of the comments and the worker's replies (who: owner, worker, dispatcher) ----

def thread_load(path) -> list:
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return []


def thread_add(path, who: str, text: str, anchor: str = '', reply_to: Optional[int] = None) -> dict:
    msgs = thread_load(path)
    msg = {'id': len(msgs) + 1, 'who': who, 'text': text, 'anchor': anchor, 'at': time.strftime('%Y-%m-%dT%H:%M:%S')}
    if reply_to:
        msg['reply_to'] = reply_to
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    _write(Path(path), msgs + [msg])
    return msg


def split_anchor(text: str) -> tuple:
    """A comment typed on the page arrives as "[graph 1 node pin] why a pin?"; returns (anchor, text)."""
    m = ANCHOR.match(text.strip())
    return (m.group(1), m.group(2).strip()) if m else ('', text.strip())


def _state_thread(msgs: list) -> list:
    out = []
    for m in msgs:
        mine = m.get('who') == 'owner'
        text = f'[{m["anchor"]}] {m["text"]}' if mine and m.get('anchor') else m['text']
        out.append({'who': 'user' if mine else 'agent', 'text': text, 'at': m.get('at', '')})
    return out


# ---- the session folder ----
def _slug(task) -> str:
    return f'{task.repo.replace("/", "__")}-{task.number}'


def session_dir(state: Path, task, head: str) -> Path:
    return Path(state) / 'review-sessions' / f'{_slug(task)}-{head[:8]}'


def _state_file(session: Path) -> Path:
    return Path(session) / 'state.json'


def read_state(session: Path) -> dict:
    return json.loads(_state_file(session).read_text())


def patch_state(session: Path, fn: Callable[[dict], None]) -> dict:
    """The one writer of a page session's state.json (ADR 0034): read, change and write it under the session lock, so a stale copy is
    never written over another process's write (the page's hook, the tick, a hold). A caller that holds the lock already may call it."""
    with session_lock(session):
        st = read_state(session)
        fn(st)
        _write(_state_file(session), st)
        return st


def write_new_state(session: Path, st: dict) -> None:
    """The first write of a page session's state.json, under the session lock; a session another process created meanwhile is kept."""
    with session_lock(session):
        if not _state_file(session).exists():
            _write(_state_file(session), st)


def create(state: Path, task, page: Path, head: str) -> Path:
    """The session for this task's review page at this head: state.json with the one decision question, review/ linked to the page.
    An existing session is kept (its thread and answer state survive a listener restart)."""
    session = session_dir(state, task, head)
    if _state_file(session).exists():
        return session
    session.mkdir(parents=True, exist_ok=True)
    link = session / 'review'
    link.unlink(missing_ok=True)
    link.symlink_to(Path(page).resolve())
    now = _now()
    n = task.artifacts.get('pr', '')
    question = {
        'id': QUESTION, 'round': 1, 'title': f'Merge PR #{n}?' if n else 'Merge this PR?', 'status': 'open',
        'body': f'{task.title}\n\nThe review page is the head `{head[:8]}`; Merge is pinned to exactly that commit.',
        'rec': {'option': 'A', 'why': 'The page above is what the worker built for this head, and the merge is pinned to it.'},
        'options': [
            {'k': 'A', 'text': '**Merge** this head.'},
            {'k': 'B', 'text': '**Send back** to the worker with your comments.',
             'pickIf': 'something on the page is wrong or missing: write it in the discussion first, the worker gets every comment.'},
            {'k': 'C', 'text': '**Hold** the PR.', 'pickIf': 'you want to look again later: nothing merges and the worker is not told to change anything.'}],
        'deps': [], 'thread': [], 'durable': False, 'updated': False}
    write_new_state(session, {
        'topic': f'Review: {task.title}', 'intent': '', 'doc': '', 'project': task.repo, 'created': now,
        'agent': {'status': 'waiting', 'since': now, 'handled': 0}, 'terms': [],
        'review': {'title': f'PR #{n}' if n else task.title, 'version': head[:8], 'at': now}, 'questions': [question]})
    (session / 'events.jsonl').touch()
    return session


def record_terminal(session: Path, terminal: str, environment: str = '', cwd: str = '') -> None:
    """The Open in Orca button switches to this terminal (the primary worker's); a chat worker is not a terminal, so cwd names the worktree its chat lives in."""
    _write(Path(session) / 'orca.json', {'terminal': terminal, 'environment': environment, **({'cwd': cwd} if cwd else {})})


def events(session: Path) -> list:
    out = []
    try:
        lines = (Path(session) / 'events.jsonl').read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def sync_thread(session: Path, thread_file) -> bool:
    """Rebuild q1's thread in state.json from the thread file; True when it changed."""
    want = _state_thread(thread_load(thread_file))
    changed = []

    def fn(st):
        q = next(q for q in st['questions'] if q['id'] == QUESTION)
        if q.get('thread') != want:
            q['thread'] = want
            changed.append(1)
    st = read_state(session)
    q = next(q for q in st['questions'] if q['id'] == QUESTION)
    if q.get('thread') == want:
        return False
    patch_state(session, fn)
    return bool(changed)


def _mark_handled(session: Path, seq: int) -> None:
    def fn(st):
        st['agent']['handled'] = max(seq, int(st['agent'].get('handled') or 0))
        st['agent']['since'] = _now()
    patch_state(session, fn)


def _record_answer(session: Path, choice: str, message: str) -> None:
    def fn(st):
        q = next(q for q in st['questions'] if q['id'] == QUESTION)
        q['status'] = 'answered'
        q['answer'] = {'kind': 'option', 'option': LETTER[choice]}
        st['finished'] = {'at': _now(), 'ts': time.time(), 'note': message}
    patch_state(session, fn)


def handle(session: Path, ev: dict, thread_file, on_answer: Callable[[str, str], dict], on_comment: Callable[[str, str], dict]) -> bool:
    """One event from the page. Comments go to the worker (or, with a Send back in the same event, into the thread only: Send back
    carries every comment as its note). Returns True once an answer was accepted. The event is handled once, whatever happens."""
    seq = int(ev.get('seq') or 0)
    actions = [a for a in ev.get('actions') or [] if isinstance(a, dict)]
    answer = next((a for a in actions if a.get('type') == 'answer' and a.get('q') == QUESTION), None)
    choice = KEYS.get(str(answer.get('option'))) if answer else None
    if answer and not choice and answer.get('kind') == 'text' and str(answer.get('text') or '').strip():
        choice = 'send-back'            # a typed answer is a note for the worker
    for a in actions:
        if a.get('type') != 'thread' or a.get('q') != QUESTION or not str(a.get('text') or '').strip():
            continue
        anchor, text = split_anchor(str(a['text']))
        if choice == 'send-back':
            thread_add(thread_file, 'owner', text, anchor)
            continue
        got = on_comment(anchor, text)
        if not got.get('ok'):
            thread_add(thread_file, 'dispatcher', f'Not sent: {got.get("error") or "the worker could not be reached"}')
    done = False
    if choice:
        note = str(answer.get('text') or '') if answer.get('kind') == 'text' else ''
        got = on_answer(choice, note)
        if got.get('ok'):
            message = got.get('message') or 'Done.'
            thread_add(thread_file, 'dispatcher', message)
            _record_answer(session, choice, message)
            done = True
        else:
            thread_add(thread_file, 'dispatcher', got.get('error') or 'That did not go through.')
    sync_thread(session, thread_file)
    _mark_handled(session, seq)
    return done


def handle_pending(session: Path, thread_file, on_answer, on_comment, wait: bool = True) -> Optional[bool]:
    """Handle every Send past agent.handled, once each, in order. True once an answer was accepted (now or before). A Send that lands
    after the answer (a second click, a stale tab) is marked handled and changes nothing. With wait=False (the tick) a session another
    process is handling right now is left to it and None is returned."""
    with session_lock(session, wait) as got:
        if not got:
            return None
        HANDLING.add(str(session))
        try:
            return _handle_pending(session, thread_file, on_answer, on_comment)
        finally:
            HANDLING.discard(str(session))


def _handle_pending(session: Path, thread_file, on_answer, on_comment) -> bool:
    handled = int(read_state(session)['agent'].get('handled') or 0)
    for ev in events(session):
        seq = int(ev.get('seq') or 0)
        if seq <= handled or ev.get('type') != 'send':
            continue
        if read_state(session).get('finished'):
            _mark_handled(session, seq)
        else:
            handle(session, ev, thread_file, on_answer, on_comment)
        handled = seq
    return bool(read_state(session).get('finished'))


_HELD = {}       # (lock file, thread) -> [open file, depth]: the session locks this process holds


def _held_key(session: Path) -> tuple:
    return (str((Path(session) / 'handle.lock').resolve()), threading.get_ident())


class session_lock:
    """One writer per session at a time across processes (the page server's hook and the tick): flock on <session>/handle.lock.
    Re-entrant within one thread for a waiting writer (patch_state inside a caller that holds it already); another thread waits like a
    process. wait=False (the tick's backstop, busy) on a lock this thread holds returns False, as for another process's: a handler that
    runs the tick in-process never handles its own session a second time inside itself."""
    def __init__(self, session: Path, wait: bool = True):
        self.path, self.wait, self.key = Path(session) / 'handle.lock', wait, None

    def __enter__(self) -> bool:
        key = _held_key(self.path.parent)
        held = _HELD.get(key)
        if held and not self.wait:
            return False
        if held:
            held[1] += 1
            self.key = key
            return True
        f = open(self.path, 'w')
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if self.wait else fcntl.LOCK_NB))
        except BlockingIOError:
            f.close()
            return False
        _HELD[key] = [f, 1]
        self.key = key
        return True

    def __exit__(self, *exc) -> None:
        if self.key is None:
            return
        held = _HELD[self.key]
        held[1] -= 1
        if not held[1]:
            del _HELD[self.key]
            held[0].close()
        self.key = None


def sync_replies(session: Path, thread_file, pull: Optional[Callable[[], None]] = None, wait: bool = True) -> Optional[bool]:
    """Bring the worker's replies into the page's thread (pull() adds the ones on the issue to the thread file first), under the session
    lock: state.json and the thread file have one writer at a time, so a hook's answer written meanwhile is never overwritten. True when
    the thread changed; None when another process holds the session (wait=False, the tick: it comes back next tick)."""
    with session_lock(session, wait) as got:
        if not got:
            return None
        if pull is not None:
            pull()
        return sync_thread(session, thread_file)


def set_hook(session: Path, argv: list, who: dict) -> None:
    """The page server runs argv + [session] on every saved Send; who says what the session is for."""
    _write(Path(session) / HOOK_FILE, {'argv': [*map(str, argv), str(session)]})
    _write(Path(session) / WHO_FILE, who)


def busy(session: Path) -> bool:
    """A click on this session is being handled right now, in this process or another (its lock is held)."""
    if str(session) in HANDLING:
        return True
    if not Path(session).is_dir():
        return False
    with session_lock(session, wait=False) as got:
        return not got


def who(session: Path) -> dict:
    try:
        return json.loads((Path(session) / WHO_FILE).read_text())
    except (OSError, ValueError):
        return {}


# ---- the page: served by the one page server (dispatcher/pageserver.py, ADR 0046), never a server of its own ----
PAGES = os.environ.get('FACTORY_PAGES') or 'http://localhost:8765'


def page_url(task) -> str:
    return f'{PAGES}/w/{task.repo}/{task.number}/merge/'


def _info(state: Path, task) -> Path:
    return Path(state) / 'review-serve' / f'{_slug(task)}.json'


def current(state: Path) -> list:
    """The review pages waiting now: [{task, url, head, page, session}] from their info files."""
    out = []
    for f in sorted((Path(state) / 'review-serve').glob('*.json')):
        try:
            got = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if got.get('task') and got.get('session'):
            out.append(got)
    return out


class _Task:
    def __init__(self, repo: str, number):
        self.repo, self.number = repo, number


def ensure(state: Path, task, page: Path, head: str, hook: list, prepare: Optional[Callable[[Path], None]] = None) -> str:
    """The url of this task's review session at this head on the one page server. The session is made (kept when it exists at this
    head and page), its on-send hook set (`hook` + the session folder) and `prepare` run on it (the Open in Orca terminal); a new head
    replaces the old session. The page server runs the hook on every Send; the tick is the backstop."""
    info = _info(state, task)
    try:
        got = json.loads(info.read_text())
    except (OSError, ValueError):
        got = {}
    if got.get('head') == head and got.get('page') == str(page) and got.get('session') and _state_file(Path(got['session'])).exists():
        return page_url(task)
    session = create(state, task, page, head)
    set_hook(session, hook, {'kind': 'review', 'task': f'{task.repo}#{task.number}', 'head': head})
    if prepare:
        prepare(session)
    announce(state, task, page_url(task), head, page, session)
    return page_url(task)


def announce(state: Path, task, url: str, head: str, page: Path, session: Path) -> None:
    info = _info(state, task)
    info.parent.mkdir(parents=True, exist_ok=True)
    _write(info, {'task': f'{task.repo}#{task.number}', 'url': url, 'head': head, 'page': str(page), 'session': str(session)})


def stop(state: Path, task) -> bool:
    """End the task's review page: it leaves the list of pages served."""
    info = _info(state, task)
    if not info.exists():
        return False
    info.unlink(missing_ok=True)
    return True


def merge_waits(state: Path, task, why: str) -> Optional[str]:
    """An approved merge waits (its turn, a stack base, failed merges): the task's review page answers again (served on its old port when
    its server died) and says why it waits, in place of a bare "Merging.". Returns the url, or None without a page. Never raises."""
    try:
        got = json.loads(_info(state, task).read_text())
        session = Path(got['session'])
        if not _state_file(session).exists():
            return None
        text = f'Merge approved; not merged yet: {why}'

        def fn(st):
            if (st.get('finished') or {}).get('note') == text:
                return
            st['finished'] = {**(st.get('finished') or {}), 'note': text}
            q = next((q for q in st['questions'] if q['id'] == QUESTION), None)
            if q is not None:
                q.setdefault('thread', []).append({'who': 'agent', 'text': text, 'at': time.strftime('%Y-%m-%dT%H:%M:%S')})
        patch_state(session, fn)
        return got['url']
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return None


def _finished(session: Path) -> bool:
    try:
        return bool(read_state(session).get('finished'))
    except (OSError, ValueError):
        return False


# ---- while the PR is updated with main (ADR 0031, #709; owner 7 Dec 2026: Merge stays on, never pinned to a head) ----
UPDATING = 'Updating with main'


def live(state: Path, task) -> Optional[dict]:
    """The task's review page being served now: its info file (task, url, head, page, session) when its server is up, else None."""
    try:
        got = json.loads(_info(state, task).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or not got.get('session'):
        return None
    return got if _state_file(Path(got['session'])).exists() else None


def hold(state: Path, task, text: str) -> bool:
    """The PR went back to be updated with main: the open page says so at the top and Merge is off (only Send back and Hold stay) until
    the new head is verified. The page stays open (the tick keeps it, bin/dispatch tidy_pages). True when a live page was held."""
    got = live(state, task)
    if got is None:
        return False

    def fn(st):
        q = next(q for q in st['questions'] if q['id'] == QUESTION)
        if 'held' not in st:
            st['held'] = {'options': q['options'], 'rec': q.get('rec'), 'title': q.get('title'), 'body': q.get('body')}
        st['intent'] = f'{UPDATING}: {text}'
        q['title'] = f'{UPDATING}: PR #{task.artifacts.get("pr", "")}'.rstrip('#: ')
        # owner, 7 Dec 2026: Merge stays on; a conflict fix is no change, so Merge merges once the update lands
        q['rec'] = {'why': 'Merge still works: it merges as soon as the update with main lands.'}
    patch_state(Path(got['session']), fn)
    return True


def repin(state: Path, task, head: str) -> bool:
    """The updated head is verified and the PR's own change is the same (patch-id): Merge comes back on the same page, pinned to the new
    head (the session's dispatch.json, which the click handler answers at, and the info file). True when the live page was re-pinned."""
    got = live(state, task)
    if got is None:
        return False
    session = Path(got['session'])

    def fn(st):
        q = next(q for q in st['questions'] if q['id'] == QUESTION)
        held = st.pop('held', None) or {}
        q['options'] = held.get('options') or q['options']
        q['rec'] = held.get('rec') or q.get('rec')
        q['title'] = held.get('title') or q.get('title')
        q['body'] = (f'{task.title}\n\nUpdated with main; nothing else changed.')
        st['intent'] = ''
    patch_state(session, fn)
    _write(session / WHO_FILE, {**who(session), 'head': head})
    _write(_info(state, task), {**got, 'head': head})
    return True


def held(state: Path, task) -> bool:
    """The live page is held for an update with main."""
    got = live(state, task)
    try:
        return got is not None and 'held' in read_state(Path(got['session']))
    except (OSError, ValueError):
        return False
