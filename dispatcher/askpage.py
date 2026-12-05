"""Every decision that needs the owner reaches him as a page in Chrome, never an Orca Needs-you card (owner, 4 Dec 2026: the Chrome pages
are much better; the cards take his attention). The grill and the review (merge) pages already exist; this module is the one-question page
for everything else: a worker's question, the rework-cap stop (Send back / Hold / Close), an adopted item that waits for him, the prototype
gate, a worker parked on a prompt, and the loop failing. It is also the waiting-list page: one local page that links every decision still
waiting on him, shows the ones open for over an hour, and opens itself again once a day while anything waits. Plain code, no model call.

An ask is one JSON file <state>/asks/<id>.json. One small HTTP server (`dispatch ask-serve`, one process per state dir, token in the url)
serves the list at / and each ask at /ask/<id>; an answer calls the dispatcher's own handler (`answer_ask` in bin/dispatch)."""
from __future__ import annotations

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

from . import focus

LONG_WAIT = 3600            # an ask opened and not answered after this long is listed as over an hour
REOPEN_EVERY = 24 * 3600    # the waiting list opens itself again this often while anything waits
HELD = ('Hold',)      # the one answer after which the same key is not asked again until the task changes
_LOCK = threading.Lock()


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


def _save(state, ask: dict) -> None:
    p = path(state, ask['id'])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(ask, indent=1, sort_keys=True) + '\n')
    tmp.replace(p)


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
                last = {**last, 'answered': None, 'reopened': (last.get('reopened') or 0) + 1}
                _save(state, last)
                return last
        now = now or time.time()
        ask = {'id': f'{_slug(key)}-{int(now)}-{secrets.token_hex(3)}', 'key': key, 'kind': kind, 'task': task, 'title': title, 'question': question, 'context': context,
               'options': options, 'recommended': recommended, 'free_text': free_text, 'links': links or [], 'created': now,
               'opened': None, 'answered': None, **(extra or {})}
        _save(state, ask)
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
    with _LOCK:
        ask = load(state, ask_id)
        if ask is None or ask.get('answered'):
            return None
        ask['answered'] = {'label': label, 'text': text, 'at': now or time.time()}
        _save(state, ask)
    if text:            # the owner's own words are feedback (dispatcher/feedback.py); a bare option pick is not
        from . import feedback
        feedback.record(state, f'ask:{ask.get("kind") or "ask"}', f'{label}: {text}', task=ask.get('task'), now=now)
    return ask


def mark_opened(state, ask: dict, now: Optional[float] = None) -> None:
    ask['opened'] = now or time.time()
    _save(state, ask)


def resolve_for(state, key_prefix: str, label: str = 'Answered elsewhere') -> None:
    """A decision that was answered somewhere else (the task moved on, the stop was lifted): its open ask is closed."""
    for a in open_asks(state):
        if a.get('key', '').startswith(key_prefix):
            mark_answered(state, a['id'], label)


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


def waiting(state, now: Optional[float] = None) -> dict:
    """{'items': [...], 'long': [...]}: everything that waits on the owner, and the part of it that has waited over an hour."""
    now = now or time.time()
    try:
        gate = json.loads(waiting_file(state).read_text()).get('items', [])
    except (OSError, ValueError):
        gate = []
    items = [{'key': i['key'], 'title': i.get('title', ''), 'what': i.get('what', ''), 'url': i.get('url', ''), 'since': i.get('since', now)} for i in gate]
    for a in open_asks(state):
        items.append({'key': a['id'], 'title': a.get('title') or a['question'], 'what': a['question'], 'url': f'ask/{a["id"]}',
                      'since': a.get('opened') or a['created'], 'ask': True})
    return {'items': items, 'long': [i for i in items if now - i['since'] >= LONG_WAIT]}


# ---- pages -----------------------------------------------------------------------------------------------------------------------

# One style for every owner page (owner, 5 Dec 2026): grill-with-ui's grill.css (the repo's copy, review/grill.css), plus layout only.
GRILL_CSS = (Path(__file__).resolve().parent.parent / 'review' / 'grill.css').read_text()
STYLE = ('<meta name="viewport" content="width=device-width,initial-scale=1"><style>' + GRILL_CSS +
         '.grill-base body{max-width:1200px;margin:32px auto;padding:0 20px}.card h2{margin:0 0 12px}.opts{display:grid;gap:8px;margin:18px 0}'
         '.opt{width:100%;text-align:left;font:inherit;color:inherit}.ctx{white-space:pre-wrap}.said{margin-top:12px;font-weight:600}'
         '.old{color:var(--careful)}li{margin:8px 0}textarea{width:100%;font:inherit;color:var(--ink);background:var(--panel);'
         'border:1px solid var(--rule);border-radius:8px;padding:8px}.about{margin:16px 0}.about summary{font-weight:600;cursor:pointer}'
         '.visual{width:100%;height:78vh;border:1px solid var(--rule);border-radius:8px;margin:12px 0;background:var(--panel)}</style>')

OPEN_ORCA = '''<p><button class="grill-btn" id="orca">Open in Orca</button> <span id="orca-said"></span></p>
<script>document.getElementById('orca').onclick=function(){fetch(location.pathname+'/open-worker',{method:'POST'}).then(function(r){return r.json()}).then(function(j){
document.getElementById('orca-said').textContent=j.message||j.error})}</script>'''

ANSWER_JS = '''<script>function send(label,text){var s=document.getElementById('said');s.textContent='Sending';
fetch(location.pathname+'/answer',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({label:label,text:text||''})})
.then(function(r){return r.json()}).then(function(j){s.textContent=j.message||j.error;if(j.ok)document.querySelectorAll('button.opt,#free-send').forEach(function(b){b.disabled=true})})
.catch(function(e){s.textContent='Not sent: '+e})}
document.querySelectorAll('button.opt').forEach(function(b){b.onclick=function(){send(b.dataset.label,document.getElementById('free')?document.getElementById('free').value:'')}});
var fs=document.getElementById('free-send');if(fs)fs.onclick=function(){var t=document.getElementById('free').value;if(t.trim())send('Text',t)}</script>'''


def about(task) -> dict:
    """What the task is, from the issue's own words, shown on every ask (owner, 5 Dec 2026: never a question with no context)."""
    text = re.sub(r'<!--.*?-->', '', task.body or '', flags=re.S).strip()
    return {'title': task.title, 'step': task.step, 'body': text[:6000] + ('…' if len(text) > 6000 else '')}


def _inline(text: str) -> str:
    t = html.escape(text)
    t = re.sub(r'`([^`]+)`', r'<code>\1</code>', t)
    t = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', t)
    return re.sub(r'\[([^\]]+)\]\((https?://[^)\s]+)\)', r'<a href="\2" target="_blank">\1</a>', t)


def _md(body: str) -> str:
    """The issue's markdown as readable HTML: headings, lists, bold, code, links (the page shows the content, never only a link)."""
    out, items = [], []
    def flush():
        if items:
            out.append('<ul>' + ''.join(f'<li>{_inline(i)}</li>' for i in items) + '</ul>')
            items.clear()
    for block in re.split(r'\n\s*\n', body.strip()):
        for line in block.split('\n'):
            m = re.match(r'\s*(?:[-*]|\d+[.)])\s+(.*)', line)
            if m:
                items.append(m.group(1)); continue
            if items and line.startswith('  '):
                items[-1] += ' ' + line.strip(); continue
            flush()
            h = re.match(r'(#{1,6})\s+(.*)', line)
            if h:
                out.append(f'<h3>{_inline(h.group(2))}</h3>')
            elif line.strip():
                out.append(f'<p>{_inline(line.strip())}</p>')
        flush()
    return ''.join(out)


def _about_html(ask: dict) -> str:
    a = ask.get('about') or {}
    if not a.get('body'):
        return ''
    e = html.escape
    paras = _md(a['body'])
    return (f'<details class="about" open><summary>What this task is: {e(a.get("title", ""))} (now at {e(a.get("step") or "?")})</summary>'
            f'{paras}</details>')


def _visual_html(ask: dict) -> str:
    if ask.get('visual_url'):         # a served prototype or page: shown on the page itself, not behind a link
        u = html.escape(ask['visual_url'], quote=True)
        return f'<iframe class="visual" src="{u}"></iframe><p class="small"><a href="{u}" target="_blank">Open it full screen</a></p>'
    if not ask.get('visual'):
        return ''
    return f'<iframe class="visual" sandbox="allow-scripts" srcdoc="{html.escape(ask["visual"], quote=True)}"></iframe>'


def render_ask(ask: dict) -> str:
    e = html.escape
    if ask.get('answered'):
        body = f'<p class="said">Answered: {e(ask["answered"]["label"])}.</p>'
    else:
        rec = ask.get('recommended', 0)
        opts = ''.join(f'<button class="opt{" rec" if i == rec else ""}" data-label="{e(o["label"])}"><span class="k">{chr(65 + i)}</span><span>'
                       f'{"<div class=tag>Recommended</div>" if i == rec else ""}<b>{e(o["label"])}</b>'
                       f'{"<div class=pick-if>" + ("" if i == rec else "<b>Pick this if:</b> ") + e(o["detail"]) + "</div>" if o.get("detail") else ""}</span></button>'
                       for i, o in enumerate(ask['options']))
        free = '<p><textarea id="free" rows="4" placeholder="Or write your answer"></textarea><button class="grill-btn" id="free-send">Send answer</button></p>' if ask.get('free_text') else ''
        body = '<div class="opts">' + opts + '</div>' + free + '<div class="said" id="said"></div>' + ANSWER_JS
    links = ''.join(f'<li><a href="{e(l["url"])}" target="_blank">{e(l["label"])}</a></li>' for l in ask.get('links', []))
    return (f'<!doctype html><html class="grill-base"><meta charset="utf-8"><title>{e(ask["question"])}</title>{STYLE}<div class="card"><h2>{e(ask["question"])}</h2>'
            f'<div class="ctx body">{e(ask.get("context", ""))}</div>{_visual_html(ask)}{_about_html(ask)}{"<ul>" + links + "</ul>" if links else ""}'
            f'{OPEN_ORCA if ask.get("task") else ""}{body}</div><p class="small"><a href="../">Everything waiting on you</a></p>')


def render_list(data: dict, now: Optional[float] = None) -> str:
    e = html.escape
    now = now or time.time()

    def row(i):
        age = int((now - i['since']) // 60)
        wait = f'{age // 60} h {age % 60} min' if age >= 60 else f'{age} min'
        link = i['url']
        return f'<li><a href="{e(link)}">{e(i["title"])}</a>: {e(i["what"])} <small>(waiting {wait})</small></li>'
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


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


class AskServer:
    def __init__(self, state, on_answer: Callable[[str, str, str], dict], on_open: Optional[Callable[[str], dict]] = None,
                 token: Optional[str] = None, port: int = 0):
        self.state, self.on_answer, self.on_open = Path(state), on_answer, on_open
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
                m = re.fullmatch(r'ask/([\w-]+)', rel)
                ask = load(outer.state, m.group(1)) if m else None
                if ask is None:
                    return self._send(404, b'not found', 'text/plain')
                self._send(200, render_ask(ask).encode())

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

    def run(self) -> None:
        self.announce()
        self.httpd.serve_forever(poll_interval=0.5)


def _code_stamp() -> str:
    """The page code's version: askpage.py and grill.css, so a server started before a change is replaced."""
    here = Path(__file__).resolve()
    return f'{int(here.stat().st_mtime)}:{int((here.parent.parent / "review" / "grill.css").stat().st_mtime)}'


def ensure_server(state, argv: list, wait: float = 10.0) -> str:
    """The base url of the ask server for this state dir; starts `argv` (the dispatcher's ask-serve) when none is alive."""
    info = info_file(state)
    if info.exists():
        got = json.loads(info.read_text() or '{}')
        if _alive(got.get('pid')) and got.get('code') == _code_stamp():
            return got['url']
        if _alive(got.get('pid')):      # it runs older page code (owner, 5 Dec 2026: an old-look page after the style change): replace it
            try:
                os.kill(int(got['pid']), 15)
            except OSError:
                pass
        info.unlink(missing_ok=True)
    Path(state).mkdir(parents=True, exist_ok=True)
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.time() + wait
    while time.time() < end:
        if info.exists():
            return json.loads(info.read_text())['url']
        time.sleep(0.05)
    raise RuntimeError('the ask page server did not start')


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
        if not last:                    # the first sighting: the pages that wait opened when they were made, the clock starts now
            mark.write_text(str(now))
        elif now - last >= REOPEN_EVERY:
            url = ensure_server(state, argv)
            opener(url)
            opened.append(url)
            mark.write_text(str(now))
    return opened


def raise_now(state, ask: dict, argv: list, opener=focus.open_in_chrome) -> str:
    """For a caller with no tick of its own (ensure-loop from launchd): serve and open this ask at once."""
    url = url_for(state, ask, argv)
    opener(url)
    mark_opened(state, ask)
    return url
