"""What the dispatcher reads about a PR: head, files, patch-id (ADR 0005) and its review verdicts. Reads only."""
from __future__ import annotations

import functools
import json
import re
import subprocess
from typing import Optional

from .ledger import gh

DOC_PREFIXES = ('docs/', 'plans/')


def facts(repo: str, number) -> dict:
    return json.loads(gh('pr', 'view', str(number), '-R', repo, '--json', 'headRefOid,files') or '{}')


def merged(repo: str, number) -> Optional[dict]:
    """{'at', 'by', 'base', 'head'} when the PR is merged (by anyone: the dispatcher, a worker, the owner), else None (owner, 7 Dec 2026).
    'base' is the branch it merged into: callers treat one other than the default branch as merged elsewhere, not done (sf#873)."""
    try:
        got = json.loads(gh('pr', 'view', str(number), '-R', repo, '--json', 'state,mergedAt,mergedBy,baseRefName,headRefOid') or '{}')
    except Exception:       # noqa: BLE001 - unreadable now: the next tick looks again
        return None
    if got.get('state') != 'MERGED':
        return None
    return {'at': got.get('mergedAt'), 'by': (got.get('mergedBy') or {}).get('login'), 'base': got.get('baseRefName'),
            'head': got.get('headRefOid')}


def landed(repo: str, number, default_branch: str = 'main') -> Optional[dict]:
    """merged() plus 'on_main': the change is on the default branch (merged into it, or merged into another branch whose head then
    reached it). A merged PR that is not on main is not its task's merge (sf#873, ADR 0044); None when the PR is not merged."""
    done = merged(repo, number)
    if done is None:
        return None
    default_branch = default_of(repo) or default_branch       # nestle-vn's is master: a merge into it is not merged elsewhere
    into = done.get('base') or default_branch
    return {**done, 'on_main': into == default_branch or on_branch(repo, done.get('head'), default_branch)}


@functools.lru_cache(maxsize=None)
def default_of(repo: str) -> Optional[str]:
    try:
        return gh('api', f'repos/{repo}', '-q', '.default_branch').strip() or None
    except Exception:       # noqa: BLE001 - unreadable: the caller's default stands
        return None


def on_branch(repo: str, sha: Optional[str], branch: str = 'main') -> bool:
    """`sha` is in `branch` (GitHub's compare: the branch is level with it or ahead). False when unreadable: the next tick looks again."""
    if not sha:
        return False
    try:
        got = json.loads(gh('api', f'repos/{repo}/compare/{branch}...{sha}') or '{}')
    except Exception:       # noqa: BLE001
        return False
    return got.get('status') in ('behind', 'identical')


def pr_of_branch(repo: str, branch: str) -> Optional[int]:
    """The PR whose head is `branch` (open first), for the line that says where a change merged."""
    try:
        got = json.loads(gh('pr', 'list', '-R', repo, '--state', 'all', '--limit', '200', '--json', 'number,headRefName,state') or '[]')
    except Exception:       # noqa: BLE001
        return None
    got = sorted((p for p in got if p.get('headRefName') == branch), key=lambda p: p.get('state') != 'OPEN')
    return got[0].get('number') if got else None


def info(repo: str, number) -> dict:
    """The PR's body, head and base branch, for the test-evidence check."""
    return json.loads(gh('pr', 'view', str(number), '-R', repo, '--json', 'headRefOid,baseRefName,body') or '{}')


def docs_only(files) -> bool:
    """ADR 0018: only Markdown files and files under docs/ or plans/; an empty list is not docs-only."""
    paths = [f['path'] if isinstance(f, dict) else f for f in files]
    return bool(paths) and all(p.endswith('.md') or p.startswith(DOC_PREFIXES) for p in paths)


def patch_id(repo: str, number) -> Optional[str]:
    """`git patch-id --stable` of the PR diff: the same after a rebase that leaves the patch alone."""
    diff = gh('pr', 'diff', str(number), '-R', repo)
    done = subprocess.run(['git', 'patch-id', '--stable'], input=diff, capture_output=True, text=True, check=False)
    return done.stdout.split()[0] if done.stdout.split() else None


VERDICT_LINE = re.compile(r'^\W*verdict:\s*(approve|request changes)\b', re.I)


def verdicts(repo: str, number) -> tuple:
    """The PR's review verdicts, oldest first: (commit it was made at, 'approve' | 'changes') (ADR 0046, owner 9 Dec 2026: Opus reviews
    every PR in GitHub's own reviews). GitHub refuses approve and request changes on a PR by the same account, so a COMMENTED review whose
    first line is "Verdict: approve" or "Verdict: request changes" counts the same. () when GitHub cannot say: the next tick reads again."""
    try:
        got = json.loads(gh('api', f'repos/{repo}/pulls/{number}/reviews', '--paginate') or '[]')
    except Exception:       # noqa: BLE001
        return ()
    out = []
    for r in got if isinstance(got, list) else ():
        state, said = r.get('state'), VERDICT_LINE.match((r.get('body') or '').strip())
        verdict = {'APPROVED': 'approve', 'CHANGES_REQUESTED': 'changes'}.get(state) \
            or (('approve' if said.group(1).lower() == 'approve' else 'changes') if said and state == 'COMMENTED' else None)
        if verdict and r.get('commit_id'):
            out.append((r['commit_id'], verdict))
    return tuple(out)
