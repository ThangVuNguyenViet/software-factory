"""Owner gates open at once in Chrome, in the background (ADR 0020, 0021; owner 6 Dec 2026: never take his focus): `libexec/chrome-open <url>` on the Mac (plain `open` without Chrome), no queue. A grill page served on brother-vm
is reached through an SSH tunnel held while the design session lasts. Each page opens once per url (a marker in <state>/opened)."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Optional

VM_HOST = 'brother-vm'
LOCAL_URL = re.compile(r'^https?://(?:localhost|127\.0\.0\.1):(\d+)')


class FocusError(Exception):
    pass


def _run(cmd) -> None:
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode:
        raise FocusError(f'{" ".join(cmd)}: {(done.stderr or done.stdout).strip()[:300]}')


def _slug(task) -> str:
    return f'{task.repo.replace("/", "__")}-{task.number}'


def _socket(state: Path, task) -> Path:
    # A Unix socket path must stay under ~104 bytes on macOS, and ssh appends a random suffix while it binds, so the socket lives
    # in a short directory named by a hash of the state dir and task (a long home + repo slug failed on 4 Dec 2026).
    import hashlib
    key = hashlib.sha1(f'{Path(state).resolve()}|{_slug(task)}'.encode()).hexdigest()[:12]
    return Path(os.environ.get('DISPATCH_TUNNEL_DIR', '/tmp/god-tunnels')) / f'{key}.sock'


def tunnel(state: Path, task, url: str, host: str = VM_HOST) -> bool:
    """Forward the page's port from the Mac to the VM, held in the background by ssh's control socket. False when already up."""
    port = LOCAL_URL.match(url)
    if not port:
        return False
    sock = _socket(state, task)
    sock.parent.mkdir(parents=True, exist_ok=True)
    if sock.exists():
        return False
    cmd = ['ssh', '-f', '-N', '-M', '-S', str(sock), '-o', 'ExitOnForwardFailure=yes', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
    # The far end is 127.0.0.1, never `localhost`: grill-with-ui listens on 127.0.0.1 only, and on my-pc sshd runs on Windows, where
    # `localhost` resolves to ::1, which WSL does not forward, so every page there answered "This page isn't working" (9 Dec 2026).
           '-o', 'ServerAliveInterval=30', '-L', f'127.0.0.1:{port.group(1)}:127.0.0.1:{port.group(1)}', host]
    # bound to 127.0.0.1 only: on ::1 (the default) it sat next to the Mac's own page server on 8765 and took Chrome's localhost (9 Dec 2026)
    # ssh -f keeps running in the background with whatever stdout/stderr it was given: captured pipes never reach EOF and the tick
    # hangs (19 minutes on 4 Dec 2026, acceptance test). So no pipes: stderr goes to a file read after ssh's foreground part exits.
    import tempfile
    with tempfile.TemporaryFile(mode='w+') as err:
        try:
            done = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, check=False, timeout=60)
        except subprocess.TimeoutExpired:
            raise FocusError(f'{" ".join(cmd)}: timed out')
        if done.returncode:
            err.seek(0)
            raise FocusError(f'{" ".join(cmd)}: {err.read().strip()[:300]}')
    return True


def tunnel_alive(state: Path, task, host: str = VM_HOST) -> bool:
    """The task's tunnel still forwards: `ssh -S <sock> -O check <host>`. A socket file whose ssh died is removed, so `tunnel` opens a new one
    (#700: 8 of 11 VM pages were unreachable on 7 Dec 2026 because a dead socket made `tunnel` think it was up)."""
    sock = _socket(state, task)
    if not sock.exists():
        return False
    try:
        done = subprocess.run(['ssh', '-S', str(sock), '-O', 'check', host], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              check=False, timeout=15)
        alive = done.returncode == 0
    except subprocess.TimeoutExpired:
        alive = False
    if not alive:
        sock.unlink(missing_ok=True)
    return alive


def close(state: Path, task, host: Optional[str] = None) -> bool:
    """End the task's tunnel (the design session is over). False when there was none. The host is the machine the task ran on."""
    host = host or getattr(task, 'machine', None) or VM_HOST
    sock = _socket(state, task)
    if not sock.exists():
        return False
    subprocess.run(['ssh', '-S', str(sock), '-O', 'exit', host], capture_output=True, text=True, check=False)
    sock.unlink(missing_ok=True)
    return True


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


def focus(state: Path, task, kind: str, url: str, remote: Optional[str] = None) -> Optional[str]:
    """Open the page for the owner once. remote = the machine serving it when it is not the Mac: a tunnel is opened first.
    Returns the opened url, or None when this url was already opened for this kind."""
    mark = Path(state) / 'opened' / f'{_slug(task)}-{kind}'
    if mark.exists() and mark.read_text() == url:
        return None
    if remote and remote != 'local':
        tunnel(state, task, url, remote)
    open_in_chrome(url)
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(url)
    return url
