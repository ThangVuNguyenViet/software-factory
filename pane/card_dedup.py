"""One open card per question per Session (owner, 2026-11-26: two panels posted the identical Carehub grill card 160 s apart, and
the person closed one). Every card software-factory posts goes through once(): cards.ask (notify), cards.relay (a Session worker's
blocked report), and through them review_card.post, proposals, grill-cards, next_work and the unblocker's grill cards.

    key(title, choices=None, questions=None) -> str   the normalised title plus each question's title and its answer labels, in order
    session_of(env, args=()) -> id | None             the Session a card is filed under: the orchestrator's own, the worker's
                                                      (PANE_SESSION_DIR), or the one it names (--about-session)
    open_cards(session, env) -> [(id, key)]          the Session's open cards, read from Pane's approvals ledger (any panel, any
                                                      process): state `waiting`, connected to that Session
    once(session, title, choices, questions, post, env, log) -> post() | {'duplicate': id}

once() holds a per-Session lock (flock on <locks>/<session>.lock) around the check and a pending marker, so two processes cannot
both decide to post; the marker (its pid and key) stands for the card until Pane's ledger shows it, and is removed when post()
returns. A card that is answered, expired or closed is no longer `waiting`, so it blocks nothing. With no Session, or a ledger that
cannot be read, the card posts: the guard never stops a card it cannot prove is a duplicate.

SF_PANE_LEDGER names the ledger (default <PANE_DIR or ~/.pane>/sessions.db); SF_CARD_LOCKS the lock folder (default
<that dir>/sf-card-locks). Parses on Python 3.9.
"""

import fcntl
import hashlib
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

MARKER_HOURS = 24  # a pending marker older than this is stale even if its pid was reused
_threads = threading.Lock()  # flock is per open file; threads of one process share this too


def _norm(text):
    return ' '.join(str(text or '').split()).lower()


def key(title, choices=None, questions=None):
    """Same title and same questions (titles and answer labels, in order) give the same key; case and spacing do not count."""
    qs = questions or [{'title': '', 'choices': choices or []}]
    shape = [_norm(title)] + [[_norm(q.get('title')), [_norm(c.get('label')) for c in q.get('choices') or []]] for q in qs]
    return hashlib.sha256(json.dumps(shape).encode()).hexdigest()[:24]


def session_of(env=None, args=()):
    env = os.environ if env is None else env
    args = list(args)
    if '--about-session' in args and args.index('--about-session') + 1 < len(args):
        return args[args.index('--about-session') + 1]
    if env.get('PANE_ORCHESTRATION_SESSION_ID'):
        return env['PANE_ORCHESTRATION_SESSION_ID']
    if env.get('PANE_SESSION_DIR'):
        name = Path(env['PANE_SESSION_DIR'].rstrip('/')).name
        return name if name.startswith('__orchestration_session_') else None
    return None


def _pane_dir(env):
    return Path(env.get('PANE_DIR') or Path.home() / '.pane')


def ledger_path(env):
    return Path(env.get('SF_PANE_LEDGER') or _pane_dir(env) / 'sessions.db')


def locks_dir(env):
    return Path(env.get('SF_CARD_LOCKS') or _pane_dir(env) / 'sf-card-locks')


def open_cards(session, env=None):
    """[(id, key)] of the Session's waiting cards; None when the ledger cannot be read."""
    env = os.environ if env is None else env
    path = ledger_path(env)
    if not path.is_file():
        return None
    try:
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
        try:
            rows = db.execute("SELECT id, item_json FROM approvals WHERE state = 'waiting' AND connected_id = ?", (session,)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    found = []
    for ident, item in rows:
        try:
            item = json.loads(item or '{}')
        except ValueError:
            continue
        found.append((ident, key(item.get('title'), item.get('choices'), item.get('questions'))))
    return found


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _markers(folder, session):
    path = folder / f'{session}.pending.json'
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        found = []
    now = time.time()
    return path, [m for m in found if _alive(m.get('pid', 0)) and now - m.get('at', 0) < MARKER_HOURS * 3600]


def once(session, title, choices=None, questions=None, post=None, env=None, log=print):
    """post() unless an open card in `session` already asks the same; then {'duplicate': <its id>} and a log line."""
    env = os.environ if env is None else env
    if not session:
        return post()
    wanted = key(title, choices, questions)
    folder = locks_dir(env)
    folder.mkdir(parents=True, exist_ok=True)
    token = f'{os.getpid()}-{threading.get_ident()}-{time.time_ns()}'
    with _threads, open(folder / f'{session}.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            cards = open_cards(session, env) or []
            path, markers = _markers(folder, session)
            same = [ident for ident, k in cards if k == wanted] + [f'pending:{m["token"]}' for m in markers if m['key'] == wanted]
            if same:
                log(f'duplicate of {same[0]}: "{" ".join(str(title).split())[:120]}" is already open in {session}; not posted')
                return {'duplicate': same[0]}
            path.write_text(json.dumps([*markers, {'token': token, 'key': wanted, 'pid': os.getpid(), 'at': time.time()}]))
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    try:
        return post()
    finally:
        with _threads, open(folder / f'{session}.lock', 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                path, markers = _markers(folder, session)
                path.write_text(json.dumps([m for m in markers if m['token'] != token]))
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


def questions_of(args):
    """(title, choices, questions) of a `runpane notify` or `report --state blocked` argument list."""
    args = list(args)

    def value(name):
        return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None

    title = value('--title') or value('--question') or ''
    try:
        choices = json.loads(value('--choices') or 'null')
        questions = json.loads(value('--questions') or 'null')
    except ValueError:
        choices = questions = None
    return title, choices, questions
