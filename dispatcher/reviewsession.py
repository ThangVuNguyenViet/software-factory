"""The merge decision is a grill-with-ui session in review mode (#610, ADR 0021): grill-with-ui's server shows the review artifact full
width in its own layout, with Merge / Send back / Hold (Pick this if), the per-question thread and the Open in Orca button, the same as
every other owner page. The listener is plain code, not an agent: `run` reads the session's events.jsonl and calls the dispatcher's own
handlers (answer_review, comment_on_review), writes the worker's replies into the thread, and ends after the first accepted answer.
No model call."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable, Optional

IDLE_SECONDS = 24 * 3600
GRACE_SECONDS = 300          # the page stays up after an answer, so the banner is read
PULL_SECONDS = 10
HEARTBEAT_SECONDS = 2
POLL_SECONDS = 0.5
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
    st = read_state(session)
    fn(st)
    _write(_state_file(session), st)
    return st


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
    _write(_state_file(session), {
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
        st['finished'] = {'at': _now(), 'note': message}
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


def run(session: Path, thread_file, on_answer, on_comment, on_pull: Optional[Callable[[], None]] = None, idle: float = IDLE_SECONDS,
        grace: float = GRACE_SECONDS, sleep=time.sleep) -> bool:
    """Listen to the session until an answer is accepted (then `grace` seconds more) or `idle` seconds pass. True when answered."""
    if read_state(session).get('finished'):     # answered before a restart: nothing left to listen for
        return True
    end = time.time() + idle
    pulled = beat = 0.0
    answered_at = None
    while True:
        now = time.time()
        if answered_at is not None and now > answered_at + grace:
            return True
        if answered_at is None and now > end:
            return False
        if now - beat >= HEARTBEAT_SECONDS:      # the page shows "listening" while this beat is fresh
            beat = now
            _write(Path(session) / 'listener.json', {'via': 'wait', 'pid': os.getpid(), 'at': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime())})
        if answered_at is None:
            if on_pull and now - pulled >= PULL_SECONDS:
                pulled = now
                try:
                    on_pull()
                except Exception:       # a failed pull leaves the thread as it is
                    pass
                sync_thread(session, thread_file)
            handled = int(read_state(session)['agent'].get('handled') or 0)
            for ev in events(session):
                if int(ev.get('seq') or 0) > handled and ev.get('type') == 'send':
                    if handle(session, ev, thread_file, on_answer, on_comment):
                        answered_at = time.time()
                        break
                    handled = int(ev.get('seq') or 0)
        sleep(POLL_SECONDS)


# ---- the grill-with-ui server and the info file that says it is up ----
def start_server(session: Path) -> dict:
    """`server.mjs serve --detach`: prints the ready line with the page's url; reuses a server already up for this session."""
    done = subprocess.run([node(), str(grill_home() / 'server.mjs'), 'serve', '--session', str(session), '--detach'],
                          capture_output=True, text=True, check=False, env={**{k: v for k, v in os.environ.items() if k not in ('ORCA_TERMINAL_HANDLE', 'ORCA_ENVIRONMENT')},
                                'GRILL_HOME': str(Path(session).parent)})   # the server would record this process's terminal over the worker's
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


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def ensure(state: Path, task, page: Path, head: str, argv: list, wait: float = 20.0) -> str:
    """The url of this task's review session at this head. Starts `argv` (the dispatcher's review-serve, which starts the server and the
    listener and writes the info file) when none is running for this head; a new head replaces the old session."""
    info = _info(state, task)
    if info.exists():
        got = json.loads(info.read_text())
        if got.get('head') == head and got.get('page') == str(page) and _alive(got.get('pid')):
            return got['url']
        stop(state, task)
    info.parent.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.time() + wait
    while time.time() < end:
        if info.exists():
            return json.loads(info.read_text())['url']
        time.sleep(0.05)
    raise RuntimeError('the review page server did not start')


def announce(state: Path, task, url: str, head: str, page: Path, session: Path) -> None:
    info = _info(state, task)
    info.parent.mkdir(parents=True, exist_ok=True)
    try:
        server_pid = json.loads((Path(session) / 'server.json').read_text()).get('pid')
    except (OSError, ValueError):
        server_pid = None
    tmp = info.with_suffix('.tmp')
    tmp.write_text(json.dumps({'url': url, 'pid': os.getpid(), 'server_pid': server_pid, 'head': head, 'page': str(page),
                               'session': str(session)}))
    tmp.replace(info)


def stop(state: Path, task) -> bool:
    """End the task's review session. Called from the listener itself (an answer's merge), it leaves the server up for the grace period."""
    info = _info(state, task)
    if not info.exists():
        return False
    try:
        got = json.loads(info.read_text())
        if int(got.get('pid')) != os.getpid():
            os.kill(int(got['pid']), 15)
            if got.get('server_pid'):
                os.kill(int(got['server_pid']), 15)
    except (OSError, ValueError, TypeError):
        pass
    info.unlink(missing_ok=True)
    return True


def kill_server(session: Path) -> None:
    try:
        os.kill(int(json.loads((Path(session) / 'server.json').read_text())['pid']), 15)
    except (OSError, ValueError, TypeError, KeyError):
        pass


# ---- while the PR is updated with main (ADR 0031, #709): Merge off, then back on the same page at the new head ----
UPDATING = 'Updating with main'


def live(state: Path, task) -> Optional[dict]:
    """The task's running review session: the info file (url, head, page, session) when its listener is alive, else None."""
    info = _info(state, task)
    try:
        got = json.loads(info.read_text())
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and _alive(got.get('pid')) and got.get('session') else None


def hold(state: Path, task, text: str) -> bool:
    """The PR went back to be updated with main: the open page says so at the top and Merge is off (only Send back and Hold stay) until
    the new head is verified. The page stays open. True when a live page was held (or already was)."""
    got = live(state, task)
    if got is None or not _state_file(Path(got['session'])).exists():
        return False

    def fn(st):
        q = next(q for q in st['questions'] if q['id'] == QUESTION)
        if 'held' not in st:
            st['held'] = {'options': q['options'], 'rec': q.get('rec'), 'title': q.get('title'), 'body': q.get('body')}
        st['intent'] = f'{UPDATING}: {text} Merge comes back here when the new head is verified.'
        q['title'] = f'{UPDATING}: PR #{task.artifacts.get("pr", "")}'.rstrip('#: ')
        q['options'] = [o for o in st['held']['options'] if o.get('k') != LETTER['merge']]
        q['rec'] = {'why': 'Merge is off while the PR is updated with main. Send back and Hold still work.'}
    patch_state(Path(got['session']), fn)
    return True


def repin(state: Path, task, head: str) -> bool:
    """The updated head is verified and the PR's own change is the same (patch-id): Merge comes back on the same page, pinned to the new
    head. True when the live page was re-pinned."""
    got = live(state, task)
    if got is None or not _state_file(Path(got['session'])).exists():
        return False

    def fn(st):
        q = next(q for q in st['questions'] if q['id'] == QUESTION)
        held = st.pop('held', None) or {}
        q['options'] = held.get('options') or q['options']
        q['rec'] = held.get('rec') or q.get('rec')
        q['title'] = held.get('title') or q.get('title')
        q['body'] = (f'{task.title}\n\nUpdated with main; the PR\'s own change is the same as on this page. Merge is pinned to the new '
                     f'head `{head[:8]}`.')
        st['intent'] = ''
        st['pinned'] = head
    patch_state(Path(got['session']), fn)
    info = _info(state, task)
    tmp = info.with_suffix('.tmp')
    tmp.write_text(json.dumps({**got, 'head': head}))
    tmp.replace(info)
    return True


def held(state: Path, task) -> bool:
    """The live page is held for an update with main."""
    got = live(state, task)
    try:
        return got is not None and 'held' in read_state(Path(got['session']))
    except (OSError, ValueError):
        return False


def pinned(session: Path, head: str) -> str:
    """The head Merge is pinned to on this page: the one it was opened for, or the one repin moved it to."""
    try:
        return read_state(Path(session)).get('pinned') or head
    except (OSError, ValueError):
        return head
