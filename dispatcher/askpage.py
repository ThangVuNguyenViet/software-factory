"""Every decision that needs the owner reaches him as a page in Chrome, never an Orca Needs-you card (owner, 4 Dec 2026: the Chrome pages
are much better; the cards take his attention). The grill and the review (merge) pages already exist; this module is the one-question page
for everything else: a worker's question, the rework-cap stop (Send back / Hold / Close), an adopted item that waits for him, the prototype
gate, a worker parked on a prompt, and the loop failing. It is also the waiting-list page: one local page that links every decision still
waiting on him, shows the ones open for over an hour, and opens itself again once a day while anything waits. Plain code, no model call.

An ask is one JSON file <state>/asks/<id>.json. One small HTTP server (`dispatch ask-serve`, one process per state dir, token in the url)
serves the list at / and redirects /ask/<id> to the ask's grill-with-ui page, whose server runs the dispatcher's `page-event` on each
saved click; that and the tick's backstop call the dispatcher's own handler (`answer_ask` in bin/dispatch)."""
from __future__ import annotations

import fcntl
import html
import json
import os
import re
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional

from . import askgrill, focus, host, proc, reviewsession

LONG_WAIT = 3600            # an ask opened and not answered after this long is listed as over an hour
REOPEN_EVERY = 24 * 3600    # the waiting list opens itself again this often while anything waits
HELD = ('Hold',)      # the one answer after which the same key is not asked again until the task changes
SENT_TO_GOD = 'Sent to GOD: the worker was not reachable'      # the dispatcher's line in a page's thread
_LOCK = threading.RLock()     # this process's threads; _update adds a file lock the hook and the tick share


def _dir(state) -> Path:
    return Path(state) / 'asks'


def _slug(text: str) -> str:
    return re.sub(r'[^A-Za-z0-9]+', '-', text).strip('-')[:60] or 'ask'


def path(state, ask_id: str) -> Path:
    return _dir(state) / f'{ask_id}.json'


def load(state, ask_id: str) -> Optional[dict]:
    try:
        return json.loads(path(state, ask_id).read_text())
    except (OSError, ValueError):
        return None


def all_asks(state) -> list:
    out = []
    for p in sorted(_dir(state).glob('*.json')):
        try:
            out.append(json.loads(p.read_text()))
        except ValueError:
            pass
    return out


def _write(state, ask: dict) -> None:
    p = path(state, ask['id'])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f'{p.stem}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(ask, indent=1, sort_keys=True) + '\n')
    tmp.replace(p)


def _update(state, ask_id: str, fn: Callable[[dict], Optional[bool]]) -> Optional[dict]:
    """The one writer of an existing ask file (ADR 0034): under a lock the page's hook and the tick share (<asks>/<id>.lock), re-read
    the file, apply fn and write it back, so a stale copy never overwrites an answer saved meanwhile. fn returning False leaves the file
    as it is. Returns the ask as written, or None when there is no such ask or fn changed nothing."""
    with _LOCK:
        lock = _dir(state) / f'{ask_id}.lock'
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, 'w') as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            ask = load(state, ask_id)
            if ask is None or fn(ask) is False:
                return None
            _write(state, ask)
            return ask


ELSEWHERE = 'Answered elsewhere'      # the dispatcher's own close, never the owner's answer


def create(state, key: str, kind: str, question: str, options: list, context: str = '', task: Optional[str] = None, title: str = '',
           links: Optional[list] = None, recommended: int = 0, free_text: bool = False, extra: Optional[dict] = None,
           now: Optional[float] = None) -> Optional[dict]:
    """Write one ask. Returns it, or None when this key already has one open, or its newest answer was not one that lets it be asked again
    (a Hold stays held; any other answer lets it be asked again, a second prototype round or a second stop)."""
    with _LOCK:
        mine = sorted((a for a in all_asks(state) if a.get('key') == key), key=lambda a: a.get('created', 0))
        if mine:
            last = mine[-1]
            if not last.get('answered') or (last['answered'].get('label') in HELD):
                return None
            if last['answered'].get('label') == ELSEWHERE:
                # the dispatcher closed it, not the owner (a stale read, carehub#1158 on 5 Dec 2026): one gate, one ask; the same page
                # comes back instead of a second one
                def reopen(a):
                    if (a.get('answered') or {}).get('label') != ELSEWHERE:
                        return False            # answered by the owner meanwhile
                    a['answered'], a['reopened'] = None, (a.get('reopened') or 0) + 1
                return _update(state, last['id'], reopen)
        now = now or time.time()
        ask = {'id': f'{_slug(key)}-{int(now)}-{secrets.token_hex(3)}', 'key': key, 'kind': kind, 'task': task, 'title': title, 'question': question, 'context': context,
               'options': options, 'recommended': recommended, 'free_text': free_text, 'links': links or [], 'created': now,
               'opened': None, 'answered': None, **(extra or {})}
        _write(state, ask)          # a new id: no other writer has it yet
        return ask


def options_of(labels: list) -> list:
    """['Go | build it', 'Hold'] -> [{label, detail}]; a trailing " (recommended)" is dropped (the first option is the recommended one)."""
    out = []
    for text in labels:
        label, _, detail = str(text).partition(' | ')
        out.append({'label': re.sub(r'\s*\(recommended\)\s*$', '', label.strip(), flags=re.I), 'detail': detail.strip()})
    return out


def open_asks(state) -> list:
    return [a for a in all_asks(state) if not a.get('answered')]


CLAIMED = set()     # ask ids whose answer is being carried out (a double click runs it once)


def claim(ask_id: str) -> bool:
    with _LOCK:
        if ask_id in CLAIMED:
            return False
        CLAIMED.add(ask_id)
        return True


def release(ask_id: str) -> None:
    with _LOCK:
        CLAIMED.discard(ask_id)


def mark_answered(state, ask_id: str, label: str, text: str = '', now: Optional[float] = None) -> Optional[dict]:
    def answer(a):
        if a.get('answered'):
            return False
        a['answered'] = {'label': label, 'text': text, 'at': now or time.time()}
    ask = _update(state, ask_id, answer)
    if ask is None:
        return None
    if text:            # the owner's own words are feedback (dispatcher/feedback.py); a bare option pick is not
        from . import feedback
        feedback.record(state, f'ask:{ask.get("kind") or "ask"}', f'{label}: {text}', task=ask.get('task'), now=now)
    return ask


def mark_opened(state, ask: dict, now: Optional[float] = None) -> None:
    """The tick opened the ask's page: only `opened` is written, on the file as it is now, never the copy the tick read before."""
    when = now or time.time()
    ask['opened'] = when
    _update(state, ask['id'], lambda a: a.__setitem__('opened', when))


# ---- the waiting list ------------------------------------------------------------------------------------------------------------

def waiting_file(state) -> Path:
    return Path(state) / 'waiting.json'


def write_waiting(state, items: list, now: Optional[float] = None) -> None:
    """items = [{key, task, title, what, url}] for the gate pages (grill, merge) that wait; `since` is kept from the earlier write."""
    now = now or time.time()
    try:
        old = {i['key']: i.get('since', now) for i in json.loads(waiting_file(state).read_text()).get('items', [])}
    except (OSError, ValueError, KeyError):
        old = {}
    out = [{**i, 'since': old.get(i['key'], now)} for i in items]
    Path(state).mkdir(parents=True, exist_ok=True)
    waiting_file(state).write_text(json.dumps({'at': now, 'items': out}, indent=1) + '\n')


def set_reachable(state, marks: dict) -> None:
    """sf#764: mark each listed page by whether it answers from the Mac (key to answers or not, from the page keeper); the list keeps every page."""
    try:
        data = json.loads(waiting_file(state).read_text())
    except (OSError, ValueError):
        return
    items = [{**i, 'reachable': marks[i['key']]} if i.get('key') in marks else i for i in data.get('items', [])]
    if items != data.get('items', []):
        waiting_file(state).write_text(json.dumps({**data, 'items': items}, indent=1) + '\n')


def pages_file(state) -> Path:
    return Path(state) / 'owner-pages.json'


def _pages(state) -> list:
    try:
        return json.loads(pages_file(state).read_text()).get('items', [])
    except (OSError, ValueError):
        return []


def add_page(state, key: str, title: str, what: str, url: str, session: str, now: Optional[float] = None) -> dict:
    """A grill-with-ui page a session put in front of the owner (a rule audit, a deep dive's questions), with no dispatcher gate behind
    it. It waits on him, so it is on the waiting list and in Needs you (owner, 6 Dec 2026: every page that waits on him is listed there)
    until its session is finished."""
    row = {'key': key, 'title': title, 'what': what, 'url': url, 'session': str(Path(session).expanduser()), 'since': now or time.time()}
    rows = [r for r in _pages(state) if r.get('key') != key] + [row]
    Path(state).mkdir(parents=True, exist_ok=True)
    pages_file(state).write_text(json.dumps({'items': rows}, indent=1) + '\n')
    return row


def add_review_page(state, repo: str, pr: int, head: str, title: str, page_dir, grill_home=None) -> dict:
    """A PR's review page (~/review-staging/<repo>-pr-<n>/) on the one page server: a grill-with-ui session with the one Merge / Send back /
    Hold question, `review/` linked to the page, and the registration at /page/<repo>-pr-<n>/ (owner, 10 Dec 2026). #953, #996 and #1011
    each had this done by hand because no code did it; this is that code."""
    name = repo.split('/')[-1]
    key = f'{name}-pr-{pr}'
    page_dir = Path(page_dir).expanduser()
    if not (page_dir / 'index.html').is_file():
        raise FileNotFoundError(f'{page_dir}/index.html: build the review page first (/review-artifact)')
    home = Path(grill_home) if grill_home else Path.home() / '.grill-with-ui' / 'sessions'
    session = home / f'review-{key}-{head[:7]}'
    session.mkdir(parents=True, exist_ok=True)
    now = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    if not (session / 'state.json').exists():
        question = {
            'id': 'q1', 'round': 1, 'title': f'Merge PR #{pr}?', 'status': 'open',
            'body': f'{title}\n\nThe review page is the head `{head[:7]}`. Your answer goes to the factory as your words: Merge merges this PR, '
                    'Send back goes to the worker with your comments, Hold changes nothing.',
            'rec': {'option': 'A', 'why': 'The page above is what the worker built for this head.'},
            'options': [
                {'k': 'A', 'text': '**Merge** this head.'},
                {'k': 'B', 'text': '**Send back** to the worker with your comments.',
                 'pickIf': 'something on the page is wrong or missing: write it in the discussion first, the worker gets every comment.'},
                {'k': 'C', 'text': '**Hold** the PR.',
                 'pickIf': 'you want to look again later: nothing merges and the worker is not told to change anything.'}],
            'deps': [], 'thread': [], 'durable': False, 'updated': False}
        (session / 'state.json').write_text(json.dumps({
            'topic': f'Review: {title}', 'intent': '', 'doc': '', 'project': repo, 'created': now,
            'agent': {'status': 'waiting', 'since': now, 'handled': 0}, 'terms': [],
            'review': {'title': f'PR #{pr}', 'version': head[:8], 'at': now}, 'questions': [question]}, indent=2) + '\n')
        (session / 'events.jsonl').touch()
    link = session / 'review'
    link.unlink(missing_ok=True)
    link.symlink_to(page_dir.resolve())
    return add_page(state, key, f'Merge {name} PR #{pr} at {head[:7]}', 'Merge, Send back or Hold', f"{os.environ.get('FACTORY_PAGES') or 'http://localhost:8765'}/page/{key}/", str(session))


def open_pages(state) -> list:
    """The registered pages still waiting: the grill session exists and has not finished."""
    out = []
    for r in _pages(state):
        try:
            st = json.loads((Path(r['session']) / 'state.json').read_text())
        except (OSError, ValueError, KeyError):
            continue
        if not st.get('finished'):
            out.append(r)
    return out


def sent_to(session=None, thread=None) -> str:
    """Whom the page waits on after the owner's last Send ('the worker' or 'GOD'), or '' when it waits on him (owner, 8 Dec 2026: a Send
    clears Needs you until a reply or a new question). Read from facts: a thread whose last word is his or the line that it went to GOD,
    or a Send in the session's events past agent.handled (forwarded.json: the grill server sent it to GOD)."""
    last = (reviewsession.thread_load(thread) or [{}])[-1] if thread and Path(thread).exists() else {}
    if last.get('text') == SENT_TO_GOD or last.get('who') == 'owner':
        return 'GOD' if last.get('who') != 'owner' else 'the worker'
    try:
        handled = int(reviewsession.read_state(session)['agent'].get('handled') or 0)
    except (OSError, ValueError, KeyError, TypeError):
        return ''
    if not any(e.get('type') == 'send' and int(e.get('seq') or 0) > handled for e in reviewsession.events(session)):
        return ''
    try:
        return 'GOD' if json.loads((Path(session) / 'forwarded.json').read_text()).get('to') == 'GOD' else 'the worker'
    except (OSError, ValueError):
        return 'the worker'


def _thread_of(state, key: str):
    gate, _, task = key.partition(':')
    return Path(state) / 'review-threads' / f'{task.replace("/", "__").replace("#", "-")}.json' if gate == 'merge' else None


def waiting(state, now: Optional[float] = None) -> dict:
    """{'items': [...], 'long': [...]}: everything that waits on the owner, and the part of it that has waited over an hour; an item he
    sent on and that waits on its worker or GOD has `sent` (sent_to) and is in neither Needs you nor `long`."""
    now = now or time.time()
    try:
        gate = json.loads(waiting_file(state).read_text()).get('items', [])
    except (OSError, ValueError):
        gate = []
    items = [{'key': i['key'], 'title': i.get('title', ''), 'what': i.get('what', ''), 'url': i.get('url', ''), 'since': i.get('since', now),
              'reachable': i.get('reachable', True), **({'session': i['session']} if i.get('session') else {}),
              'sent': sent_to(i.get('session'), _thread_of(state, i['key'])),
              **({'kind': i['kind'], 'task': i.get('task')} if i.get('kind') else {})} for i in gate]   # a stuck line goes on its task's item (sf#898)
    for r in open_pages(state):
        items.append({'key': r['key'], 'title': r.get('title', ''), 'what': r.get('what', ''), 'url': r.get('url', ''), 'since': r.get('since', now),
                      **({'session': r['session']} if r.get('session') else {}), 'sent': sent_to(r['session'])})
    for a in open_asks(state):
        items.append({'key': a['id'], 'title': a.get('title') or a['question'], 'what': a['question'], 'url': f'ask/{a["id"]}',
                      'since': a.get('opened') or a['created'], 'ask': True, 'sent': sent_to(thread=askgrill.session_dir(state, a) / 'thread.json')})
    return {'items': items, 'long': [i for i in items if now - i['since'] >= LONG_WAIT and not i['sent']]}


# ---- pages -----------------------------------------------------------------------------------------------------------------------

# One style for every owner page (owner, 5 Dec 2026): grill-with-ui's grill.css (the repo's copy, review/grill.css), plus layout only.
GRILL_CSS = (Path(__file__).resolve().parent.parent / 'review' / 'grill.css').read_text()
STYLE = ('<meta name="viewport" content="width=device-width,initial-scale=1"><style>' + GRILL_CSS +
         '.grill-base body{max-width:1200px;margin:32px auto;padding:0 20px}.card h2{margin:0 0 12px}.opts{display:grid;gap:8px;margin:18px 0}'
         '.opt{width:100%;text-align:left;font:inherit;color:inherit}.ctx{white-space:pre-wrap}.said{margin-top:12px;font-weight:600}'
         '.old{color:var(--careful)}li{margin:8px 0}textarea{width:100%;font:inherit;color:var(--ink);background:var(--panel);'
         'border:1px solid var(--rule);border-radius:8px;padding:8px}.about{margin:16px 0}.about summary{font-weight:600;cursor:pointer}'
         '.visual{width:100%;height:78vh;border:1px solid var(--rule);border-radius:8px;margin:12px 0;background:var(--panel)}</style>')

def about(task) -> dict:
    """What the task is, from the issue's own words, shown on every ask (owner, 5 Dec 2026: never a question with no context)."""
    text = re.sub(r'<!--.*?-->', '', task.body or '', flags=re.S).strip()
    return {'title': task.title, 'step': task.step, 'body': text[:6000] + ('…' if len(text) > 6000 else '')}


def render_list(data: dict, now: Optional[float] = None) -> str:
    e = html.escape
    now = now or time.time()

    def row(i):
        age = int((now - i['since']) // 60)
        wait = f'{age // 60} h {age % 60} min' if age >= 60 else f'{age} min'
        link = i['url']
        title = f'<a href="{e(link)}">{e(i["title"])}</a>' if link else e(i['title'])     # a machine outage has no page (sf#731)
        down = '' if i.get('reachable', True) else '; its machine is not answering, the page comes back when it does'
        down += f'; you sent it, waiting on {i["sent"]}' if i.get('sent') else ''
        return f'<li>{title}: {e(i["what"])} <small>(waiting {wait}{down})</small></li>'
    long_keys = {i['key'] for i in data['long']}
    fresh = [i for i in data['items'] if i['key'] not in long_keys]
    out = f'<!doctype html><html class="grill-base"><meta charset="utf-8"><title>Waiting on you</title>{STYLE}<h1>Waiting on you</h1>'
    if not data['items']:
        return out + '<p>Nothing is waiting on you.</p>'
    if data['long']:
        out += '<h2 class="old">Not answered after an hour</h2><ul>' + ''.join(row(i) for i in data['long']) + '</ul>'
    if fresh:
        out += '<h2>Waiting</h2><ul>' + ''.join(row(i) for i in fresh) + '</ul>'
    return out


# ---- the server ------------------------------------------------------------------------------------------------------------------

def info_file(state) -> Path:
    return Path(state) / 'ask-server.json'


def address_file(state) -> Path:
    """The server's last port and token. Never deleted: a server started again (new page code, a crash, a restart of the Mac) binds the
    same address, so every link and tab the owner has keeps working. Before this, ensure_server deleted ask-server.json before starting
    the new server, which then took a random port and token: sf item 353, 9 Dec 2026, the owner's tab on :58027 died when a merge
    changed askpage.py, and the address had changed 8 times in loop.log before."""
    return Path(state) / 'ask-server.address'


def last_address(state) -> tuple:
    """(port, token) the server last served on, or (0, None) when it never ran."""
    for f in (address_file(state), info_file(state)):
        try:
            url = json.loads(f.read_text())['url']
            port, token = int(url.split(':')[2].split('/')[0]), url.rstrip('/').rsplit('/', 1)[1]
            if port and token:
                return port, token
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
    return 0, None


_alive = proc.alive        # a server that exited and was never reaped (a zombie of the loop) is not alive


class AskServer:
    def __init__(self, state, on_answer: Callable[[str, str, str], dict], on_open: Optional[Callable[[str], dict]] = None,
                 token: Optional[str] = None, port: int = 0, hook: Optional[list] = None):
        self.state, self.on_answer, self.on_open, self.hook = Path(state), on_answer, on_open, hook
        self.token = token or secrets.token_urlsafe(16)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body: bytes, kind='text/html; charset=utf-8'):
                self.send_response(code)
                self.send_header('content-type', kind)
                self.send_header('content-length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _rel(self):
                prefix = f'/{outer.token}/'
                p = self.path.split('?', 1)[0]
                return p[len(prefix):] if p.startswith(prefix) else None

            def do_GET(self):
                rel = self._rel()
                if rel is None:
                    return self._send(404, b'not found', 'text/plain')
                if rel in ('', 'index.html'):
                    return self._send(200, render_list(waiting(outer.state)).encode())
                if rel.startswith('page/'):     # a Needs-you link: the page served again when its server stopped (9 Dec 2026)
                    session = reviewsession.resolve(outer.state, rel[len('page/'):])
                    if session is None:
                        return self._send(404, b'not found', 'text/plain')
                    try:
                        to = reviewsession.revive(session)
                    except (RuntimeError, OSError, ValueError, KeyError) as err:
                        return self._send(503, f'The page did not start: {err}'.encode(), 'text/plain; charset=utf-8')
                    self.send_response(302)
                    self.send_header('location', to)
                    self.send_header('content-length', '0')
                    self.end_headers()
                    return
                m = re.fullmatch(r'ask/([\w-]+)', rel)
                ask = load(outer.state, m.group(1)) if m else None
                if ask is None:
                    return self._send(404, b'not found', 'text/plain')
                try:            # one template: the ask is a one-question grill-with-ui session (owner, 6 Dec 2026)
                    to = askgrill.url(outer.state, ask, outer.hook)
                except (RuntimeError, OSError) as err:
                    return self._send(503, f'The page did not start: {err}'.encode(), 'text/plain; charset=utf-8')
                self.send_response(302)
                self.send_header('location', to)
                self.send_header('content-length', '0')
                self.end_headers()

            def do_POST(self):
                rel = self._rel() or ''
                m = re.fullmatch(r'ask/([\w-]+)/(answer|open-worker)', rel)
                if not m:
                    return self._send(404, b'not found', 'text/plain')
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or b'{}')
                except ValueError:
                    return self._send(400, b'{"ok":false,"error":"bad request"}', 'application/json')
                if m.group(2) == 'open-worker':
                    out = outer.on_open(m.group(1)) if outer.on_open else {'ok': False, 'error': 'not available'}
                else:
                    label = str(body.get('label') or '')
                    ask = load(outer.state, m.group(1))
                    if ask is None:
                        out = {'ok': False, 'error': 'unknown ask'}
                    elif ask.get('answered'):
                        out = {'ok': False, 'error': 'already answered'}
                    elif label != 'Text' and label not in [o['label'] for o in ask['options']]:
                        out = {'ok': False, 'error': 'unknown option'}
                    else:
                        out = outer.on_answer(m.group(1), label, str(body.get('text') or ''))
                self._send(200 if out.get('ok') else 409, json.dumps(out).encode(), 'application/json')

        self.httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.port = self.httpd.server_address[1]

    @property
    def url(self) -> str:
        return f'http://localhost:{self.port}/{self.token}/'

    def announce(self) -> None:
        tmp = info_file(self.state).with_suffix('.tmp')
        tmp.write_text(json.dumps({'url': self.url, 'pid': os.getpid(), 'code': _code_stamp()}))
        tmp.replace(info_file(self.state))
        keep = address_file(self.state).with_suffix('.tmp')
        keep.write_text(json.dumps({'url': self.url}))
        keep.replace(address_file(self.state))

    def run(self) -> None:
        self.announce()
        self.httpd.serve_forever(poll_interval=0.5)


def _code_stamp() -> str:
    """The page code's version: askpage.py and grill.css, so a server started before a change is replaced."""
    here = Path(__file__).resolve()
    return f'{int(here.stat().st_mtime)}:{int((here.parent / "askgrill.py").stat().st_mtime)}:{int((here.parent.parent / "review" / "grill.css").stat().st_mtime)}'


def ensure_server(state, argv: list, wait: float = 10.0) -> str:
    """The base url of the ask server for this state dir; starts `argv` (the dispatcher's ask-serve) when none is alive. The info file
    is kept, so ask-serve comes back on the same port and token and every posted link still works (items 353 and 373, 9 Dec 2026)."""
    info, old = info_file(state), None
    if info.exists():
        got = json.loads(info.read_text() or '{}')
        old = got.get('pid')
        if _alive(old) and got.get('code') == _code_stamp():
            return got['url']
        if _alive(old):      # it runs older page code (owner, 5 Dec 2026: an old-look page after the style change): replace it
            try:
                os.kill(int(old), 15)
            except OSError:
                pass
            end = time.time() + 5
            while _alive(old) and time.time() < end:     # its port is free before the new server takes it again
                time.sleep(0.05)
        if got.get('url') and not address_file(state).exists():     # a server started before the address file: keep its address too
            address_file(state).write_text(json.dumps({'url': got['url']}))
    Path(state).mkdir(parents=True, exist_ok=True)
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=host.server_env())  # speaks as GOD's bot
    end = time.time() + wait
    while time.time() < end:
        got = json.loads(info.read_text() or '{}') if info.exists() else {}
        if got.get('url') and got.get('pid') != old:
            return got['url']
        time.sleep(0.05)
    raise RuntimeError('the ask page server did not start')


def keep_server(state, argv: list) -> Optional[str]:
    """The tick's keeper: a server that ran for this state dir and died comes back on its url; a state dir that never had one gets none."""
    return ensure_server(state, argv) if info_file(state).exists() else None


def url_for(state, ask: dict, argv: list) -> str:
    return f'{ensure_server(state, argv)}ask/{ask["id"]}'


def attend(state, argv: list, now: Optional[float] = None, opener=focus.open_in_chrome) -> list:
    """Open in Chrome every ask not yet opened, and the waiting list once a day while anything waits. Returns the urls opened.
    A failed open is left unmarked, so the next tick tries again."""
    now = now or time.time()
    opened = []
    for ask in open_asks(state):
        if ask.get('opened'):
            continue
        url = url_for(state, ask, argv)
        opener(url)
        mark_opened(state, ask, now)
        opened.append(url)
    mark = Path(state) / 'waiting-opened'
    last = float(mark.read_text() or 0) if mark.exists() else 0.0
    if waiting(state, now)['items']:
        ensure_server(state, argv)      # a page still waits: its server is up (on its old address) even when no new ask came this tick
        if not last:                    # the first sighting: the pages that wait opened when they were made, the clock starts now
            mark.write_text(str(now))
        elif now - last >= REOPEN_EVERY:
            url = ensure_server(state, argv)
            opener(url)
            opened.append(url)
            mark.write_text(str(now))
    return opened

