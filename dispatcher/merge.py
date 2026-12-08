"""The merge seam: runs the merge, only after ledger.require_merge_allowed. Every repo merges with `gh pr merge <n> -R <repo> --merge`,
never pinned to a head (owner, 7 Dec 2026; sf#782 retired `bin/ship merge`). A PR with screen pairs gets its UI baseline promoted on the
owner's Merge, a step of its own before the merge (libexec/ui_baseline.py, called by bin/dispatch): the reviewed after images become the
baseline in one commit pushed to the PR branch, and the merge carries it. For a repo that names a required check (dispatcher.yaml
required_checks), the merge waits until that check is green on the head that merges, the baseline commit included (sf#878, ADR 0044).
A promotion that cannot run is a note and the merge goes on without it."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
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


def run(repo: str, number) -> None:
    """The merge (the baseline promotion is bin/dispatch's step before it, sf#878)."""
    cmd = command(repo, number)
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    said = (done.stderr or done.stdout).strip()
    if done.returncode and 'draft' in said.lower():      # no PR is ever a draft (owner, 2026-11-15): mark a leftover one ready, merge again
        subprocess.run(['gh', 'pr', 'ready', str(number), '-R', repo], capture_output=True, text=True, check=False)
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
        said = (done.stderr or done.stdout).strip()
    if done.returncode and 'already merged' not in said.lower():     # a tick that merged and stopped before it closed the task
        raise MergeError(f'{" ".join(cmd)}: {said[:600]}')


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


CHECKS_WAIT = 'waits for its required check'    # never a quiet wait: the change gate ticks it again until the check settles (bin/dispatch)
STEP_READ = ('CANCELLED', 'TIMED_OUT', 'STALE')  # a job that ended so: GitHub's jobs API says whether a step of it started
QUEUE_DOWN_SECONDS = 30 * 60                     # sf#878: queued this long with no runner is CI down (sf#787's fallback takes it)
NEVER_RAN = ('CANCELLED', 'STALE')               # with no step count from the jobs API, a job that ended so is taken as never started
_EPOCH_2000 = 946684800


def _time(text) -> Optional[float]:
    """An ISO time from GitHub; None for its 0001-01-01 placeholder (a run that has not started) or anything unreadable."""
    try:
        when = datetime.fromisoformat(str(text or '').replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None
    return when if when > _EPOCH_2000 else None


def _name(check: dict) -> str:
    return check.get('name') or check.get('context') or ''


def _is_status(check: dict) -> bool:
    return check.get('__typename') == 'StatusContext' or ('context' in check and 'status' not in check)


def _state(check: dict) -> tuple:
    """(state, words) of one rollup entry: state is 'green', 'failed', 'running' or 'queued'."""
    if _is_status(check):
        state = str(check.get('state') or '').upper()
        if state == 'SUCCESS':
            return 'green', 'success'
        if state in ('FAILURE', 'ERROR'):
            return 'failed', state.lower()
        return 'queued', (state or 'pending').lower()
    status = str(check.get('status') or '').upper()
    if status == 'COMPLETED':
        conclusion = str(check.get('conclusion') or '').upper()
        # a skipped or neutral required check checked nothing: only success is green
        return ('green', 'success') if conclusion == 'SUCCESS' else ('failed', (conclusion or 'no conclusion').lower())
    if status == 'IN_PROGRESS':
        return 'running', 'running'
    return 'queued', (status or 'queued').lower()


def ran(check: dict) -> bool:
    """A completed job ran when a step of it started: `steps` is the step count GitHub's jobs API gave (bin/dispatch adds it for a job
    that ended cancelled, timed out or stale). Without it, cancelled and stale count as never started, anything else as run."""
    if _is_status(check):
        return True
    if 'steps' in check:
        return int(check.get('steps') or 0) > 0
    return str(check.get('conclusion') or '').upper() not in NEVER_RAN


def _run_id(check: dict) -> str:
    """The workflow run a check run belongs to (from its job link), else its workflow's name."""
    url = str(check.get('detailsUrl') or '')
    at = url.find('/actions/runs/')
    return url[at:].split('/')[3] if at >= 0 else f'workflow:{check.get("workflowName") or ""}'


def _job(check: dict) -> str:
    url = str(check.get('detailsUrl') or '')
    return url.rsplit('/job/', 1)[1].split('/')[0].split('?')[0] if '/job/' in url else ''


def checks_of(repo: str, number, cache: Optional[Path] = None) -> tuple:
    """(head, rollup): the PR's head as GitHub has it and its status rollup, each job that ended cancelled, timed out or stale given
    `steps`, how many of its steps started (GitHub's jobs API; a finished job never changes, so the count is kept in `cache`).
    ('', []) when GitHub does not answer."""
    from .ledger import GhError, gh
    try:
        got = json.loads(gh('pr', 'view', str(number), '-R', repo, '--json', 'headRefOid,statusCheckRollup') or '{}')
    except (GhError, ValueError):
        return '', []
    if not isinstance(got, dict):
        return '', []
    rollup = [c for c in got.get('statusCheckRollup') or [] if isinstance(c, dict)]
    try:
        known = json.loads(cache.read_text()) if cache and cache.exists() else {}
    except (OSError, ValueError):
        known = {}
    fresh = False
    for check in rollup:
        job = _job(check)
        if not job or str(check.get('status') or '').upper() != 'COMPLETED' or str(check.get('conclusion') or '').upper() not in STEP_READ:
            continue
        if job not in known:
            try:
                known[job] = len(json.loads(gh('api', f'repos/{repo}/actions/jobs/{job}') or '{}').get('steps') or [])
            except (GhError, ValueError, AttributeError):
                continue
            fresh = True
        check['steps'] = known[job]
    if fresh and cache:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(dict(list(known.items())[-2000:])))
        except OSError:
            pass
    return got.get('headRefOid') or '', rollup


def _said(check: dict) -> str:
    """One check as the build worker reads it: its name, its result and its log."""
    link = check.get('detailsUrl') or check.get('targetUrl')
    return f'{_name(check)}: {_state(check)[1]}' + (f' ({link})' if link else '')


def _newest(checks: list) -> dict:
    return max(enumerate(checks), key=lambda ic: (_time(ic[1].get('startedAt')) or 0, ic[0]))[1]


def _read(rollup, name: str, seen: Optional[float]) -> tuple:
    """(verdict, why, since): verdict 'green', 'failed', 'running', 'queued' or 'outage'; `since` is when the queue (or the outage)
    began, for 'queued' and 'outage'."""
    checks = [c for c in rollup or [] if isinstance(c, dict)]
    mine = [c for c in checks if _name(c) == name]
    if mine:
        newest = _newest(mine)
        state, words = _state(newest)
        if state == 'green':
            return 'green', f'{name}: success', None
        if state == 'running':
            return 'running', f'{name} is running', None
        if state == 'failed':
            if _is_status(newest):          # the CI fallback's result (sf#787): it ran the checks itself
                return 'failed', _said(newest), None
            # owner, 8 Dec 2026 (sf#878 Q1 A): read the jobs it sums up; only a job that ran and failed is a failed check
            sums = [c for c in checks if c is not newest and not _is_status(c) and _run_id(c) == _run_id(newest)
                    and _state(c)[0] == 'failed' and str(c.get('conclusion') or '').upper() not in ('SKIPPED', 'NEUTRAL')]
            broke = [c for c in sums if ran(c)]
            if broke:
                return 'failed', f'{name}: {words}; ' + ', '.join(_said(c) for c in broke), None
            if sums or not ran(newest):
                never = sums or [newest]
                since = min([t for t in (_time(c.get('startedAt')) for c in never) if t] or [seen or 0]) or None
                return 'outage', (f'{name}: {words}, but ' + ', '.join(_name(c) for c in never)
                                  + ' never ran (cancelled or timed out with no step started)'), since
            return 'failed', _said(newest), None
        queued = [newest]
    else:
        if any(_state(c)[0] == 'running' for c in checks):
            return 'running', f'{name} has not started; the checks it sums up are running', None
        queued = [c for c in checks if _state(c)[0] == 'queued']
    times = [t for t in [_time(c.get('startedAt')) for c in queued] + [seen] if t]
    what = f'{name} is queued' if mine else (f'{name} has not started; {len(queued)} checks are queued' if queued
                                             else f'{name} has not started; the head has no checks yet')
    return 'queued', what, (min(times) if times else None)


def required_check(rollup, name: str, now: float, seen: Optional[float] = None) -> tuple:
    """(verdict, why) of the repo's required check `name` in the PR head's status rollup (sf#878; owner, 7 Dec 2026: "the merge waits
    until CareHub required checks are green on that head, and a queue that does not start is reported"). The newest run or commit
    status of that name counts (the CI fallback, sf#787, posts a commit status of the name). 'green' merges. 'failed': it, or a job it
    sums up, ran and failed: back to build. 'wait': it runs, or it (or, while it is not created yet, the head's other checks) is queued
    under 30 minutes. 'down' (CI down): queued 30 minutes or more, counted from GitHub's queue time or from `seen` (when the dispatcher
    first read this head unsettled), whichever is earlier; or the jobs it sums up were cancelled or timed out without a step run
    (owner, 8 Dec 2026, Q1 A: carehub #1241 and #1192)."""
    verdict, why, since = _read(rollup, name, seen)
    if verdict in ('green', 'failed', 'outage'):
        return ('down' if verdict == 'outage' else verdict), why
    if verdict == 'running':
        return 'wait', why
    if since is not None and now - since >= QUEUE_DOWN_SECONDS:
        return 'down', f'{why} for {int((now - since) // 60)} minutes with no runner (30 minutes is CI down)'
    return 'wait', why


def down_since(rollup, name: str, seen: Optional[float] = None) -> Optional[float]:
    """When CI went down for this head: 30 minutes after its checks were queued (or first seen), whether they still sit in the queue or
    GitHub cancelled them since; None when the check runs, passed or failed. The owner's 4-hour ask counts from here (Q5 B)."""
    verdict, _, since = _read(rollup, name, seen)
    return since + QUEUE_DOWN_SECONDS if verdict in ('queued', 'outage') and since is not None else None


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
