"""The merge step of the simple core (ADR 0046). CI is never a blocker (owner, 9 Dec 2026: "if it's stop working we do those in our
Mac or VM"): green CI at the head is used when it ran; when CI is stuck, queued, cancelled or down, the repo's own checks run on the
Mac (or a VM) at that exact head, and the command and its output go on the PR as the check. Then the PR merges only at the head the
owner's Merge named: `gh pr merge --merge --match-head-commit <head>`. Deploy follows the same rule (a repo's `deploy` command runs
after the merge, from our machine when its CI cannot).

Checks run detached, so a tick never waits on them: start_checks writes a started record on the PR and spawns
`bin/factory checks <repo> <pr> <head>`, which runs the command in a clean checkout of the head and writes the result record that
core.ci_result reads."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(os.environ.get('FACTORY_CHECKOUTS') or Path.home() / '.cache' / 'factory' / 'checkouts')
TAIL = 6000     # characters of the checks' output kept on the PR


def _gh(*args) -> str:
    done = subprocess.run(['gh', *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f'gh {" ".join(args[:4])}: {done.stderr.strip()[:300]}')
    return done.stdout


def config(repo: str) -> dict:
    """The repo's entry under `core:` in dispatcher.yaml: {'checks': '<command>', 'deploy': '<command>', 'machine': 'local'}."""
    import yaml
    data = yaml.safe_load((ROOT / 'dispatcher.yaml').read_text()) or {}
    for entry in data.get('core') or ():
        if isinstance(entry, dict) and entry.get('repo') == repo:
            return entry
        if entry == repo:
            return {'repo': repo}
    return {'repo': repo}


def merge(repo: str, pr: int, head: str) -> str:
    """Merge PR `pr` only at `head`, the head the owner's Merge named. GitHub refuses when the head moved since; the next tick then sees
    the push, and the task goes back to checks for the new head."""
    now = json.loads(_gh('pr', 'view', str(pr), '-R', repo, '--json', 'headRefOid,state') or '{}')
    if now.get('state') == 'MERGED':
        return 'merged already'
    if now.get('headRefOid') != head:
        return f'head moved to {now.get("headRefOid", "")[:7]}; not merging {head[:7]}'
    try:    # the merge itself is the conflict check: `mergeable` read right after a push can still be the old head's (proof run)
        _gh('pr', 'merge', str(pr), '-R', repo, '--merge', '--match-head-commit', head)
    except RuntimeError as err:
        if 'conflict' in str(err).lower() or 'not mergeable' in str(err).lower():
            return 'conflict'
        raise
    deploy = config(repo).get('deploy')
    if deploy:
        start_detached(['deploy', repo, str(pr), head])
    return 'merged'


def start_checks(repo: str, pr: int, head: str) -> None:
    """CI is stuck or missing at `head`: run the repo's own checks on our machine, once per head."""
    body = _gh('pr', 'view', str(pr), '-R', repo, '--json', 'comments', '-q', '.comments[].body')
    if f'"head": "{head}"' in body and '<!-- factory-checks' in body:
        return
    _gh('pr', 'comment', str(pr), '-R', repo, '--body',
        f'<!-- factory-checks-started {json.dumps({"head": head, "at": time.time()})} -->\nCI did not finish at {head[:7]}; '
        f'the repo\'s own checks run on {config(repo).get("machine", "the Mac")} at that head.')
    start_detached(['checks', repo, str(pr), head])


def start_detached(args: list) -> None:
    subprocess.Popen([sys.executable, str(ROOT / 'bin' / 'factory'), *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True, cwd=str(ROOT))


def checkout(repo: str, head: str) -> Path:
    """A clean checkout of `head` in the factory's cache (a plain clone, never a git worktree)."""
    path = CACHE / repo.replace('/', '__')
    if not (path / '.git').exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['gh', 'repo', 'clone', repo, str(path), '--', '-q'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(path), 'fetch', '-q', 'origin', head], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(path), 'checkout', '-q', '--force', '--detach', head], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(path), 'clean', '-qfdx'], check=True, capture_output=True)
    return path


def run_checks(repo: str, pr: int, head: str, machine: Optional[str] = None) -> bool:
    """Run the repo's `checks` command at `head` and put the command and its output on the PR as the check for that head."""
    entry = config(repo)
    command = entry.get('checks') or 'python3 tests/run_all.py'
    where = machine or entry.get('machine') or 'local'
    started = time.time()
    if where == 'local':
        path = checkout(repo, head)
        done = subprocess.run(command, shell=True, cwd=str(path), capture_output=True, text=True, timeout=3 * 3600)
    else:   # a VM: the same steps over ssh, in the VM's own cache
        remote = (f'set -e; d=~/.cache/factory/checkouts/{repo.replace("/", "__")}; [ -d $d/.git ] || gh repo clone {repo} $d -- -q; '
                  f'cd $d; git fetch -q origin {head}; git checkout -q --force --detach {head}; git clean -qfdx; {command}')
        done = subprocess.run(['ssh', where, 'bash', '-lc', shlex.quote(remote)], capture_output=True, text=True, timeout=3 * 3600)
    out = (done.stdout + done.stderr)[-TAIL:]
    ok = done.returncode == 0
    mark = json.dumps({'head': head, 'ok': ok, 'machine': where, 'command': command, 'code': done.returncode})
    _gh('pr', 'comment', str(pr), '-R', repo, '--body',
        f'<!-- factory-checks {mark} -->\n**Checks at {head} on {where}: {"passed" if ok else "failed"}** '
        f'({int(time.time() - started)} s, exit {done.returncode}). CI did not finish, so this is the check (owner, 9 Dec 2026).\n\n'
        f'```\n$ {command}\n{out}\n```')
    return ok


def run_deploy(repo: str, pr: int, head: str) -> bool:
    entry = config(repo)
    if not entry.get('deploy'):
        return True
    path = checkout(repo, head)
    done = subprocess.run(entry['deploy'], shell=True, cwd=str(path), capture_output=True, text=True, timeout=3600)
    _gh('pr', 'comment', str(pr), '-R', repo, '--body',
        f'**Deploy at {head} on the Mac: {"done" if done.returncode == 0 else "failed"}** (exit {done.returncode}).\n\n'
        f'```\n$ {entry["deploy"]}\n{(done.stdout + done.stderr)[-TAIL:]}\n```')
    return done.returncode == 0
