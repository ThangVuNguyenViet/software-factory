"""The page keeper (#700, sf#691 ticket 1, ADR 0030): owner pages outlive their worker.

Each fast tick, after the waiting list is written, every grill page and session page on it is probed from the Mac (HTTP GET of the page's
/listener, 3 s, which names the session the server serves). A page that does not answer for its own session is brought back:

- Mac page: its grill-with-ui session folder is served again on the same port, started by the tick (its own session, so no Orca terminal
  owns it and a worker that ends takes nothing with it).
- brother-vm page: when the Mac's tunnel dropped (`focus.tunnel_alive`, which also clears a dead control socket) it is opened again; when the
  page still does not answer, the folder is served again on the VM over ssh with setsid, outside any worker terminal.

A port that answers for another session is never taken over; a page first listed this minute is left to the worker that just started it.
The keeper never opens a browser tab. Before #700 Mac grill pages died with their worker and 8 of 11 VM pages were unreachable (7 Dec 2026)."""
from __future__ import annotations

import json
import os
import posixpath
import shlex
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
from urllib.parse import urlsplit, urlunsplit

from . import askpage, focus, reviewsession

PROBE_SECONDS = 3
FIRST_MINUTE = 60           # a page listed less than this ago was just started (and opened) by its worker
REMOTE_SERVER = '~/.agents/skills/grill-with-ui/server.mjs'


def pages(state: Path, waiting: list, open_tasks=None) -> list:
    """The pages to keep: the grill pages on the waiting list (with their session folder and machine) whose task is still open, and the pages
    sessions registered with `dispatch page` (on the Mac) that are not finished."""
    out = []
    for item in waiting:
        if not item.get('session') or not item.get('url'):
            continue        # a review page is served by the tick's own review server; an entry from before #700 has no session
        if open_tasks is not None and item.get('task') and item['task'] not in open_tasks:
            continue
        out.append(item)
    for row in askpage.open_pages(state):
        out.append({**row, 'machine': 'local'})
    return out


def probe(url: str) -> Optional[str]:
    """The session the page's server serves, or None when nothing answers (refused, timed out, an error status)."""
    parts = urlsplit(url)
    listener = urlunsplit((parts.scheme, parts.netloc, '/listener', parts.query, ''))      # keeps a ?t= token
    try:
        with urllib.request.urlopen(listener, timeout=PROBE_SECONDS) as got:
            return str(json.loads(got.read().decode() or '{}').get('session') or '')
    except (OSError, ValueError, urllib.error.URLError):
        return None


def _same(a: str, b: str) -> bool:
    return posixpath.normpath(str(a)) == posixpath.normpath(str(b))


def _port(url: str) -> Optional[int]:
    try:
        return urlsplit(url).port
    except ValueError:
        return None


def serve_here(session: str, port: int) -> None:
    """`server.mjs serve --detach` on the Mac in its own session: it outlives this tick and any terminal."""
    env = {k: v for k, v in os.environ.items() if k not in ('ORCA_TERMINAL_HANDLE', 'ORCA_ENVIRONMENT')}   # the page's Open-in-Orca stays the worker's
    subprocess.run([reviewsession.node(), str(reviewsession.grill_home() / 'server.mjs'), 'serve', '--session', session, '--port', str(port), '--detach'],
                   stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=30, env=env, start_new_session=True)


def serve_there(host: str, session: str, port: int) -> None:
    """The same on another machine over ssh; setsid puts the server outside the ssh session and every Orca terminal."""
    cmd = f'setsid node {REMOTE_SERVER} serve --session {shlex.quote(session)} --port {port} --detach < /dev/null'
    subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', host, cmd], stdin=subprocess.DEVNULL, capture_output=True,
                   text=True, check=False, timeout=45)


def _who(item: dict):
    repo, _, number = str(item.get('task') or f'page/{item.get("key")}#0').partition('#')
    return SimpleNamespace(repo=repo, number=number)


def keep_one(state: Path, item: dict) -> Optional[dict]:
    """Bring one page back when it does not answer for its session. Returns what was done, or None when it is up."""
    url, session = item['url'], item['session']
    machine = item.get('machine') or 'local'
    record = {'action': 'page-keep', 'key': item.get('key'), 'machine': machine, 'url': url}
    got = probe(url)
    if got is not None and _same(got, session):
        return None
    if got:     # something else serves this port: never take it over (design doc, Risks)
        return {**record, 'did': 'wrong-page', 'up': False, 'why': f'the port serves {got}'}
    port = _port(url)
    if not port:
        return {**record, 'did': 'failed', 'up': False, 'why': 'the url names no port'}
    try:
        if machine == 'local':
            serve_here(session, port)
            did = 'serve'
        else:
            did = None
            if not focus.tunnel_alive(state, _who(item), machine):
                focus.tunnel(state, _who(item), url, machine)
                did = 'tunnel'
                got = probe(url)
            if got is None or not _same(got, session):
                serve_there(machine, session, port)
                did = 'serve' if did is None else 'tunnel+serve'
    except (focus.FocusError, OSError, subprocess.TimeoutExpired) as err:
        return {**record, 'did': 'failed', 'up': False, 'why': str(err)[:300]}
    got = probe(url)
    return {**record, 'did': did, 'up': got is not None and _same(got, session)}


def keep(state: Path, config, waiting: list, open_tasks=None, now: Optional[float] = None) -> list:
    """One pass: one record per page the keeper acted on (for the tick log). Never opens a browser tab, never raises for one page.
    Each page it probed gets `reachable` set on its item (#764): whether it answers from the Mac after this pass."""
    now = now or time.time()
    out = []
    for item in pages(Path(state), waiting, open_tasks):
        if now - float(item.get('since') or 0) < FIRST_MINUTE:
            continue
        try:
            done = keep_one(Path(state), item)
        except Exception as err:        # noqa: BLE001 -- one page's failure never stops the others or the tick
            done = {'action': 'page-keep', 'key': item.get('key'), 'did': 'failed', 'up': False, 'why': f'{type(err).__name__}: {err}'[:300]}
        item['reachable'] = done is None or bool(done.get('up'))
        if done:
            out.append(done)
    return out
