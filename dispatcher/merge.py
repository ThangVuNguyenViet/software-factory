"""The merge seam: runs the merge, only after ledger.require_merge_allowed. Every repo merges with `gh pr merge <n> -R <repo> --merge`,
never pinned to a head (owner, 7 Dec 2026; sf#782 retired `bin/ship merge`). A PR with screen pairs gets its UI baseline promoted first,
a step of its own before the merge (libexec/ui_baseline.py): the reviewed after images become the baseline in one commit pushed to the PR
branch, and the merge carries it. A promotion that cannot run is a note and the merge goes on without it."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASELINE = Path(__file__).resolve().parent.parent / 'libexec' / 'ui_baseline.py'
HEAD_TRIES, HEAD_WAIT = 10, 2       # a pushed baseline commit shows on GitHub's PR a moment later; the merge waits for it, at most ~20 s


class MergeError(Exception):
    pass


def command(repo: str, number) -> list:
    return ['gh', 'pr', 'merge', str(number), '-R', repo, '--merge']    # never pinned to a head (owner, 7 Dec 2026)


def promote_baseline(repo: str, number) -> dict:
    """{'head': the baseline commit on the PR branch or None, 'note': one line or None}. Never raises: a failure is the note."""
    cmd = [os.environ['DISPATCH_UI_BASELINE']] if os.environ.get('DISPATCH_UI_BASELINE') else [sys.executable, str(BASELINE)]
    cmd += ['promote', '--repo', repo, '--pr', str(number)]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=1800)
        got = json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else {}
    except (OSError, subprocess.SubprocessError, ValueError) as err:
        return {'head': None, 'note': f'the baseline was not promoted ({err}); merged without it'}
    if done.returncode or not isinstance(got, dict):
        return {'head': None, 'note': f'the baseline was not promoted ({(done.stderr or done.stdout).strip()[-200:]}); merged without it'}
    return {'head': got.get('head'), 'note': got.get('note')}


def wait_for_head(repo: str, number, sha: str, sleep=time.sleep) -> bool:
    """GitHub shows `sha` as the PR's head, so the unpinned merge carries the baseline commit."""
    from .ledger import GhError, gh
    for attempt in range(HEAD_TRIES):
        try:
            if json.loads(gh('pr', 'view', str(number), '-R', repo, '--json', 'headRefOid') or '{}').get('headRefOid') == sha:
                return True
        except (GhError, ValueError):
            pass
        if attempt < HEAD_TRIES - 1:
            sleep(HEAD_WAIT)
    return False


def run(repo: str, number, screens: bool = False) -> dict:
    """The baseline promotion when the PR has screen pairs, then the merge. Returns the promotion's {'head', 'note'}."""
    baseline = promote_baseline(repo, number) if screens else {'head': None, 'note': None}
    if baseline.get('head') and not wait_for_head(repo, number, baseline['head']):
        raise MergeError(f'the baseline commit {baseline["head"][:9]} is not on PR #{number} yet; the merge runs again next tick')
    cmd = command(repo, number)
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    said = (done.stderr or done.stdout).strip()
    if done.returncode and 'draft' in said.lower():      # no PR is ever a draft (owner, 2026-11-15): mark a leftover one ready, merge again
        subprocess.run(['gh', 'pr', 'ready', str(number), '-R', repo], capture_output=True, text=True, check=False)
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
        said = (done.stderr or done.stdout).strip()
    if done.returncode and 'already merged' not in said.lower():     # a tick that merged and stopped before it closed the task
        raise MergeError(f'{" ".join(cmd)}: {said[:600]}')
    return baseline


CONFLICT_WORDS = ('conflicts with', 'CONFLICT', 'cannot be cleanly created', 'merge conflict')   # gh's 'not mergeable: the base branch policy' is no conflict


def conflict(err: Exception) -> bool:
    """A real conflict with main: the PR's implementor resolves it (AGENTS.md: fixing conflicts never needs the owner), never a factory fix."""
    return any(w in str(err) for w in CONFLICT_WORDS)


FAILS_BEFORE_OWNER = 3      # any other merge failure retries on the next tick; the third in a row asks the owner (owner, 6 Dec 2026)


def reason(err: Exception) -> str:
    """The merge tool's own words, without the command line in front."""
    text = str(err)
    for mark in ('Not merged:', 'not mergeable', 'Head branch'):
        at = text.find(mark)
        if at >= 0:
            return text[at:].strip()
    return text.split(': ', 1)[-1].strip()


MERGEABLE = {'MERGEABLE': 'clean', 'CONFLICTING': 'conflicting'}


def mergeable(repo: str, number) -> str:
    """The pre-merge check's read (ADR 0031): GitHub's mergeable state of the PR. MERGEABLE -> 'clean', CONFLICTING -> 'conflicting';
    UNKNOWN (GitHub has not computed it yet, as for a while after main moves) or a failed read -> 'unknown', looked at again next tick."""
    from .ledger import GhError, gh
    try:
        got = json.loads(gh('pr', 'view', str(number), '-R', repo, '--json', 'mergeable') or '{}')
    except (GhError, ValueError):
        return 'unknown'
    return MERGEABLE.get(str(got.get('mergeable') or '').upper(), 'unknown') if isinstance(got, dict) else 'unknown'
