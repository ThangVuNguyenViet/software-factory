"""The merge seam: runs the merge, only after ledger.require_merge_allowed. software-factory merges with gh (its own rule); every other
repo goes through bin/ship merge. ADR 0018: a docs-only PR merges with gh."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Optional

GH_REPOS = ('ThangVuNguyenViet/software-factory',)
SHIP = Path(__file__).resolve().parent.parent / 'bin' / 'ship'


class MergeError(Exception):
    pass


def command(repo: str, number, head: str, docs_only: bool) -> list:
    if docs_only or repo in GH_REPOS:
        return ['gh', 'pr', 'merge', str(number), '-R', repo, '--merge']    # never pinned to a head (owner, 7 Dec 2026)
    return [os.environ.get('DISPATCH_SHIP') or str(SHIP), 'merge', str(number), '--commit', head, '--repo', repo]


def run(repo: str, number, head: str, docs_only: bool):
    cmd = command(repo, number, head, docs_only)
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode:
        raise MergeError(f'{" ".join(cmd)}: {(done.stderr or done.stdout).strip()[:600]}')


CONFLICT_WORDS = ('conflicts with', 'CONFLICT', 'cannot be cleanly created', 'merge conflict')   # gh's 'not mergeable: the base branch policy' is no conflict


def conflict(err: Exception) -> bool:
    """A real conflict with main: the PR's implementor resolves it (AGENTS.md: fixing conflicts never needs the owner), never a factory fix."""
    return any(w in str(err) for w in CONFLICT_WORDS)


HEAD_MOVED_WORDS = ('Head branch was modified', 'head branch was modified', 'does not match the expected head', 'expected head sha')
FAILS_BEFORE_OWNER = 3      # any other merge failure retries on the next tick; the third in a row asks the owner (owner, 6 Dec 2026)


BEHIND_WORDS = ('not up to date with the base', 'out-of-date with the base', 'out of date with the base')


def behind(err: Exception) -> bool:
    """GitHub refused the merge because the branch lacks main's newest commits (a branch rule): its branch update brings them in."""
    return any(w in str(err).lower() for w in BEHIND_WORDS)


def head_moved(err: Exception) -> bool:
    """Kept for old ledger notes only: no merge is pinned to a head any more (owner, 7 Dec 2026), so this never happens."""
    return any(w in str(err) for w in HEAD_MOVED_WORDS)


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
