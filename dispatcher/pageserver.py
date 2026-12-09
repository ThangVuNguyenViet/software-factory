"""The one page server of the simple core (ADR 0046): a launchd service on the Mac that serves every page waiting on the owner by task
id (the spec page a design worker named, the review page the Mac built for the PR head) with the buttons of the state the task is in.
A click writes an answer record on the issue and advances that task at once (dispatcher/core.py#advance), so the tick is only the
safety net. Nothing is kept here: the page is read from the issue on every request, and an answer that arrives twice finds the task
moved on and changes nothing (the model's AnswerOnce).

Routes: GET / (what waits on the owner), GET /t/<owner>/<repo>/<n> (the task's page), GET /f/<owner>/<repo>/<n>/<file> (the page's
files), POST /a/<owner>/<repo>/<n> (an answer: gate, head, note)."""
from __future__ import annotations

import html
import json
import mimetypes
import os
import re
import subprocess
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from . import core

PORT = int(os.environ.get('FACTORY_PAGES_PORT') or 8765)
STAGING = Path(os.environ.get('FACTORY_REVIEW_STAGING') or Path.home() / 'review-staging')
ROOT = Path(__file__).resolve().parent.parent
BUTTONS = {
    'waiting-spec': (('spec', 'Approve spec', 'The build starts on this spec.'),
                     ('change', 'Change', 'The design worker changes the spec with your note.')),
    'waiting-merge': (('merge', 'Merge', 'Merges this head once its checks are green.'),
                      ('back', 'Send back', 'The build worker fixes it with your note.'),
                      ('hold', 'Hold', 'Nothing more happens until you say.')),
}


def url(task: core.Task) -> str:
    return f'http://127.0.0.1:{PORT}/t/{task.repo}/{task.number}'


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
    task = find(repo, number)
    if task is None:
        return 'Saved.'
    before = task.state
    for event in core.events_of(task, __import__('time').time()):
        task = core.advance(task, event)
    return f'Saved. The task is {task.state}.' if task.state != before else 'Saved.'


def find(repo: str, number: int) -> Optional[core.Task]:
    got = json.loads(core.gh('issue', 'view', str(number), '-R', repo, '--json', 'number,title,body,labels,comments,state') or '{}')
    return core.parse(repo, got)


def render(task: core.Task, said: str = '') -> str:
    buttons = BUTTONS.get(task.state, ())
    form = ''.join(f'<button name="gate" value="{g}" title="{html.escape(why)}">{html.escape(label)}</button>' for g, label, why in buttons)
    frame = f'<iframe src="/f/{task.repo}/{task.number}/{page_file(task).name}"></iframe>' if page_file(task) else ''
    waits = (f'<form method="post" action="/a/{task.repo}/{task.number}"><input type="hidden" name="head" value="{task.head}">'
             f'<textarea name="note" placeholder="A note for the worker (optional)"></textarea><div>{form}</div></form>') if buttons else \
        '<p>Nothing here waits on you.</p>'
    return f'''<!doctype html><meta charset="utf-8"><title>{html.escape(task.title)}</title>
<style>body{{margin:0;font:15px system-ui;display:flex;flex-direction:column;height:100vh}}header{{padding:10px 16px;border-bottom:1px solid #ddd}}
iframe{{flex:1;border:0;width:100%}}form{{display:flex;gap:8px;align-items:flex-start}}textarea{{flex:1;height:38px}}
button{{padding:8px 14px;font:inherit}}.said{{color:#06c}}</style>
<header><b>{html.escape(task.id)}</b> {html.escape(task.title)} · {html.escape(task.state)}{f" · PR #{task.pr} at {task.head[:7]}" if task.pr else ""}
{f'<p class="said">{html.escape(said)}</p>' if said else ''}{waits}</header>{frame}'''


def waiting_list(repos) -> str:
    rows = []
    for repo in repos:
        try:
            rows += [t for t in core.load(repo) if t.state in BUTTONS]
        except RuntimeError:
            continue
    items = ''.join(f'<li><a href="/t/{t.repo}/{t.number}">{html.escape(t.id)}</a> {html.escape(t.title)} · {t.state}</li>' for t in rows)
    return f'<!doctype html><meta charset="utf-8"><title>Waiting on you</title><ul>{items or "<li>Nothing waits on you.</li>"}</ul>'


class Handler(BaseHTTPRequestHandler):
    repos: tuple = ()

    def _send(self, code: int, body: bytes, kind: str = 'text/html; charset=utf-8') -> None:
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _task(self, parts):
        repo, number = f'{parts[0]}/{parts[1]}', int(parts[2])
        return find(repo, number)

    def do_GET(self):   # noqa: N802
        parts = [urllib.parse.unquote(p) for p in self.path.split('?')[0].strip('/').split('/') if p]
        try:
            if not parts:
                return self._send(200, waiting_list(self.repos).encode())
            if parts[0] == 't' and len(parts) == 4:
                task = self._task(parts[1:])
                said = urllib.parse.parse_qs(self.path.partition('?')[2]).get('said', [''])[0]
                return self._send(200, render(task, said).encode()) if task else self._send(404, b'No such task')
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
        parts = [urllib.parse.unquote(p) for p in self.path.strip('/').split('/') if p]
        if parts[:1] != ['a'] or len(parts) != 4:
            return self._send(404, b'Not found')
        form = urllib.parse.parse_qs(self.rfile.read(int(self.headers.get('Content-Length') or 0)).decode())
        said = answer(f'{parts[1]}/{parts[2]}', int(parts[3]), form.get('gate', [''])[0], form.get('head', [''])[0], form.get('note', [''])[0])
        self.send_response(303)
        self.send_header('Location', f'/t/{parts[1]}/{parts[2]}/{parts[3]}?said={urllib.parse.quote(said)}')
        self.end_headers()

    def log_message(self, *args):
        pass


def serve(repos, port: int = PORT) -> None:
    Handler.repos = tuple(repos)
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()
