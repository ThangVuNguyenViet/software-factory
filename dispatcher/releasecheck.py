"""A CareHub merge that does not reach staging is one line on the owner's waiting list (sf#948; carehub#1135 design, Q7 B; owner, 7 Dec
2026: "a run still queued, failed, or not past staging becomes one Needs-you line").

Since ADR-0024 (carehub, owner 9 Dec 2026: "NEVER RELY ON THE CI. WE DO EVERYTHING OURSELF ON THE MAC") no GitHub Actions run releases CareHub.
The Mac's release (carehub tenants/carehub/deploy/release/release-from-mac.sh, run by its LaunchAgent every 5 minutes) writes the commit
status "CareHub release" on the main commit it releases: pending when it starts, success when staging passed or there is nothing to release,
failure with the reason. That status is the fact read here, so a release that never started (the Mac asleep, the LaunchAgent not loaded) is
as loud as one that failed: its merge has no status at all.

Each tick reads main's first-parent history (every merge, the dispatcher's, a worker's or the owner's own GitHub button). A merge is past
staging when it, or a later merge on main (which contains it), has the status success. The newest merge older than 30 minutes that is not
past staging is the line: 'CareHub release <sha> stuck: <why>', linking the commit, worded with its age past the 30-minute and the 3-hour
checks. The line goes once a later release passes staging. Plain code in the tick: one history call and a status call per merge newer than
the last one past staging; no loop of its own, nothing written.
"""

from __future__ import annotations

import datetime
import json
from typing import Callable, Optional

RELEASES = {'Braise-Lab/carehub': 'CareHub release'}     # repo -> the commit status its release writes
FIRST, LAST = 30 * 60, 3 * 3600       # the design's two looks after a merge (Q7 B)
HISTORY = 100           # main's newest commits read each tick
LOOK = 20               # at most this many statuses read per tick (from the newest merge down to the first one past staging)


def _when(text: str) -> float:
    return datetime.datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


def _age(seconds: float) -> str:
    if seconds >= 2 * 3600:
        return f'{int(seconds // 3600)} hours'
    return f'{int(seconds // 60)} minutes'


def mainline(repo: str, gh: Callable) -> list:
    """[(sha, merged at)] newest first: main's first-parent chain (the merges themselves, not the commits a merge brought in)."""
    rows = json.loads(gh('api', f'repos/{repo}/commits?sha=main&per_page={HISTORY}') or '[]')
    by_sha = {r['sha']: r for r in rows}
    chain, sha = [], rows[0]['sha'] if rows else None
    while sha in by_sha:
        row = by_sha[sha]
        chain.append((sha, _when(row['commit']['committer']['date'])))
        parents = row.get('parents') or []
        sha = parents[0]['sha'] if parents else None
    return chain


def status(repo: str, sha: str, context: str, gh: Callable) -> Optional[dict]:
    """The commit's newest status of that context ({state, description}), None when the release never wrote one."""
    got = json.loads(gh('api', f'repos/{repo}/commits/{sha}/status') or '{}')
    for s in got.get('statuses') or []:       # GitHub lists the newest status of each context
        if s.get('context') == context:
            return {'state': s.get('state'), 'description': s.get('description') or ''}
    return None


def check_release(repo: str, sha: str, age: float, gh: Callable, context: Optional[str] = None) -> Optional[str]:
    """None when the merge's own release passed staging (or had nothing to release); else why it is stuck. Before its first look
    (30 minutes after the merge) a merge is never stuck."""
    if age < FIRST:
        return None
    got = status(repo, sha, context or RELEASES.get(repo, 'CareHub release'), gh)
    return _why(got, age)


def _why(got: Optional[dict], age: float) -> Optional[str]:
    when = 'after 3 hours' if age >= LAST else 'after 30 minutes'
    if got is None:
        return f'no release started {when} ({_age(age)}): is the Mac awake and its LaunchAgent asia.ecomeasy.carehub.release loaded?'
    if got['state'] == 'success':
        return None
    if got['state'] == 'pending':
        return f'not past staging {when}: {got["description"]}'.rstrip(': ')
    return f'{got["state"]}: {got["description"]}'.rstrip(': ')


def lines(repos, now: float, gh: Callable) -> list:
    """The waiting-list lines (askpage.write_waiting's items) for the release repos the dispatcher watches: at most one per repo."""
    out = []
    for repo in repos:
        context = RELEASES.get(repo)
        if not context:
            continue
        line = _stuck(repo, context, now, gh)
        if line:
            out.append(line)
    return out


def _stuck(repo: str, context: str, now: float, gh: Callable) -> Optional[dict]:
    chain = mainline(repo, gh)
    waiting = []        # merges newer than the newest one past staging, newest first
    for sha, at in chain[:LOOK]:
        got = status(repo, sha, context, gh)
        if got and got['state'] == 'success':
            break
        waiting.append((sha, at, got))
    due = [(sha, at, got) for sha, at, got in waiting if now - at >= FIRST]
    if not due:
        return None
    sha, at, got = due[0]
    why = _why(got, now - at)
    if why is None:
        return None
    more = len(due) - 1
    what = f'{context} {sha[:12]} stuck: {why}' + (f' ({more} earlier merge{"s" if more > 1 else ""} not on staging either)' if more else '')
    # keyed by the merge: when a newer merge becomes the stuck one, its line replaces this one (an open item's line is never rewritten)
    return {'key': f'release-stuck:{repo}@{sha[:12]}', 'task': None, 'title': context, 'kind': 'stuck', 'what': what,
            'url': f'https://github.com/{repo}/commit/{sha}'}
