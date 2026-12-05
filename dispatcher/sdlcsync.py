"""#578: when a software-factory merge changes sdlc/merge-checks.json, every repo in dispatcher.yaml gets the new managed SDLC block:
`sdlc-sync write` in a scratch clone, one docs-only PR per repo (AGENTS.md and the PR template), merged at once (ADR 0018).
The branch name carries the hash of merge-checks.json, so a repeated call finds the PR it opened and does nothing. No model call."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import List

from . import merge, prs
from .ledger import gh

ROOT = Path(__file__).resolve().parent.parent
TRIGGER = 'sdlc/merge-checks.json'
SYNC = ROOT / 'libexec' / 'sdlc-sync'


class SdlcSyncError(Exception):
    pass


def changed(files) -> bool:
    return any((f['path'] if isinstance(f, dict) else f) == TRIGGER for f in files)


def clone_url(repo: str) -> str:
    return (os.environ.get('DISPATCH_CLONE_BASE') or 'https://github.com').rstrip('/') + f'/{repo}.git'


def _git(cwd, *args, env=None) -> str:
    done = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True, check=False, env=env)
    if done.returncode:
        raise SdlcSyncError(f'git {" ".join(args)}: {(done.stderr or done.stdout).strip()[:300]}')
    return done.stdout


def branch_name() -> str:
    return 'sdlc-sync/' + hashlib.sha256((ROOT / TRIGGER).read_bytes()).hexdigest()[:8]


def sync_repo(repo: str, work: Path) -> dict:
    """One repo: {'repo', 'result': 'current' | 'pr-open' | 'merged', 'pr'}. A real failure raises SdlcSyncError."""
    branch = branch_name()
    if json.loads(gh('pr', 'list', '-R', repo, '--head', branch, '--state', 'all', '--json', 'number') or '[]'):
        return {'repo': repo, 'result': 'current', 'branch': branch}      # this version of the block was already sent
    dest = work / repo.replace('/', '__')
    if not (dest / '.git').is_dir():
        dest.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(['git', 'clone', '--quiet', clone_url(repo), str(dest)], capture_output=True, text=True, check=False)
        if done.returncode:
            raise SdlcSyncError(f'git clone {repo}: {done.stderr.strip()[:300]}')
    _git(dest, 'fetch', '--quiet', 'origin')
    base = _git(dest, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD').strip().split('/', 1)[1]
    _git(dest, 'checkout', '--quiet', '-B', branch, f'origin/{base}')
    done = subprocess.run([str(SYNC), 'write', str(dest)], capture_output=True, text=True, check=False)
    if done.returncode:
        raise SdlcSyncError(f'sdlc-sync write {repo}: {(done.stderr or done.stdout).strip()[:300]}')
    if not _git(dest, 'status', '--porcelain').strip():
        return {'repo': repo, 'result': 'current'}
    _git(dest, 'add', '-A')
    _git(dest, 'commit', '--quiet', '-m', 'Update the managed SDLC block from software-factory')
    _git(dest, 'push', '--quiet', 'origin', branch, env={**os.environ, 'DISPATCH_PUSH_OK': 'sdlc-sync'})   # the dispatcher's own PR (libexec/push-guard)
    url = gh('pr', 'create', '-R', repo, '--base', base, '--head', branch, '--title', 'Update the managed SDLC block',
             '--body', 'Written by `sdlc-sync write` after a software-factory change to sdlc/merge-checks.json. Docs only (ADR 0018).').strip()
    number = url.rstrip('/').rsplit('/', 1)[-1]
    head = prs.facts(repo, number).get('headRefOid')
    try:
        merge.run(repo, number, head, True)
    except merge.MergeError as err:
        return {'repo': repo, 'result': 'pr-open', 'pr': number, 'why': str(err)[:200]}
    return {'repo': repo, 'result': 'merged', 'pr': number}


def run(repos, work: Path, pull: bool = True) -> List[dict]:
    """Bring the dispatcher's own checkout up to the merged main, then every repo. A repo that fails is a row with `error`."""
    pulled = subprocess.run(['git', '-C', str(ROOT), 'pull', '--ff-only', '--quiet'], capture_output=True, text=True, check=False) if pull else None
    out = [] if not pulled or not pulled.returncode else [{'repo': 'software-factory', 'result': 'pull-failed', 'error': pulled.stderr.strip()[:200]}]
    for repo in repos:
        try:
            out.append(sync_repo(repo, work))
        except Exception as err:      # one repo's failure never stops the others
            out.append({'repo': repo, 'result': 'error', 'error': str(err)[:300]})
    return out
