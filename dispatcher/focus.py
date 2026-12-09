"""Owner gates open at once in Chrome, in the background (ADR 0020, 0021; owner 6 Dec 2026: never take his focus): `libexec/chrome-open <url>` on the Mac (plain `open` without Chrome), no queue. Every page is
served by the one Mac page server (ADR 0046). Each page opens once per url (a marker in <state>/opened)."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Optional

LOCAL_URL = re.compile(r'^https?://(?:localhost|127\.0\.0\.1):(\d+)')


class FocusError(Exception):
    pass


def _run(cmd) -> None:
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode:
        raise FocusError(f'{" ".join(cmd)}: {(done.stderr or done.stdout).strip()[:300]}')


def _slug(task) -> str:
    return f'{task.repo.replace("/", "__")}-{task.number}'


def page_url(page: str) -> str:
    """A review page on the Mac is a directory with index.html; a url is used as it is."""
    if re.match(r'^https?://', page):
        return page
    path = Path(page).expanduser()
    return (path if path.suffix else path / 'index.html').resolve().as_uri()


def open_in_chrome(url: str) -> None:
    """Chrome comes to the front with the page (owner, 2026-12-04), in the tab already showing that host:port when there is one (owner, 6 Dec
    2026: one page per port, never a second tab); plain `open` when Chrome is missing."""
    one_tab = Path(__file__).resolve().parent.parent / 'libexec' / 'chrome-open'     # one tab per page: reuses a tab on the same host:port
    try:
        _run([str(one_tab), url] if one_tab.exists() else ['open', '-g', '-a', 'Google Chrome', url])
    except FocusError:
        _run(['open', '-g', url])


def opened_url(state: Path, task, kind: str) -> Optional[str]:
    """The url this page was last opened at for this kind, or None."""
    mark = Path(state) / 'opened' / f'{_slug(task)}-{kind}'
    try:
        return mark.read_text() or None
    except OSError:
        return None


def focus(state: Path, task, kind: str, url: str) -> Optional[str]:
    """Open the page for the owner once; every page is the Mac page server's, so no tunnel (owner, 9 Dec 2026: a page tunnel bound
    [::1]:8765 next to it and Chrome's localhost:8765 reached my-pc). Returns the opened url, or None when already opened."""
    mark = Path(state) / 'opened' / f'{_slug(task)}-{kind}'
    if mark.exists() and mark.read_text() == url:
        return None
    open_in_chrome(url)
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(url)
    return url
