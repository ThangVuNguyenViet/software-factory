"""The review page served on localhost with Merge, Send back and Hold buttons (ADR 0021, #553). One server per task, started by the
dispatcher when the page opens; the URL carries a per-page token, so only the owner's browser can answer. A click calls `on_answer`
(the dispatcher's answer_review: no model call). The server ends after the first accepted answer, or after IDLE_SECONDS."""
from __future__ import annotations

import json
import os
import secrets
import threading
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional

IDLE_SECONDS = 24 * 3600
CHOICES = ('merge', 'send-back', 'hold')
TYPES = {'.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.json': 'application/json', '.svg': 'image/svg+xml',
         '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.gif': 'image/gif', '.webm': 'video/webm'}

BAR = '''<div id="owner-answer" style="position:fixed;right:16px;bottom:16px;z-index:99999;display:flex;gap:8px;align-items:flex-start;
background:#fff;color:#111;border:1px solid #bbb;border-radius:8px;padding:10px;font:14px system-ui;box-shadow:0 2px 12px #0003">
<textarea id="owner-note" rows="2" placeholder="Note for Send back" style="width:220px"></textarea>
<button data-c="merge">Merge</button><button data-c="send-back">Send back</button><button data-c="hold">Hold</button>
<span id="owner-said"></span></div>
<script>document.querySelectorAll('#owner-answer button').forEach(function(b){b.onclick=function(){
var s=document.getElementById('owner-said');s.textContent='Sending';
fetch('answer',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({choice:b.dataset.c,note:document.getElementById('owner-note').value})})
.then(function(r){return r.json()}).then(function(j){s.textContent=j.message||j.error;if(j.ok)document.querySelectorAll('#owner-answer button').forEach(function(x){x.disabled=true})})
.catch(function(e){s.textContent='Not sent: '+e})}})</script>'''


PANEL = '''<div id="owner-thread" style="position:fixed;right:16px;top:16px;z-index:99999;width:300px;max-height:70vh;overflow:auto;
background:#fff;color:#111;border:1px solid #bbb;border-radius:8px;padding:10px;font:13px system-ui;box-shadow:0 2px 12px #0003">
<div><button id="owner-worker">Open the worker</button> <span id="owner-worker-said"></span></div>
<div id="owner-msgs" style="margin:8px 0"></div>
<div id="owner-on" style="color:#555">Comment on: the whole PR</div>
<textarea id="owner-comment" rows="2" style="width:100%" placeholder="Comment for the worker"></textarea>
<button id="owner-comment-send">Send comment</button> <button id="owner-comment-clear">Whole PR</button>
<span id="owner-comment-said"></span></div>
<script>(function(){var anchor='';var $=function(i){return document.getElementById(i)};
function post(path,body){return fetch(path,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body||{})}).then(function(r){return r.json()})}
function on(a){anchor=a;$('owner-on').textContent='Comment on: '+(a||'the whole PR')}
window.addEventListener('message',function(e){var d=e.data;if(d&&d.ndNode)on('graph '+(Number(d.ndGraph)+1)+' node '+d.ndNode)});
document.addEventListener('click',function(e){var h=e.target.closest&&e.target.closest('.nd-hunk-head,.nd-hunk');if(!h)return;
var head=h.classList.contains('nd-hunk')?h.previousElementSibling:h;if(head)on('hunk '+head.textContent.trim().slice(0,120))},true);
$('owner-comment-clear').onclick=function(){on('')};
$('owner-worker').onclick=function(){post('open-worker').then(function(j){$('owner-worker-said').textContent=j.message||j.error})};
$('owner-comment-send').onclick=function(){var t=$('owner-comment').value;if(!t.trim())return;$('owner-comment-said').textContent='Sending';
post('comment',{anchor:anchor,text:t}).then(function(j){$('owner-comment-said').textContent=j.ok?'':(j.error||'Not sent');if(j.ok){$('owner-comment').value='';draw(j.thread)}})};
function draw(list){var box=$('owner-msgs');box.textContent='';(list||[]).forEach(function(m){var d=document.createElement('div');d.style.cssText='margin:4px 0;padding:4px;border-left:3px solid '+(m.who==='owner'?'#888':'#2a7');
d.textContent=(m.who==='owner'?'You':'Worker')+(m.anchor?' ('+m.anchor+')':'')+': '+m.text;box.appendChild(d)})}
function poll(){fetch('thread').then(function(r){return r.json()}).then(function(j){draw(j.thread)}).catch(function(){})}
poll();setInterval(poll,3000)})()</script>'''


def with_buttons(html: str) -> str:
    return html.replace('</body>', BAR + PANEL + '</body>', 1) if '</body>' in html else html + BAR + PANEL


_LOCK = threading.Lock()
PULL_SECONDS = 10


def thread_load(path) -> list:
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return []


def thread_add(path, who: str, text: str, anchor: str = '', reply_to: Optional[int] = None) -> dict:
    """Append one message to the page's thread file (the same shape grill-with-ui keeps per question: who, text, time)."""
    with _LOCK:
        msgs = thread_load(path)
        msg = {'id': len(msgs) + 1, 'who': who, 'text': text, 'anchor': anchor, 'at': time.strftime('%Y-%m-%dT%H:%M:%S')}
        if reply_to:
            msg['reply_to'] = reply_to
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(msgs + [msg]))
        return msg


class ReviewServer:
    def __init__(self, page: Path, on_answer: Callable[[str, str], dict], token: Optional[str] = None, port: int = 0,
                 thread: Optional[Path] = None, on_comment: Optional[Callable[[str, str], dict]] = None,
                 on_thread: Optional[Callable[[], None]] = None,
                 on_open: Optional[Callable[[], dict]] = None):
        self.page = Path(page).resolve()
        self.on_answer = on_answer
        self.thread, self.on_comment, self.on_open = thread, on_comment, on_open
        self.on_thread, self._pulled = on_thread, 0.0     # pull replies from elsewhere (the issue) at most every PULL_SECONDS
        self.token = token or secrets.token_urlsafe(16)
        self.answered = False
        server = self
        outer = lambda: server   # noqa: E731

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body: bytes, kind='text/plain'):
                self.send_response(code)
                self.send_header('content-type', kind)
                self.send_header('content-length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _rel(self):
                prefix = f'/{outer().token}/'
                path = self.path.split('?', 1)[0]
                return path[len(prefix):] if path.startswith(prefix) else None

            def do_GET(self):
                rel = self._rel()
                if rel is None:
                    return self._send(404, b'not found')
                if rel == 'thread':
                    if outer().on_thread and time.monotonic() - outer()._pulled > PULL_SECONDS:
                        outer()._pulled = time.monotonic()
                        try:
                            outer().on_thread()
                        except Exception:   # a failed pull leaves the thread as it is
                            pass
                    msgs = thread_load(outer().thread) if outer().thread else []
                    return self._send(200, json.dumps({'thread': msgs}).encode(), 'application/json')
                target = (outer().page / (rel or 'index.html')).resolve()
                if outer().page not in target.parents and target != outer().page or not target.is_file():
                    return self._send(404, b'not found')
                data = target.read_bytes()
                if target == outer().page / 'index.html':
                    data = with_buttons(data.decode()).encode()
                self._send(200, data, TYPES.get(target.suffix, 'application/octet-stream'))

            def _json(self, code, obj):
                self._send(code, json.dumps(obj).encode(), 'application/json')

            def do_POST(self):
                rel = self._rel()
                if rel == 'open-worker' and outer().on_open:
                    return self._json(200, outer().on_open())
                if rel == 'comment' and outer().on_comment:
                    try:
                        body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or b'{}')
                    except ValueError:
                        return self._json(400, {'ok': False, 'error': 'bad request'})
                    text = str(body.get('text') or '').strip()
                    if not text:
                        return self._json(400, {'ok': False, 'error': 'Write the comment first.'})
                    result = outer().on_comment(str(body.get('anchor') or ''), text)
                    result['thread'] = thread_load(outer().thread) if outer().thread else []
                    return self._json(200 if result.get('ok') else 409, result)
                if rel != 'answer':
                    return self._send(404, b'not found')
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or b'{}')
                except ValueError:
                    return self._send(400, b'{"ok":false,"error":"bad request"}', 'application/json')
                choice = body.get('choice')
                if choice not in CHOICES:
                    return self._send(400, json.dumps({'ok': False, 'error': 'unknown choice'}).encode(), 'application/json')
                if outer().answered:
                    return self._send(409, json.dumps({'ok': False, 'error': 'already answered'}).encode(), 'application/json')
                result = outer().on_answer(choice, str(body.get('note') or ''))
                outer().answered = bool(result.get('ok'))
                self._send(200 if result.get('ok') else 409, json.dumps(result).encode(), 'application/json')

        self.httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.port = self.httpd.server_address[1]

    @property
    def url(self) -> str:
        return f'http://localhost:{self.port}/{self.token}/'

    def run(self, idle: float = IDLE_SECONDS):
        """Serve until an answer is accepted (then a moment, so the browser reads the reply) or `idle` seconds pass."""
        self.httpd.timeout = 0.5
        end = time.time() + idle
        done_at = None
        while time.time() < end and (done_at is None or time.time() < done_at + 1):
            self.httpd.handle_request()
            if self.answered and done_at is None:
                done_at = time.time()
        self.httpd.server_close()


def _slug(task) -> str:
    return f'{task.repo.replace("/", "__")}-{task.number}'


def _info(state: Path, task) -> Path:
    return Path(state) / 'review-serve' / f'{_slug(task)}.json'


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def ensure(state: Path, task, page: Path, head: str, argv: list, wait: float = 10.0) -> str:
    """The served url for this task's page at this head. Starts `argv` (the dispatcher's review-serve, which writes the info file once
    it listens) when none is running for this head; a new head replaces the old server."""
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


def announce(state: Path, task, server: ReviewServer, head: str):
    info = _info(state, task)
    info.parent.mkdir(parents=True, exist_ok=True)
    tmp = info.with_suffix('.tmp')
    tmp.write_text(json.dumps({'url': server.url, 'pid': os.getpid(), 'head': head, 'page': str(server.page)}))
    tmp.replace(info)


def stop(state: Path, task) -> bool:
    info = _info(state, task)
    if not info.exists():
        return False
    try:
        pid = int(json.loads(info.read_text()).get('pid'))
        if pid != os.getpid():          # the server answering a click ends itself after the reply
            os.kill(pid, 15)
    except (OSError, ValueError, TypeError):
        pass
    info.unlink(missing_ok=True)
    return True
