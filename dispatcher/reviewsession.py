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
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from . import proc

GRACE_SECONDS = 300          # a page stays up this long after its answer, so "Handled" is read; then the tick stops its server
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


# ---- the grill-with-ui server and the info file that says it is up ----
def start_server(session: Path, own_home: bool = True) -> dict:
    """`server.mjs serve --detach`: prints the ready line with the page's url; reuses a server already up for this session. A design
    session under grill-with-ui's own home (own_home False) keeps that home."""
    from . import host
    env = host.server_env()  # the server would record this process's terminal over the worker's, and speak as this session
    if own_home:
        env['GRILL_HOME'] = str(Path(session).parent)
    done = subprocess.run([node(), str(grill_home() / 'server.mjs'), 'serve', '--session', str(session), '--detach'],
                          capture_output=True, text=True, check=False, env=env)
    for line in done.stdout.splitlines():
        try:
            got = json.loads(line)
        except ValueError:
            continue
        if got.get('type') == 'ready':
            return got
    raise RuntimeError(f'the review page server did not start: {(done.stderr or done.stdout).strip()[:300]}')


def _info(state: Path, task) -> Path:
    return Path(state) / 'review-serve' / f'{_slug(task)}.json'


def current(state: Path) -> list:
    """The review pages being served now: [{task, url, server_pid, head, page, session}] from the info files. An info file written
    before #717 names neither task nor session (and names its listener as pid): both are filled in from its name and head, and its
    listener is stopped and dropped from the file, so the tick handles that page's clicks alone."""
    out = []
    for f in sorted((Path(state) / 'review-serve').glob('*.json')):
        try:
            got = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not got.get('task'):
            slug, _, number = f.stem.rpartition('-')
            if not slug or not number.isdigit():
                continue
            got['task'] = f'{slug.replace("__", "/", 1)}#{number}'
        if not got.get('session') and got.get('head'):
            repo, _, number = got['task'].partition('#')
            got['session'] = str(session_dir(state, _Task(repo, number), got['head']))
        if got.get('pid'):
            if proc.alive(got['pid']) and int(got['pid']) != os.getpid():
                try:
                    os.kill(int(got['pid']), 15)
                except (OSError, ValueError):
                    pass
            got.pop('pid')
            _write(f, got)
        out.append(got)
    return out


class _Task:
    def __init__(self, repo: str, number):
        self.repo, self.number = repo, number


def ensure(state: Path, task, page: Path, head: str, hook: list, prepare: Optional[Callable[[Path], None]] = None) -> str:
    """The url of this task's review session at this head. When its server is not up, the session is made (kept when it exists), its
    on-send hook set (`hook` + the session folder), `prepare` run on it (the Open in Orca terminal) and the server started; a new head
    replaces the old session. No listener process (#717): the server runs the hook, the tick is the backstop."""
    info = _info(state, task)
    if info.exists():
        try:
            got = json.loads(info.read_text())
        except (OSError, ValueError):
            got = {}
        if got.get('head') == head and got.get('page') == str(page) and got.get('session') and proc.alive(got.get('server_pid')):
            return got['url']
        stop(state, task)
    session = create(state, task, page, head)
    set_hook(session, hook, {'kind': 'review', 'task': f'{task.repo}#{task.number}', 'head': head})
    if prepare:
        prepare(session)
    served = start_server(session)
    announce(state, task, served['url'], head, page, session)
    return served['url']


def announce(state: Path, task, url: str, head: str, page: Path, session: Path) -> None:
    info = _info(state, task)
    info.parent.mkdir(parents=True, exist_ok=True)
    try:
        server_pid = json.loads((Path(session) / 'server.json').read_text()).get('pid')
    except (OSError, ValueError):
        server_pid = None
    _write(info, {'task': f'{task.repo}#{task.number}', 'url': url, 'server_pid': server_pid, 'head': head, 'page': str(page),
                  'session': str(session)})


def stop(state: Path, task) -> bool:
    """End the task's review page. A page answered in the last GRACE_SECONDS keeps its server, so the owner reads "Handled"; the tick's
    `reap` stops it after that. An info file from before #717 also names its listener process, which is stopped."""
    info = _info(state, task)
    if not info.exists():
        return False
    try:
        got = json.loads(info.read_text())
    except (OSError, ValueError):
        got = {}
    if got.get('pid') and proc.alive(got['pid']) and int(got['pid']) != os.getpid():     # a listener started before #717
        try:
            os.kill(int(got['pid']), 15)
        except (OSError, ValueError, TypeError):
            pass
    session = got.get('session')
    if not session or not (_answered_lately(Path(session)) or busy(Path(session))):
        if session:
            kill_server(Path(session))
        elif got.get('server_pid') and proc.alive(got['server_pid']):
            try:
                os.kill(int(got['server_pid']), 15)
            except (OSError, ValueError, TypeError):
                pass
    info.unlink(missing_ok=True)
    return True


def _answered_lately(session: Path, now: Optional[float] = None) -> bool:
    try:
        done = read_state(session).get('finished') or {}
    except (OSError, ValueError):
        return False
    return bool(done) and (now or time.time()) - float(done.get('ts') or 0) < GRACE_SECONDS


def serves(session: Path) -> Optional[int]:
    """The pid of the server that answers for this session now (server.json's pid alive and its url naming this session), else None:
    a pid reused by another process is never killed."""
    try:
        got = json.loads((Path(session) / 'server.json').read_text())
    except (OSError, ValueError):
        return None
    if not proc.alive(got.get('pid')):
        return None
    try:
        parts = urllib.parse.urlsplit(got['url'])
        probe = urllib.parse.urlunsplit((parts.scheme, parts.netloc, '/listener', parts.query, ''))
        with urllib.request.urlopen(probe, timeout=3) as r:
            if os.path.realpath(str(json.loads(r.read().decode() or '{}').get('session') or '')) == os.path.realpath(str(session)):   # /var is /private/var
                return int(got['pid'])
    except (OSError, ValueError, KeyError, urllib.error.URLError):
        return None
    return None


def kill_server(session: Path) -> None:
    pid = serves(Path(session))
    if pid:
        try:
            os.kill(pid, 15)
        except OSError:
            pass


# ---- the page link that never dies (owner, 9 Dec 2026: "all five item page links are dead") ----
# A page's own url names its grill-with-ui server's port, and that server stops when the page is answered and its task leaves the gate
# (`reap`, `stop`), or dies with the Mac's sleep. Needs you kept the port link, so every item whose page had finished linked a dead port.
# The item now links the dispatcher's ask server (`page/<root>/<session>`, its port and token kept across restarts), which serves the
# session again on its old port when nothing answers, and the tick leaves a page opened that way up for REVIVE_KEEP.
REVIVE_KEEP = 3600
REVIVED_FILE = 'revived'


def grill_sessions() -> Path:
    return Path(os.environ.get('GRILL_SESSIONS') or Path.home() / '.grill-with-ui' / 'sessions')


def _roots(state: Path) -> dict:
    return {'r': Path(state) / 'review-sessions', 'a': Path(state) / 'ask-sessions', 'g': grill_sessions()}


def stable_path(state: Path, session) -> Optional[str]:
    """'page/<root>/<session under it>' for a session this Mac can serve again, else None (a session on another machine)."""
    if not session:
        return None
    here = Path(os.path.realpath(str(session)))
    for key, root in _roots(state).items():
        try:
            rel = here.relative_to(os.path.realpath(str(root)))
        except ValueError:
            continue
        if rel.parts and _state_file(here).exists():
            return f'page/{key}/' + '/'.join(urllib.parse.quote(p) for p in rel.parts)
    return None


def resolve(state: Path, path: str) -> Optional[Path]:
    """The session folder a 'page/...' path names, only inside the page roots and only a real session (its state.json)."""
    key, _, rest = urllib.parse.unquote(path).partition('/')
    root = _roots(state).get(key)
    if root is None or not rest:
        return None
    base = os.path.realpath(str(root))
    session = Path(os.path.realpath(os.path.join(base, rest)))
    if not str(session).startswith(base + os.sep) or not _state_file(session).exists():
        return None
    return session


def revive(session: Path, now: Optional[float] = None) -> str:
    """The url of the session's page, served again (on its last port, grill-with-ui's own choice) when nothing answers for it; the page
    is marked revived so the tick's `reap` leaves it up for REVIVE_KEEP. Raises RuntimeError when the server does not start."""
    session = Path(session)
    (session / REVIVED_FILE).write_text(str(now or time.time()))
    if serves(session):
        return json.loads((session / 'server.json').read_text())['url']
    under_grill = str(os.path.realpath(str(session))).startswith(os.path.realpath(str(grill_sessions())) + os.sep)
    return start_server(session, own_home=not under_grill)['url']


def _revived_lately(session: Path, now: float) -> bool:
    try:
        return now - float((Path(session) / REVIVED_FILE).read_text() or 0) < REVIVE_KEEP
    except (OSError, ValueError):
        return False


def linked_ports() -> set:
    """Ports of the local pages any open Orca item of GOD or Factory links (owner, 9 Dec 2026: "making sure that there is no one sweeping
    an on going in progress server"). Orca cannot say: every page counts as linked, so nothing is stopped this tick."""
    import re
    import subprocess
    ports = set()
    for bot in ('GOD', 'Factory'):
        try:
            got = subprocess.run(['orca', 'bot', 'item', 'list', '--bot', bot, '--json'], capture_output=True, text=True, timeout=30, check=False)
            items = json.loads(got.stdout)['result']['items']
        except Exception:  # noqa: BLE001 -- unknown: keep everything
            return {'*'}
        for item in items:
            if item.get('status') in ('done', 'cancelled'):
                continue
            text = ' '.join(str(item.get(k) or '') for k in ('question', 'description'))
            ports |= {int(m) for m in re.findall(r'(?:localhost|127\.0\.0\.1):(\d+)', text)}
    return ports


def _port(session: Path):
    try:
        return int(json.loads((session / 'server.json').read_text()).get('url', '').rsplit(':', 1)[1].split('/')[0])
    except Exception:  # noqa: BLE001
        return None


def reap(state: Path, keep: set, now: Optional[float] = None, linked=frozenset()) -> list:
    """Stop the page servers no one needs (the tick): a session under review-sessions/ or ask-sessions/ that is not in `keep`, once its
    answer is over GRACE_SECONDS old. A session in `keep` stays up even when answered: a review page whose task is still at the merge gate
    (an approved merge waiting its turn) stays the owner's page until the task leaves the gate (carehub#1267, 8 Dec 2026: the page died
    5 minutes after Merge while the merge waited behind another PR, and Needs you still linked it). Returns the sessions stopped."""
    now = now or time.time()
    out = []
    for parent in ('review-sessions', 'ask-sessions'):
        for session in sorted((Path(state) / parent).glob('*')):
            if not (session / 'server.json').exists() or _answered_lately(session, now) or busy(session) or _revived_lately(session, now):
                continue
            if str(session) in keep or '*' in linked or _port(session) in linked:
                continue
            pid = serves(session)
            if pid:
                try:
                    os.kill(pid, 15)
                    out.append(str(session))
                except OSError:
                    pass
    return out


def merge_waits(state: Path, task, why: str) -> Optional[str]:
    """An approved merge waits (its turn, a stack base, failed merges): the task's review page answers again (served on its old port when
    its server died) and says why it waits, in place of a bare "Merging.". Returns the url, or None without a page. Never raises."""
    try:
        got = json.loads(_info(state, task).read_text())
        session = Path(got['session'])
        if not _state_file(session).exists():
            return None
        if not proc.alive(got.get('server_pid')):
            served = start_server(session)
            announce(state, task, served['url'], got.get('head') or '', Path(got.get('page') or ''), session)
            got['url'] = served['url']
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




# ---- while the PR is updated with main (ADR 0031, #709; owner 7 Dec 2026: Merge stays on, never pinned to a head) ----
UPDATING = 'Updating with main'


def live(state: Path, task) -> Optional[dict]:
    """The task's review page being served now: its info file (task, url, head, page, session) when its server is up, else None."""
    try:
        got = json.loads(_info(state, task).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or not got.get('session') or not proc.alive(got.get('server_pid')):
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
