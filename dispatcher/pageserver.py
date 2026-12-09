"""The one page server of the simple core (ADR 0046): a launchd service on the Mac that serves every page waiting on the owner by task
id (the spec page a design worker named, the review page the Mac built for the PR head) with the buttons of the state the task is in.
A click writes an answer record on the issue and advances that task at once (dispatcher/core.py#advance), so the tick is only the
safety net. Nothing is kept here: the page is read from the issue on every request, and an answer that arrives twice finds the task
moved on and changes nothing (the model's AnswerOnce).

Two page styles and no other (owner, 10 Dec 2026: "Keep one grill-with-ui page style and the one review page style only. Stop
inventing new page templates"): every decision is grill-with-ui's own page (page.html, one question with the recommended choice first),
and a PR merge is the review page (the review artifact in grill-with-ui's review mode, Merge / Send back / Hold). template() is the one
place that picks between them.

Routes: GET / (the list of what waits, links only), GET /t/<owner>/<repo>/<n>/ (a core task's decision: the spec gate as a grill page,
the merge as the review page), GET /f/<owner>/<repo>/<n>/<file> (the task's files), /w/<owner>/<repo>/<n>/ (an old-flow task's grill or
review session) and /ask/<id>/ (a one-question page), every one served here from its session folder, with no server of its own."""
from __future__ import annotations

import html
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import types
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

GOD = Path(os.environ.get('GOD_HOME') or Path.home() / '.orca' / 'bots' / 'god')

from . import core, grillpages

PORT = int(os.environ.get('FACTORY_PAGES_PORT') or 8765)
STAGING = Path(os.environ.get('FACTORY_REVIEW_STAGING') or Path.home() / 'review-staging')
ROOT = Path(__file__).resolve().parent.parent
# A core task's decision: (gate recorded on the issue, label on the page, what it leads to); the first is the recommended one.
CHOICES = {
    'waiting-spec': (('spec', 'Approve spec', 'The build starts on this spec.'),
                     ('change', 'Change', 'The design worker changes the spec with your note.')),
    'waiting-merge': (('merge', 'Merge', 'Merges this head once its checks are green.'),
                      ('back', 'Send back', 'The build worker fixes it with your note.'),
                      ('hold', 'Hold', 'Nothing more happens until you say.')),
}
CORE_PAGES = GOD / 'core-pages'     # the sessions of core tasks' decision pages


def template(kind: str) -> str:
    """The page an owner decision gets: 'review' for a PR merge, 'grill' for every other decision (a question, a gate, the prototype's
    Go / Change, the spec, a rework cap, a stuck worker). The only two templates (owner, 10 Dec 2026)."""
    return 'review' if kind in ('merge', 'waiting-merge') else 'grill'


def url(task: core.Task) -> str:
    return f'http://127.0.0.1:{PORT}/t/{task.repo}/{task.number}/'


def page_dir(task: core.Task) -> Optional[Path]:
    """Where the task's waiting page lives: the review page for the PR, else the spec page the design worker named."""
    if task.state == 'waiting-merge' and task.pr:
        d = STAGING / f'{task.repo.split("/")[1]}-pr-{task.pr}'
        return d if (d / 'index.html').exists() else None
    if task.page:
        p = Path(task.page).expanduser()
        return p if p.is_dir() else p.parent
    return None


def page_file(task: core.Task) -> Optional[Path]:
    d = page_dir(task)
    if d is None:
        return None
    if task.state != 'waiting-merge' and task.page and Path(task.page).expanduser().is_file():
        return Path(task.page).expanduser()
    return d / 'index.html' if (d / 'index.html').exists() else None


def build_review(task: core.Task) -> Optional[Path]:
    """Build the review page on the Mac, by code only, from the pushed PR at its head and its description (the implementor's system.md
    goes in a ```system.md fence; screens.json, when UI changed, is committed under review/ on the branch), then open it in Chrome."""
    from . import mergestep
    if not task.pr:
        return None
    pr = json.loads(core.gh('pr', 'view', str(task.pr), '-R', task.repo, '--json', 'title,body,headRefOid,baseRefName') or '{}')
    head = pr.get('headRefOid') or task.head
    checkout = mergestep.checkout(task.repo, head)
    subprocess.run(['git', '-C', str(checkout), 'fetch', '-q', 'origin', pr.get('baseRefName') or 'main'], capture_output=True)
    base = subprocess.run(['git', '-C', str(checkout), 'merge-base', 'FETCH_HEAD', head], capture_output=True, text=True).stdout.strip()
    out = STAGING / f'{task.repo.split("/")[1]}-pr-{task.pr}'
    out.mkdir(parents=True, exist_ok=True)
    body = pr.get('body') or ''
    notes = system_notes(body)
    (out / 'system.md').write_text(notes if notes else f'# {pr.get("title") or task.title}\n\n{body[:3000]}\n')
    (out / 'base.txt').write_text(base + '\n')
    (out / 'request.json').write_text(json.dumps({'commit': head, 'pr': str(task.pr)}))
    screens = checkout / 'review' / 'screens.json'
    if screens.exists():
        (out / 'screens.json').write_text(screens.read_text())
    subprocess.run([str(ROOT / 'bin' / 'ship'), 'review-page', 'review', '--dir', str(out), '--git', str(checkout), '--pr', str(task.pr)],
                   capture_output=True, text=True, timeout=900)
    open_in_chrome(url(task))
    return out / 'index.html'


def system_notes(body: str) -> str:
    """The ```system.md block of a PR description, nested fences (```mermaid, ```nodes) included, whatever the outer fence's length."""
    lines, out, depth, inside = body.splitlines(), [], 0, False
    for line in lines:
        m = re.match(r'^\s*(`{3,})\s*(\S*)\s*$', line)
        if not inside:
            if m and m.group(2) == 'system.md':
                inside, depth = True, 0
            continue
        if m and m.group(2):
            depth += 1
        elif m and depth:
            depth -= 1
        elif m:
            return '\n'.join(out)
        out.append(line)
    return '\n'.join(out) if inside else ''


def open_in_chrome(link: str) -> None:
    """A new background tab; never takes the owner's focus (owner, 6 Dec 2026). FACTORY_NO_CHROME=1 for a proof run on a throwaway repo."""
    if os.environ.get('FACTORY_NO_CHROME'):
        return
    subprocess.run(['open', '-g', '-a', 'Google Chrome', link], capture_output=True)


def answer(repo: str, number: int, gate: str, head: str = '', note: str = '') -> str:
    """The owner's click: an answer record on the issue, then advance the task now. Returns what happened, in a line."""
    if gate not in ('spec', 'change', 'merge', 'back', 'hold'):
        return 'Unknown answer.'
    core.gh('issue', 'comment', str(number), '-R', repo, '--body',
            core.record('answer', gate=gate, head=head, note=note[:2000]) + (f'\n\n> {note[:2000]}' if note else ''))
    before = getattr(find(repo, number), 'state', None)
    task = core.step(repo, number, log=lambda line: None)
    return f'Saved. The task is {task.state}.' if task and task.state != before else 'Saved.'


def find(repo: str, number: int) -> Optional[core.Task]:
    return core.fetch(repo, number)


def core_session(task: core.Task) -> Optional['grillpages.Session']:
    """The decision page of a core task that waits on the owner, as a grill-with-ui session made on first open: the review page for a
    merge (the review artifact in review mode), a one-question grill page for every other gate. None when nothing waits on him."""
    from . import askgrill, reviewsession
    choices = CHOICES.get(task.state)
    page = page_file(task)
    if not choices or page is None:
        return None
    if template(task.state) == 'review':
        pr = types.SimpleNamespace(repo=task.repo, number=task.number, title=task.title, artifacts={'pr': task.pr})
        session = reviewsession.create(CORE_PAGES, pr, page.parent, task.head or 'nohead')
    else:
        mark = f'{int(page.stat().st_mtime)}'
        ask = {'id': f'{task.repo.replace("/", "__")}-{task.number}-{task.state}-{mark}', 'kind': task.state, 'task': task.id,
               'title': task.title, 'question': f'Approve the spec for "{task.title[:90]}"?',
               'context': 'The spec the design worker wrote is beside this question.', 'recommended': 0,
               'options': [{'label': label, 'detail': why} for _, label, why in choices],
               'visual_url': f'/f/{task.repo}/{task.number}/{page.name}'}
        session = askgrill.create(CORE_PAGES / 'spec', ask)
        (session / 'ask.json').write_text(json.dumps(ask))
    return grillpages.Session(session, 'local', f'{task.state}:{task.id}')


def core_send(task: core.Task, session: 'grillpages.Session', seq: int) -> dict:
    """A Send on a core task's page: an answer becomes the task's answer record (answer()); a comment waits and goes with the answer as
    its note. Marks the Send handled, and the page finished once answered."""
    from . import askgrill, reviewsession as rs
    st = rs.read_state(Path(session.path))
    sends = [e for e in grillpages.events(session) if e.get('type') == 'send']
    notes = [str(a.get('text') or '').strip() for e in sends for a in e.get('actions') or []
             if a.get('type') == 'thread' and str(a.get('text') or '').strip()]
    picked = next((a for e in reversed(sends) if int(e.get('seq') or 0) == seq for a in e.get('actions') or []
                   if a.get('type') == 'answer'), None)
    said = ''
    if picked and not st.get('finished') and task.state in CHOICES:
        choices = CHOICES[task.state]
        ask = {'options': [{'label': label} for _, label, _ in choices]}
        label, text = askgrill.label_of(ask, picked)
        if label == 'Text':
            label = choices[1][1]       # a typed answer is a note for the worker: Change / Send back
        gate = next((g for g, lb, _ in choices if lb == label), '')
        if gate:
            said = answer(task.repo, task.number, gate, task.head, '\n\n'.join([*notes, text] if text else notes))
            rs.patch_state(Path(session.path), lambda s: s.__setitem__('finished', {'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                                                                                    'note': f'{label}. {said}'}))
    rs.patch_state(Path(session.path), lambda s: s['agent'].__setitem__('handled', max(seq, int(s['agent'].get('handled') or 0))))
    return {'to': 'the task', 'said': said}


def old_pages() -> list:
    """The old flow's pages waiting on the owner, from GOD's waiting list: {key, task, title, url, what}."""
    try:
        items = json.loads((GOD / 'waiting.json').read_text()).get('items') or []
    except (OSError, ValueError):
        items = []
    return [i for i in items if i.get('task') and i.get('url')]


GATES = ('grill', 'merge', 'prototype')


def _pick(ref: str, gate: str = '') -> list:
    rows = [i for i in old_pages() if i['task'] == ref]
    return [i for i in rows if i['key'] == f'{gate}:{ref}'] if gate else rows


INDEX = GOD / 'page-index.json'     # every session a page address has named: an answered page stays at its address
INDEX_DAYS = 14
_INDEX_LOCK = threading.Lock()


def _index(update: Optional[dict] = None) -> dict:
    """{'<gate>:<task>': {session, machine, at}}. A page leaves the waiting list the moment it is answered (in the click's own request),
    and his comment after the answer, or the page's next poll, must still find it there (rule 2; carehub#1358)."""
    with _INDEX_LOCK:
        try:
            data = json.loads(INDEX.read_text())
        except (OSError, ValueError):
            data = {}
        if update:
            now = time.time()
            data = {k: v for k, v in {**data, **update}.items() if now - float(v.get('at') or 0) < INDEX_DAYS * 86400}
            tmp = INDEX.with_suffix(f'.{os.getpid()}.tmp')
            tmp.write_text(json.dumps(data, indent=1) + '\n')
            tmp.replace(INDEX)
        return data


def _remember(s: 'grillpages.Session') -> 'grillpages.Session':
    if s.key and _index().get(s.key, {}).get('session') != s.path:
        _index({s.key: {'session': s.path, 'machine': s.machine, 'at': time.time()}})
    return s


def _recall(ref: str, gate: str = '') -> Optional['grillpages.Session']:
    rows = sorted(((k, v) for k, v in _index().items() if k == f'{gate}:{ref}' or (not gate and k.endswith(f':{ref}'))),
                  key=lambda kv: -float(kv[1].get('at') or 0))
    for k, v in rows:
        s = grillpages.Session(v['session'], v.get('machine') or 'local', k)
        if s.exists('state.json'):
            return s
    return None


def local_session(ref: str, gate: str = '') -> Optional['grillpages.Session']:
    """The grill-with-ui session of task `ref` (at `gate` when named), on this Mac or another machine: served here, with no server of
    its own. A review page's session is the dispatcher's (reviewsession.current). An answered page is found where it was (INDEX)."""
    for i in _pick(ref, gate):
        if i.get('session'):
            s = grillpages.Session(i['session'], i.get('machine') or 'local', i['key'])
            if s.exists('state.json'):
                return _remember(s)
    s = review_session(ref) if gate in ('', 'merge') else None
    return _remember(s) if s else _recall(ref, gate)


def deliver_all(log=print) -> None:
    """The minute loop: every Send saved on a page here and not delivered yet goes out (Orca down, a chat gone), on a waiting page or on
    an answered one (his comment after the answer). A page being delivered now is left to that delivery."""
    pages = {i['key']: (i['task'], local_session(i['task'], i['key'].split(':', 1)[0] if i['key'].split(':', 1)[0] in GATES else ''))
             for i in old_pages()}
    for key, v in _index().items():
        if key not in pages and ':' in key:
            s = grillpages.Session(v['session'], v.get('machine') or 'local', key)
            pages[key] = (key.split(':', 1)[1], s if s.exists('state.json') else None)
    for key, (task, session) in pages.items():
        if session is None:
            continue
        try:
            got = grillpages.deliver(session, task, wait=False)
            if got:
                log(json.dumps({'task': task, 'action': 'delivered', **got}))
        except Exception as err:    # noqa: BLE001 -- one page never stops the others
            log(json.dumps({'task': task, 'action': 'error', 'why': f'{type(err).__name__}: {err}'[:300]}))


def hook_argv() -> list:
    """The dispatcher's `page-event`, run on every Send of a page it owns (dispatch page_hook)."""
    return [sys.executable, str(ROOT / 'bin' / 'dispatch'), '--state', str(GOD), 'page-event']


def review_session(ref: str) -> Optional['grillpages.Session']:
    from . import reviewsession
    for row in reviewsession.current(GOD):
        if row.get('task') == ref and Path(row['session'], 'state.json').exists():
            return grillpages.Session(row['session'], 'local', f'merge:{ref}')
    return None


def ask_session(ask_id: str) -> Optional['grillpages.Session']:
    """A one-question page: its grill-with-ui session, made on first open with the dispatcher's handler."""
    from . import askgrill, askpage, reviewsession
    ask = askpage.load(GOD, ask_id)
    if not ask:
        return None
    session = askgrill.create(GOD, ask)
    if not (session / 'on-send.json').exists():
        reviewsession.set_hook(session, hook_argv(), {'kind': 'ask', 'ask': ask_id})
    return grillpages.Session(session, 'local', ask_id)


def owner_page(key: str) -> Optional['grillpages.Session']:
    from . import askpage
    for row in askpage.open_pages(GOD):
        if row.get('key') == key:
            return grillpages.Session(row['session'], 'local', key)
    return None


def waiting_list(repos) -> str:
    rows = []
    for repo in repos:
        try:
            rows += [t for t in core.load(repo) if t.state in CHOICES]
        except RuntimeError:
            continue
    items = ''.join(f'<li><a href="/t/{t.repo}/{t.number}">{html.escape(t.id)}</a> {html.escape(t.title)} · {t.state}</li>' for t in rows)
    items += ''.join(f'<li><a href="/w/{html.escape(i["task"].replace("#", "/"))}/{html.escape(i["key"].split(":", 1)[0])}/">{html.escape(i["task"])}</a> '
                     f'{html.escape((i.get("title") or "")[:120])} · {html.escape(i.get("what") or "")}</li>' for i in old_pages())
    from . import askpage
    items += ''.join(f'<li><a href="/ask/{html.escape(a["id"])}/">{html.escape((a.get("title") or a["question"])[:120])}</a></li>'
                     for a in askpage.open_asks(GOD))
    items += ''.join(f'<li><a href="/page/{urllib.parse.quote(r["key"], safe="")}/">{html.escape(r.get("title") or r["key"])}</a></li>'
                     for r in askpage.open_pages(GOD))
    return f'<!doctype html><meta charset="utf-8"><title>Waiting on you</title><ul>{items or "<li>Nothing waits on you.</li>"}</ul>'


def all_repos() -> list:
    import yaml
    return list((yaml.safe_load((ROOT / 'dispatcher.yaml').read_text()) or {}).get('repos') or [])


class Handler(BaseHTTPRequestHandler):
    repos: tuple = ()

    def _send(self, code: int, body: bytes, kind: str = 'text/html; charset=utf-8') -> None:
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _refused(self) -> bool:
        """Only this Mac's own pages talk to this server: Host must name it (no DNS rebinding), and a POST must come from its own pages
        (any web page in Chrome can POST a form here, and a POST merges PRs). Refused: 403, True."""
        port = self.server.server_address[1]
        host = self.headers.get('Host') or ''
        ok = host in (f'127.0.0.1:{port}', f'localhost:{port}')
        if ok and self.command == 'POST':
            origin = self.headers.get('Origin')
            site = self.headers.get('Sec-Fetch-Site')
            ok = (origin is None or origin == f'http://{host}') and site in (None, 'same-origin', 'none')
        if not ok:
            self._send(403, b'Only pages of this server may do that.')
        return not ok

    @staticmethod
    def _task(parts) -> Optional[core.Task]:
        """The core task <owner>/<repo>/<n>, read from its issue; None when there is none."""
        try:
            return find(f'{parts[0]}/{parts[1]}', int(parts[2]))
        except (ValueError, IndexError, RuntimeError):
            return None

    def _grill(self, session, ref: str, rel: str, prefix: str, task: Optional[core.Task] = None) -> None:
        """grill-with-ui's routes for one session, served here (dispatcher/grillpages.py)."""
        g = grillpages
        if self.command == 'GET':
            if rel in ('', 'index.html'):
                return self._send(200, g.page(prefix))
            if rel == 'state':
                body = g.state(session)
                return self._send(200, body, 'application/json') if body else self._send(404, b'{"error": "no state"}', 'application/json')
            if rel == 'listener':
                return self._send(200, json.dumps(g.listener(session)).encode(), 'application/json')
            if rel == 'events':
                return self._send(200, session.read('events.jsonl') or b'', 'application/x-ndjson')
            got = g.file(session, rel)
            if got is None:
                return self._send(404, b'{"error": "not found"}', 'application/json')
            name, body = got
            self.send_response(200)
            self.send_header('Content-Type', g.TYPES.get(Path(name).suffix.lower(), 'application/octet-stream'))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Security-Policy', 'sandbox allow-scripts')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            data = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        except ValueError:
            return self._send(400, b'{"error": "body must be JSON"}', 'application/json')
        if rel == 'send':
            actions = data.get('actions')
            if not isinstance(actions, list) or not actions:
                return self._send(400, b'{"error": "actions must be a non-empty array"}', 'application/json')
            seq = g.save_send(session, actions, data.get('id') or '')
            try:
                got = core_send(task, session, seq) if task is not None else g.deliver(session, ref)
            except Exception as err:    # noqa: BLE001 -- the Send is saved; the minute loop delivers it
                got = {'error': str(err)[:200]}
            return self._send(200, json.dumps({'ok': True, 'seq': seq, 'delivered': got}).encode(), 'application/json')
        if rel == 'theme':
            ok = g.set_theme(data.get('theme'))
            return self._send(200 if ok else 400, json.dumps({'ok': ok}).encode(), 'application/json')
        if rel == 'open-agent':
            r = g.open_agent(session)
            return self._send(200 if r['ok'] else 409, json.dumps(r).encode(), 'application/json')
        return self._send(404, b'{"error": "not found"}', 'application/json')

    def _old(self) -> bool:
        """Every page that waits on the owner, by a fixed address: /w/<owner>/<repo>/<n>/<gate>/ (a task's grill, prototype or review
        page), /ask/<id>/ (a one-question page) and /page/<key>/ (a page a session put up)."""
        path, _, query = self.path.partition('?')
        parts = [urllib.parse.unquote(p) for p in path.strip('/').split('/')]
        if parts[0] == 'w' and len(parts) >= 4:
            ref = f'{parts[1]}/{parts[2]}#{parts[3]}'
            gate = parts[4] if len(parts) >= 5 and parts[4] in GATES else ''
            depth = 5 if gate else 4
            find = lambda: local_session(ref, gate)  # noqa: E731
        elif parts[0] == 'ask' and len(parts) >= 2:
            ref, depth = parts[1], 2
            find = lambda: ask_session(parts[1])  # noqa: E731
        elif parts[0] == 'page' and len(parts) >= 2:
            ref, depth = parts[1], 2
            find = lambda: owner_page(parts[1])  # noqa: E731
        elif parts[0] == 't' and len(parts) >= 4:
            ref, depth = f'{parts[1]}/{parts[2]}#{parts[3]}', 4
            task = self._task(parts[1:4])
            find = lambda: core_session(task) if task else None  # noqa: E731
        else:
            return False
        if len(parts) == depth and not path.endswith('/'):
            self.send_response(301)
            self.send_header('Location', path + '/' + (f'?{query}' if query else ''))
            self.end_headers()
            return True
        session = find()
        if session is None:
            self._send(404, f'Nothing waits on you for {ref}.'.encode())
            return True
        prefix = '/' + '/'.join(urllib.parse.quote(p, safe='') for p in parts[:depth])
        self._grill(session, ref if '#' in ref else '', '/'.join(parts[depth:]), prefix, task if parts[0] == 't' else None)
        return True

    def do_GET(self):   # noqa: N802
        if self._refused() or self._old():
            return
        parts = [urllib.parse.unquote(p) for p in self.path.split('?')[0].strip('/').split('/') if p]
        try:
            if not parts:
                return self._send(200, waiting_list(self.repos).encode())
            if parts == ['backlog']:        # the minute check's first pass: everything waiting on him, by repo (ADR 0046)
                from . import backlog
                said = urllib.parse.parse_qs(self.path.partition('?')[2]).get('said', [''])[0]
                return self._send(200, backlog.page(GOD, all_repos(), said).encode())
            if parts[0] == 'f' and len(parts) >= 5:
                task = self._task(parts[1:4])
                d = page_dir(task) if task else None
                f = (d / '/'.join(parts[4:])).resolve() if d else None
                if not f or not str(f).startswith(str(d.resolve())) or not f.is_file():
                    return self._send(404, b'Not found')
                return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or 'application/octet-stream')
            return self._send(404, b'Not found')
        except Exception as err:    # noqa: BLE001 -- a page error is a line on the page, the server keeps serving
            return self._send(500, f'{type(err).__name__}: {err}'.encode())

    def do_POST(self):  # noqa: N802
        if self._refused() or self._old():
            return
        return self._send(404, b'Not found')      # every answer is a Send on a grill or review page (_grill)

    def log_message(self, *args):
        pass


def serve(repos, port: int = PORT, every: int = 60) -> None:
    def minute():
        while True:
            time.sleep(every)
            deliver_all()
    threading.Thread(target=minute, daemon=True).start()
    Handler.repos = tuple(repos)
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()
