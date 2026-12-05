"""Review pages built on brother-vm stay on the VM; copy one to the Mac's ~/review-staging/<repo>-pr-<n>/ with rsync (owner, 4 Dec)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

VM_HOST = 'brother-vm'


class PageError(Exception):
    pass


def mac_path(repo: str, number) -> Path:
    root = Path(os.environ.get('REVIEW_STAGING') or Path.home() / 'review-staging')
    return root / f'{repo.split("/")[1]}-pr-{number}'


def fetch(repo: str, number, remote_path: str, host: str = VM_HOST) -> str:
    dest = mac_path(repo, number)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # the page's folder is copied; a worker may name the folder or its index.html (acceptance test, 4 Dec 2026)
    folder = remote_path.rstrip('/')
    if folder.endswith('.html'):
        folder = folder.rsplit('/', 1)[0]
    cmd = ['rsync', '-a', f'{host}:{folder}/', f'{dest}/']
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode and 'No such file' in done.stderr:
        # the folder is not on the VM: the page already sits on the Mac (fetched before, or recorded as a Mac path)
        for have in (dest, Path(folder).expanduser()):
            if (have / 'index.html').is_file():
                return str(have)
    if done.returncode:
        raise PageError(f'{" ".join(cmd)}: {done.stderr.strip()[:300]}')
    return str(dest)
