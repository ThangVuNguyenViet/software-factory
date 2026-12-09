"""The owner's pages Chrome: the one Chrome session, apart from the owner's main Chrome, that shows the pages waiting on him (grill,
review, one-question pages). Owner, 9 Dec 2026: "let's have a separated Chrome session window, only for html need me pages"; owner,
10 Dec 2026 (sf#997): pages opened in two Chrome windows; open them only in the other Chrome session, never in the main one, and
never take focus.

Two things open pages there, and both go through this module so they agree on the session and on what "the same page" is:
  - libexec/chrome-open URL (the dispatcher's focus.open_in_chrome, askpage, grill-with-ui's --open): opens one page now.
  - bin/needs-you-tabs (launchd, every 15 s): keeps that window holding exactly the pages that wait on the owner.

The session is a Chrome of its own (--user-data-dir ~/.needs-you-chrome, DevTools on 127.0.0.1:9333), started with `open -g -n`
(in the background, a new instance) and driven over DevTools only. Nothing here talks to the main Chrome (no AppleScript, no
`open -a 'Google Chrome' <url>`, which LaunchServices hands to the main instance). A page opened by chrome-open is recorded in
needs-you-opened.json, so the ticker keeps its tab until an Orca item takes it over (or it stops answering), instead of closing it
as "not waiting" in the seconds before the item links it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HOME = Path.home()
PROFILE = Path(os.environ.get('OWNER_CHROME_PROFILE') or HOME / '.needs-you-chrome')
DEVTOOLS = os.environ.get('OWNER_CHROME_DEVTOOLS') or 'http://127.0.0.1:9333'
OPEN = os.environ.get('OWNER_CHROME_OPEN') or 'open'
APP = Path(os.environ.get('OWNER_CHROME_APP') or '/Applications/Google Chrome.app')
OPENED = Path(os.environ.get('OWNER_CHROME_OPENED') or HOME / '.orca' / 'bots' / 'god' / 'needs-you-opened.json')
KEEP = 24 * 3600        # a page chrome-open opened that no Orca item ever links keeps its tab this long at most


class OwnerChromeError(Exception):
    pass


def norm(url: str) -> str:
    """The page a url shows: scheme, host (localhost is 127.0.0.1) and path; the query (a grill token) and the fragment do not count."""
    u = urllib.parse.urlsplit(url.replace('://localhost:', '://127.0.0.1:').replace('://localhost/', '://127.0.0.1/'))
    return f'{u.scheme}://{u.netloc}{u.path.rstrip("/") or "/"}'


def devtools(path: str, method: str = 'GET'):
    req = urllib.request.Request(f'{DEVTOOLS}{path}', method=method)
    with urllib.request.urlopen(req, timeout=4) as r:
        body = r.read()
    return json.loads(body) if body.strip().startswith((b'[', b'{')) else body


def running() -> bool:
    try:
        devtools('/json/version')
        return True
    except Exception:  # noqa: BLE001 -- refused, timeout: the session is not up
        return False


def start(first: str = 'about:blank') -> None:
    """Start the pages Chrome in the background (`open -g -n`: a new instance; the owner's focus stays where it is), showing `first`."""
    if not APP.exists() and not (HOME / 'Applications' / 'Google Chrome.app').exists():
        raise OwnerChromeError('Google Chrome is not installed; the page is not opened (never in another browser: sf#997)')
    PROFILE.mkdir(parents=True, exist_ok=True)
    port = urllib.parse.urlsplit(DEVTOOLS).port or 9333
    done = subprocess.run([OPEN, '-g', '-n', '-a', 'Google Chrome', '--args', f'--user-data-dir={PROFILE}', f'--remote-debugging-port={port}',
                           '--no-first-run', '--no-default-browser-check', first], capture_output=True, text=True, check=False)
    if done.returncode:
        raise OwnerChromeError(f'open Google Chrome: {(done.stderr or done.stdout).strip()[:300]}')


def pages() -> list:
    return [t for t in devtools('/json/list') if t.get('type') == 'page']


def open_page(url: str) -> str:
    """Show `url` in the pages Chrome, once: 'started' (the session was down and starts on it), 'already' (a tab shows it),
    'replaced' (a tab showed the same page at another url, e.g. an old token: it is closed and the page opened again) or 'opened'."""
    remember(url)
    if not running():
        start(url)
        return 'started'
    key = norm(url)
    same = [t for t in pages() if t.get('url', '').startswith('http') and norm(t['url']) == key]
    if any(t['url'] == url for t in same):
        for extra in [t for t in same if t['url'] != url]:
            devtools(f'/json/close/{extra["id"]}')
        return 'already'
    for t in same:
        devtools(f'/json/close/{t["id"]}')
    # /json/new adds a tab without activating Chrome (never /json/activate: that raises the window over the owner's work)
    devtools(f'/json/new?{urllib.parse.quote(url, safe="")}', 'PUT')
    return 'replaced' if same else 'opened'


def opened() -> dict:
    """norm(url) -> {'url', 'at'} for each page chrome-open opened that the ticker has not handed to an Orca item yet."""
    try:
        got = json.loads(OPENED.read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save_opened(rows: dict) -> None:
    OPENED.parent.mkdir(parents=True, exist_ok=True)
    tmp = OPENED.with_suffix('.tmp')
    tmp.write_text(json.dumps(rows, indent=1))
    tmp.replace(OPENED)


def remember(url: str, now: float | None = None) -> None:
    rows = opened()
    rows[norm(url)] = {'url': url, 'at': now if now is not None else time.time()}
    save_opened(rows)


def main(argv: list) -> int:
    if len(argv) != 1:
        print('usage: chrome-open URL', file=sys.stderr)
        return 2
    try:
        print(open_page(argv[0]))
    except (OwnerChromeError, OSError) as err:
        print(f'chrome-open: {err}', file=sys.stderr)
        return 1
    return 0
