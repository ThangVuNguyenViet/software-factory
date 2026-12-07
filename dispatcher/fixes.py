"""The fix task (#560, owner 4 Dec): a failed run becomes one issue in software-factory, label `fix`, with the log tail and the task it
hit. Plain code, no model call. The same failure files once (its signature is in the issue body); a transient failure (network,
provider 5xx) first gets one automatic resume of the same thread, and only a repeat files. A failure inside a fix run files nothing
and starts nothing, so fixes never chain. A failure whose cause is in the factory also gets step:grill, so the normal flow (design,
build, review page, owner merge) runs on it and the change to the factory always gets human review."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import ledger

FIX = 'fix'
MARK = '<!-- dispatch:fix-signature '
TAIL_LINES = 40

NETWORK = re.compile(r'\b(?:ENOTFOUND|ECONNRESET|ECONNREFUSED|ETIMEDOUT|EAI_AGAIN)\b(?:[^\n]*?\b((?:[a-z0-9-]+\.)+[a-z]{2,}))?', re.I)
PROVIDER = re.compile(r'\b(?:HTTP |status |error )?(5\d\d)\b[^\n]*(?:overloaded|unavailable|bad gateway|internal server|gateway)|'
                      r'(?:overloaded|service unavailable|bad gateway)[^\n]*', re.I)
NO_DONE = re.compile(r'(?:ended|stopped|exited|finished)\b[^\n]{0,40}without\b[^\n]{0,30}(?:worker_done|report)|without (?:sending |reporting )?worker_done', re.I)
NOT_READY = re.compile(r'never[ -]ready|not ready|trust (?:prompt|this)|awaiting[ _]agent', re.I)
START_REFUSED = re.compile(r'worker-start[^\n]*(?:refus|denied|rejected|failed)|(?:refus|denied)[^\n]*worker-start', re.I)
SETUP = re.compile(r'setup (?:failed|script failed)|failed to (?:create|set up) (?:the )?workspace', re.I)
TICK = re.compile(r'tick (?:raised|crashed|failed)|Traceback \(most recent call last\)', re.I)


@dataclass(frozen=True)
class Failure:
    kind: str           # network | provider | no-worker-done | not-ready | start-refused | setup | tick-error
    key: str            # what tells two failures of the same kind apart (a host, a role, a message)
    transient: bool     # one automatic resume before it files
    factory: bool       # the cause is in the factory, so a fix worker may attempt it
    summary: str

    @property
    def signature(self) -> str:
        return f'{self.kind}:{self.key}' if self.key else self.kind

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.signature.encode()).hexdigest()[:12]


def _plain(text: str) -> str:
    """A message with the parts that change from run to run (ids, hashes, numbers, paths) taken out."""
    text = re.sub(r'\b(?:ctx|run|term|task)_[0-9a-f]+\b|\b[0-9a-f]{7,}\b|\d+|~?/[^\s]+', '#', text)
    return re.sub(r'\s+', ' ', text).strip().lower()[:80]


def classify(text: str, role: str = '') -> Optional[Failure]:
    """The failure a piece of mail or an error message reports, else None (GOD's judgement decides what it is)."""
    net = NETWORK.search(text)
    if net:
        host = (net.group(1) or '').lower()
        return Failure('network', host, True, False, f'network failure reaching {host}' if host else 'network failure')
    if PROVIDER.search(text):
        return Failure('provider', '5xx', True, False, 'provider error (5xx)')
    if NO_DONE.search(text):
        return Failure('no-worker-done', role, False, True, f'{role + " worker" if role else "worker"} ended without worker_done')
    if START_REFUSED.search(text):
        return Failure('start-refused', _plain(text), False, True, 'worker-start refused')
    if SETUP.search(text):
        return Failure('setup', role, False, True, 'workspace setup failed')
    if NOT_READY.search(text):
        return Failure('not-ready', role, False, True, f'{role + " worker" if role else "worker"} never became ready')
    if TICK.search(text):
        return Failure('tick-error', _plain(text), False, True, 'a dispatcher tick raised')
    return None


def tick_error(message: str) -> Failure:
    return Failure('tick-error', _plain(message), True, True, 'a dispatcher tick raised')   # transient: one more tick before it files


def stuck(role: str, machine: str) -> Failure:
    return Failure('not-ready', f'{role}@{machine}', False, True, f'{role} worker on {machine} never became ready (prompt on screen)')


def tail(text: str) -> str:
    return '\n'.join(l.rstrip() for l in text.strip().splitlines()[-TAIL_LINES:])


def existing(repo: str, failure: Failure) -> Optional[int]:
    out = ledger.gh('issue', 'list', '-R', repo, '--state', 'open', '--label', FIX, '--limit', '200', '--json', 'number,body,labels')
    mark = f'{MARK}{failure.signature} -->'
    for i in json.loads(out or '[]'):
        if FIX in [l['name'] for l in i.get('labels', [])] and mark in (i.get('body') or ''):
            return i['number']
    return None


def closed_unloaded(repo: str, failure: Failure, running: str, code_root: Path) -> Optional[int]:
    """The closed fix issue for this signature whose closing merge is not in `running`, else None (#654). A fix issue closes the moment
    its fix merges, while the dispatcher runs the code it loaded until it restarts; a repeat in that gap is the fixed failure. Only the
    most recent closed issue of the signature counts. Closed by hand (no PR), every closing merge already in `running` (the fix ran and
    failed), or a gh error: None, so the failure files as before. A merge commit unknown to the local clone is not loaded."""
    try:
        out = ledger.gh('issue', 'list', '-R', repo, '--state', 'closed', '--label', FIX, '--limit', '200', '--json', 'number,body,labels')
        mark = f'{MARK}{failure.signature} -->'
        found = [i['number'] for i in json.loads(out or '[]')
                 if FIX in [l['name'] for l in i.get('labels', [])] and mark in (i.get('body') or '')]
        if not found:
            return None
        number = max(found)
        refs = json.loads(ledger.gh('issue', 'view', str(number), '-R', repo, '--json', 'closedByPullRequestsReferences') or '{}')
        merges = []
        for pr in refs.get('closedByPullRequestsReferences') or []:
            where = pr.get('repository') or {}
            pr_repo = f'{where["owner"]["login"]}/{where["name"]}' if where.get('name') and (where.get('owner') or {}).get('login') else repo
            view = json.loads(ledger.gh('pr', 'view', str(pr['number']), '-R', pr_repo, '--json', 'mergeCommit') or '{}')
            merges += [(view.get('mergeCommit') or {}).get('oid')]
    except (ledger.GhError, ValueError, KeyError, TypeError):
        return None
    merges = [m for m in merges if m]
    if any(not _contains(code_root, running, m) for m in merges):
        return number
    return None


def _contains(code_root: Path, running: str, commit: str) -> bool:
    """`commit` is in the code at `running` (an ancestor of it). A commit the clone does not have is not."""
    done = subprocess.run(['git', '-C', str(code_root), 'merge-base', '--is-ancestor', commit, running], capture_output=True, check=False)
    return done.returncode == 0


def file(repo: str, failure: Failure, log: str, task_id: Optional[str], running: Optional[str] = None,
         code_root: Optional[Path] = None, state: Optional[Path] = None) -> tuple[Optional[int], str]:
    """(issue number, 'filed' | 'known' | 'not-loaded'): the open fix issue for this signature, or a new one. A failure of the same
    signature files once. With `state`, the dispatcher's own record (<state>/filed.json) answers first: a signature filed in the last
    24 hours is known, whatever GitHub's search shows (it lags a new issue by seconds) or whether that issue was folded and closed
    (sf#731)."""
    record = _filed(state)
    found = existing(repo, failure)
    if found:
        return found, 'known'
    if running and code_root:
        fixed = closed_unloaded(repo, failure, running, code_root)
        if fixed:
            return fixed, 'not-loaded'
    was = record.get(failure.signature) or {}
    if was.get('issue') and time.time() - float(was.get('at') or 0) < FILE_EVERY and not _fixed_by_pr(repo, int(was['issue'])):
        return int(was['issue']), 'known'       # filed today: still open (the search lags) or folded; a merged fix that failed files again
    ledger.ensure_label(repo, FIX)
    labels = [FIX]
    if failure.factory:
        ledger.ensure_label(repo, 'step:grill')
        labels.append('step:grill')     # the normal flow: design session, build, review page, the owner's merge
    body = (f'{MARK}{failure.signature} -->\n'
            f'A run failed: {failure.summary}.\n\n'
            f'Task it hit: {task_id or "none known"}\n'
            f'Cause: {"in the factory; the normal flow runs on this issue" if failure.factory else "outside the factory (network or provider); a log ticket only"}.\n\n'
            f'Log tail:\n\n```\n{tail(log) or "(no log)"}\n```\n')
    args = ['issue', 'create', '-R', repo, '--title', f'Fix: {failure.summary}', '--body', body]
    for l in labels:
        args += ['--label', l]
    out = ledger.gh(*args)
    m = re.search(r'/issues/(\d+)', out or '')
    number = int(m.group(1)) if m else None
    if state is not None and number:
        record[failure.signature] = {'issue': number, 'at': time.time()}
        try:
            Path(state).mkdir(parents=True, exist_ok=True)
            (Path(state) / 'filed.json').write_text(json.dumps(record, indent=1, sort_keys=True) + '\n')
        except OSError:
            pass
    return number, 'filed'


FILE_EVERY = 24 * 3600      # one fix issue per failure signature a day at most (sf#731)


def _fixed_by_pr(repo: str, number: int) -> bool:
    """The issue was closed by a merged PR (its fix ran, since closed_unloaded let it through, and the failure came back). Open, folded
    (closed by hand) or a gh error: False."""
    try:
        got = json.loads(ledger.gh('issue', 'view', str(number), '-R', repo, '--json', 'state,closedByPullRequestsReferences') or '{}')
    except (ledger.GhError, ValueError):
        return False
    return str(got.get('state', '')).upper() == 'CLOSED' and bool(got.get('closedByPullRequestsReferences'))


# --- Held fixes (sf#837, ADR 0041; model: models/tickfix/TickFix.tla) -------------------------------------------------------------

HOLD_MAX = 2 * 24 * 3600     # Q2: a fix held 2 days files anyway
QUIET = 24 * 3600            # a day without the error once the change runs drops the hold
HELD = 'held.json'           # <state>/held.json, beside filed.json


@dataclass(frozen=True)
class Hold:
    signature: str
    pr: int                         # the software-factory PR that changes a named file (the task's own PR for a no-file hold)
    merge: Optional[str] = None     # its merge commit once merged
    since: float = 0.0              # first held
    loaded_at: Optional[float] = None   # first seen with the merge in the running code


FRAME = re.compile(r'File "([^"]+)", line \d+')


def files_named(log: str, code_root: Optional[Path] = None) -> set:
    """Repo-relative paths in a traceback (File "/.../dispatcher/x.py" lines) under the code root; none for an Orca message."""
    root = str(code_root).rstrip('/') + '/' if code_root else None
    return {path[len(root):] for path in FRAME.findall(log or '') if root and path.startswith(root)}


def _pr_number(value) -> int:
    found = re.findall(r'\d+', str(value or ''))
    return int(found[-1]) if found else 0


def hold_for(repo: str, failure: Failure, log: str, task, running: str, code_root: Path, open_prs: Callable[[], list],
             now: Optional[float] = None) -> Optional[Hold]:
    """The hold this error gets now, else None (it files as before). Q1 (owner, 7 Dec 2026): an open software-factory PR, or one merged
    but not in the running code, that changes a file in the error's traceback; with no file in it (an Orca message), the task it names
    when that is a factory task in build with a PR. `open_prs()` gives the repo's open and recently merged PRs with their files."""
    now = time.time() if now is None else now
    named = files_named(log, code_root)
    if named:
        for pr in open_prs() or []:
            if not named & {f.get('path') for f in pr.get('files') or []}:
                continue
            state = str(pr.get('state') or '').upper()
            merge = (pr.get('mergeCommit') or {}).get('oid')
            if state == 'OPEN':
                return Hold(failure.signature, int(pr['number']), None, since=now)
            if state == 'MERGED' and merge and not _contains(code_root, running, merge):
                return Hold(failure.signature, int(pr['number']), merge, since=now)
        return None
    if task is not None and task.repo == repo and task.step == 'build' and _pr_number(task.artifacts.get('pr')):
        return Hold(failure.signature, _pr_number(task.artifacts.get('pr')), None, since=now)
    return None


def decide(hold: Hold, now: float, pr_state: str, loaded: bool, seen_again: bool) -> str:
    """'hold' | 'file' | 'drop', pure (Q2, built as recommended): the PR closed unmerged files; once its merge runs,
    the error coming back files and a quiet day drops it; until then the hold lasts at most HOLD_MAX. `pr_state` is open, merged or
    closed; `loaded` says the merge is in the running code. The model's ErrorRaised, CapReached, RepeatAfter and QuietAfter."""
    if pr_state == 'closed':
        return 'file'
    if loaded:
        if seen_again:
            return 'file'
        if hold.loaded_at is not None and now - hold.loaded_at >= QUIET:
            return 'drop'
        return 'hold'
    if now - hold.since >= HOLD_MAX:
        return 'file'
    return 'hold'


def open_prs(repo: str) -> list:
    """The repo's open PRs and those merged in the last HOLD_MAX, with their files (one gh call)."""
    out = ledger.gh('pr', 'list', '-R', repo, '--state', 'all', '--limit', '50', '--json', 'number,state,files,mergeCommit,mergedAt')
    since = time.time() - HOLD_MAX
    keep = []
    for pr in json.loads(out or '[]'):
        state = str(pr.get('state') or '').upper()
        if state == 'OPEN' or (state == 'MERGED' and _when(pr.get('mergedAt')) >= since):
            keep.append(pr)
    return keep


def _when(stamp) -> float:
    try:
        return datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return time.time()      # a merge with no time is taken as recent; the loaded check decides


def pr_now(repo: str, pr: int) -> tuple:
    """(open | merged | closed, merge commit) of a held fix's PR. A no-file hold without a PR, or a gh error, reads open."""
    if not pr:
        return 'open', None
    try:
        got = json.loads(ledger.gh('pr', 'view', str(pr), '-R', repo, '--json', 'state,mergeCommit') or '{}')
    except (ledger.GhError, ValueError):
        return 'open', None
    return str(got.get('state') or 'OPEN').lower(), (got.get('mergeCommit') or {}).get('oid')


def _held(state: Path) -> dict:
    try:
        return json.loads((Path(state) / HELD).read_text())
    except (OSError, ValueError):
        return {}


def _save_held(state: Path, held: dict) -> None:
    try:       # a temp file and a rename: a reader never sees half a file (which would read as no holds)
        Path(state).mkdir(parents=True, exist_ok=True)
        tmp = Path(state) / f'.{HELD}.{os.getpid()}'
        tmp.write_text(json.dumps(held, indent=1, sort_keys=True) + '\n')
        os.replace(tmp, Path(state) / HELD)
    except OSError:
        pass


def _hold_of(row: dict) -> Hold:
    return Hold(row['signature'], int(row.get('pr') or 0), row.get('merge'), float(row.get('since') or 0),
                row.get('loaded_at'))


def _verdict(repo: str, hold: Hold, running: str, code_root: Path, now: float, seen_again: bool) -> tuple:
    """(verdict, the hold as it stands now): reads the PR, notes its merge and when the running code first had it."""
    state, merge = pr_now(repo, hold.pr)
    merge = merge or hold.merge
    loaded = bool(merge) and state == 'merged' and _contains(code_root, running, merge)
    hold = replace(hold, merge=merge, loaded_at=hold.loaded_at if hold.loaded_at is not None or not loaded else now)
    return decide(hold, now, state, loaded, seen_again), hold


def check(repo: str, failure: Failure, log: str, task, state: Path, running: str, code_root: Path,
          prs: Optional[Callable[[], list]] = None, now: Optional[float] = None) -> tuple:
    """('hold' | 'file', the hold) for a tick error about to file. A held signature is decided again (the error came back); a new one
    gets hold_for. A held error is recorded in <state>/held.json with what filing it later needs."""
    if failure.kind != 'tick-error':
        return 'file', None
    now = time.time() if now is None else now
    held = _held(state)
    row = held.get(failure.signature)
    was = row is not None
    if row:
        verdict, hold = _verdict(repo, _hold_of(row), running, code_root, now, seen_again=True)
    else:
        hold = hold_for(repo, failure, log, task, running, code_root, prs or (lambda: open_prs(repo)), now)
        verdict = 'hold' if hold else 'file'
        row = {'summary': failure.summary, 'key': failure.key, 'task': getattr(task, 'id', None)}
    if verdict == 'hold':
        held[failure.signature] = {**row, **asdict(hold), 'log': tail(log)}
        _save_held(state, held)
    elif was:
        held.pop(failure.signature, None)
        _save_held(state, held)
    return verdict, hold


def sweep(repo: str, state: Path, running: str, code_root: Path, now: Optional[float] = None) -> list:
    """Each tick: every held fix decided again without the error. [(verdict, failure, log, task id)] for those that end: 'file'
    (the cap, or the PR closed unmerged) and 'drop' (a quiet day after the change runs). The rest stay held."""
    held = _held(state)
    if not held:
        return []
    now = time.time() if now is None else now
    ended, kept = [], {}
    for signature, row in held.items():
        verdict, hold = _verdict(repo, _hold_of(row), running, code_root, now, seen_again=False)
        if verdict == 'hold':
            kept[signature] = {**row, **asdict(hold)}
            continue
        failure = Failure('tick-error', row.get('key') or '', False, True, row.get('summary') or 'a dispatcher tick raised')
        ended.append((verdict, failure, row.get('log') or '', row.get('task')))
    if kept != held:
        _save_held(state, kept)
    return ended


def _filed(state: Optional[Path]) -> dict:
    try:
        return json.loads((Path(state) / 'filed.json').read_text()) if state is not None else {}
    except (OSError, ValueError):
        return {}
