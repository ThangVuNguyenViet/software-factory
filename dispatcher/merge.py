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
from typing import Optional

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


BEHIND_WORDS = ('not up to date with the base', 'out-of-date with the base', 'out of date with the base')


def behind(err: Exception) -> bool:
    """GitHub refused the merge because the branch lacks main's newest commits (a branch rule): its branch update brings them in."""
    return any(w in str(err).lower() for w in BEHIND_WORDS)


def reason(err: Exception) -> str:
    """The merge tool's own words, without the command line in front."""
    text = str(err)
    for mark in ('Not merged:', 'not mergeable', 'Head branch'):
        at = text.find(mark)
        if at >= 0:
            return text[at:].strip()
    return text.split(': ', 1)[-1].strip()


def update_branch(repo: str, number, head: str) -> str:
    """GitHub's branch update (ADR 0035): merge main into the PR's branch, never pinned to a head (owner, 7 Dec 2026). 'updated' (GitHub took it;
    the new head shows on a later read), 'conflict' (GitHub says the merge conflicts: a real overlap, the implementor's), or 'failed'."""
    from .ledger import GhError, gh
    try:
        gh('api', '-X', 'PUT', f'repos/{repo}/pulls/{number}/update-branch')
    except GhError as err:
        return 'conflict' if 'merge conflict' in str(err).lower() else 'failed'
    return 'updated'


TURN_WAIT = 'merges after'      # a wait for the merge turn is never quiet: the change gate ticks it again (bin/dispatch)


def turn(task, tasks, merged=frozenset(), waits=None, head_of=None) -> Optional[str]:
    """One approved merge at a time per repo, oldest first (ADR 0035; owner, 7 Dec 2026). None when this PR may merge now; else one
    line saying what it merges after: a PR of the same repo merged this tick (`merged`: the repos), or an older approved PR (a lower PR
    number) waits at the merge gate. An older PR that cannot merge first never holds it up: one stopped or held, whose merge failed three
    times and waits on the owner, or that waits on another ticket (stacked on it or blocked by it: an open task here, or what `waits`,
    stack.merge_waits with GitHub, says; `head_of` reads an older PR's head, which the tick's task list lacks). A docs-only PR needs no approval and keeps only the one-per-tick limit (critic, PR #785)."""
    pr = _number(task.artifacts.get('pr'))
    if task.repo in merged:
        return f'{TURN_WAIT} the PR of {task.repo} that merged this tick: PR #{pr} merges on the next tick, once GitHub has seen main move.'
    if getattr(task, 'docs_only', False):
        return None
    for other in sorted(tasks, key=lambda t: _number(t.artifacts.get('pr'))):
        n = _number(other.artifacts.get('pr'))
        if (other.id == task.id or other.repo != task.repo or not n or n >= pr or other.step != 'merge-gate'
                or 'merge' not in other.approvals or other.stopped or other.held or _waits_on(other, task)):
            continue
        head = other.head or (head_of(other) if head_of else None)     # the tick's task list has no head: `head_of` reads it
        if head and int(other.artifacts.get(f'merge-fails-{head[:12]}') or 0) >= FAILS_BEFORE_OWNER:
            continue
        if _blocked(other, tasks) or (waits is not None and waits(other)):
            continue
        return f'{TURN_WAIT} PR #{n} ({other.id}), approved earlier: one approved merge at a time per repo, oldest first.'
    return None


def _number(pr) -> int:
    try:
        return int(str(pr or '').rsplit('/', 1)[-1])
    except ValueError:
        return 0


def _blocked(other, tasks) -> bool:
    """`other` waits on an open task of this tick: its stack base (not yet retargeted) or a ticket it is blocked by."""
    from .stack import from_body
    arts = other.artifacts
    refs = set(from_body(other)) | {k.split('-', 2)[2] for k in arts if k.startswith(('prose-linked-', 'hot-stack-'))}
    if arts.get('stack-on') and not arts.get('stack-retargeted'):
        refs.add(arts['stack-on'])
    return any(t.id in refs and t.id != other.id and t.step != 'done' for t in tasks)


def _waits_on(other, task) -> bool:
    """`other` waits on `task`'s merge: it is stacked on it, or its ticket is blocked by it."""
    from .stack import from_body
    arts = other.artifacts
    return (arts.get('stack-on') == task.id or bool(arts.get(f'prose-linked-{task.id}')) or bool(arts.get(f'hot-stack-{task.id}'))
            or task.id in from_body(other))


def required_check(rollup, name: str, now: float, seen: Optional[float] = None) -> tuple:
    """STUB(sf#878): built in the next commit."""
    return 'unbuilt', ''


def down_since(rollup, name: str, seen: Optional[float] = None) -> Optional[float]:
    """STUB(sf#878): built in the next commit."""
    return 0.0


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
