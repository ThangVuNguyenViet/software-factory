"""The review page served on localhost with Merge, Send back and Hold buttons (ADR 0021, #553). One server per task, started by the
dispatcher when the page opens; the URL carries a per-page token, so only the owner's browser can answer. A click calls `on_answer`
(the dispatcher's answer_review: no model call). The server ends after the first accepted answer, or after IDLE_SECONDS."""
from __future__ import annotations

import json
import os
import secrets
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


def with_buttons(html: str) -> str:
    return html.replace('</body>', BAR + '</body>', 1) if '</body>' in html else html + BAR


class ReviewServer:
    def __init__(self, page: Path, on_answer: Callable[[str, str], dict], token: Optional[str] = None, port: int = 0):
        self.page = Path(page).resolve()
        self.on_answer = on_answer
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
                target = (outer().page / (rel or 'index.html')).resolve()
                if outer().page not in target.parents and target != outer().page or not target.is_file():
                    return self._send(404, b'not found')
                data = target.read_bytes()
                if target == outer().page / 'index.html':
                    data = with_buttons(data.decode()).encode()
                self._send(200, data, TYPES.get(target.suffix, 'application/octet-stream'))

            def do_POST(self):
                if self._rel() != 'answer':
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
