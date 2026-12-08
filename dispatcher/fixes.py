"""The fix task (#560, owner 4 Dec): a failed run becomes one issue in software-factory, label `fix`, with the log tail and the task it
hit. Plain code, no model call. The same failure files once (its signature is in the issue body): ADR 0041 signs a failure by the
step that raised it and the error's kind (exception class or Orca error code), never its text, and a repeat of an open signature, or
of one closed in the last 24 hours, is a comment with its log tail on that issue (reopened if closed). A machine the dispatcher cannot
reach is an outage, filed once only after 30 minutes (host.outage_due). A transient failure (network, provider 5xx) first gets one
automatic resume of the same thread, and only a repeat files. A failure inside a fix run files nothing
and starts nothing, so fixes never chain. A failure whose cause is in the factory also gets step:grill, so the normal flow (design,
build, review page, owner merge) runs on it and the change to the factory always gets human review."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import ledger

FIX = 'fix'
OUTAGE = 'outage'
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
    kind: str           # network | provider | no-worker-done | not-ready | start-refused | setup | tick-error | outage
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


def _plain(text: str, limit: int = 80) -> str:
    """A message with the parts that change from run to run (ids, hashes, numbers, paths) taken out."""
    text = re.sub(r'\b(?:ctx|run|term|task)_[0-9a-f]+\b|\b[0-9a-f]{7,}\b|\d+|~?/[^\s]+', '#', text)
    return re.sub(r'\s+', ' ', text).strip().lower()[:limit]


HOLD = 24 * 3600     # a closed fix issue keeps its signature this long (ADR 0041, owner 7 Dec 2026)
REPEAT = '<!-- dispatch:fix-repeat '

# An Orca error code ("error: remote_runtime_unavailable: ..." or "consumer_fenced: ..."), and an exception class named in a text
ORCA_CODE = re.compile(r'\berror:\s*([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b|(?:^|:\s)([a-z][a-z0-9]*(?:_[a-z0-9]+)+):\s', re.M)
EXCEPTION = re.compile(r'\b([A-Z][A-Za-z0-9]*(?:Error|Exception|Expired|Refused))\b')
# A machine the dispatcher cannot reach: its Orca does not answer (#727), or ssh is refused or times out (#606)
UNREACHABLE = re.compile(r'remote_runtime_unavailable|Could not connect to the remote Orca runtime|'
                         r'ssh: connect to host [^\n]*(?:Connection refused|timed out)|'
                         r'ssh: [^\n]*(?:Connection timed out|Operation timed out|No route to host)', re.I)
ENVIRONMENT = re.compile(r'--environment[ =](\S+)')


def error_kind(text: str, exc_class: str = '') -> str:
    """What kind of error a failure is (ADR 0041), never its text: the Orca error code when Orca refused (an OrcaError, or a message with
    no exception), else the exception class, else the last exception class the text names, else 'unknown'."""
    if exc_class and exc_class != 'OrcaError':
        return exc_class
    code = ORCA_CODE.search(text or '')
    if code:
        return code.group(1) or code.group(2)
    if exc_class:
        return exc_class
    named = EXCEPTION.findall(text or '')
    return named[-1] if named else 'unknown'


def unreachable(text: str) -> bool:
    """The failure is a machine the dispatcher cannot reach (an outage), not a bug in the factory."""
    return bool(UNREACHABLE.search(text or ''))


def machine_of(text: str, default: str) -> str:
    """The machine an unreachable error names (`--environment <machine>`), else `default`."""
    found = ENVIRONMENT.search(text or '')
    return found.group(1).rstrip(':') if found else default


def outage(machine: str, seconds: float) -> 'Failure':
    """A machine down longer than host.OUTAGE_AFTER: one log ticket, outside the factory, never a design session (ADR 0041)."""
    return Failure('outage', machine, False, False, f'{machine} has not answered for {int(seconds // 60)} minutes')


def classify(text: str, role: str = '', step: str = '') -> Optional[Failure]:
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
        return Failure('start-refused', f'{step or role or "tick"}:{error_kind(text)}', False, True, 'worker-start refused')
    if SETUP.search(text):
        return Failure('setup', role, False, True, 'workspace setup failed')
    if NOT_READY.search(text):
        return Failure('not-ready', role, False, True, f'{role + " worker" if role else "worker"} never became ready')
    if TICK.search(text):
        return Failure('tick-error', f'{step or "tick"}:{error_kind(text)}', False, True, 'a dispatcher tick raised')
    return None


def tick_error(message: str, step: str = 'tick', exc_class: str = '') -> Failure:
    """A tick that raised, signed by the step it raised in and the error's kind (ADR 0041). Transient: one more tick before it files."""
    return Failure('tick-error', f'{step or "tick"}:{error_kind(message, exc_class)}', True, True, 'a dispatcher tick raised')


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


def held(repo: str, failure: Failure, now: Optional[float] = None) -> Optional[int]:
    """The most recent fix issue of this signature closed in the last HOLD seconds, else None (ADR 0041: on 6 Dec 2026 each of #720 to
    #731 was closed within two minutes, so the next repeat filed again). An issue with no close time, or a gh error: None."""
    now = time.time() if now is None else now
    try:
        out = ledger.gh('issue', 'list', '-R', repo, '--state', 'closed', '--label', FIX, '--limit', '200', '--json', 'number,body,labels,closedAt')
        mark = f'{MARK}{failure.signature} -->'
        found = []
        for i in json.loads(out or '[]'):
            if FIX in [l['name'] for l in i.get('labels', [])] and mark in (i.get('body') or '') and i.get('closedAt'):
                closed = datetime.fromisoformat(i['closedAt'].replace('Z', '+00:00')).timestamp()
                if now - closed < HOLD:
                    found.append((closed, i['number']))
    except (ledger.GhError, ValueError, KeyError, TypeError):
        return None
    return max(found)[1] if found else None


def _repeat_mark(log: str) -> str:
    """One mark per log tail, with ids, numbers and paths taken out, so the same failure ticking again adds no second comment."""
    return f'{REPEAT}{hashlib.sha256(_plain(tail(log), 10 ** 6).encode()).hexdigest()[:12]} -->'


def _log_block(log: str) -> str:
    return f'Log tail:\n\n```\n{tail(log) or "(no log)"}\n```\n'


def repeat(repo: str, number: int, failure: Failure, log: str, task_id: Optional[str], reopen: bool = False) -> bool:
    """A repeat of a filed failure is a comment with its log tail on that issue (ADR 0041), reopened when `reopen`. A tail the issue
    already carries is not commented again unless the issue reopens. True when it commented."""
    mark = _repeat_mark(log)
    if not reopen:
        seen = json.loads(ledger.gh('issue', 'view', str(number), '-R', repo, '--json', 'body,comments') or '{}')
        if mark in (seen.get('body') or '') or any(mark in (c.get('body') or '') for c in seen.get('comments') or []):
            return False
    if reopen:
        ledger.gh('issue', 'reopen', str(number), '-R', repo)
    ledger.gh('issue', 'comment', str(number), '-R', repo, '--body',
              f'{mark}\n{"It happened again after the close" if reopen else "Again"}: {failure.summary}.\n\n'
              f'Task it hit: {task_id or "none known"}\n\n{_log_block(log)}')
    return True


def file(repo: str, failure: Failure, log: str, task_id: Optional[str], running: Optional[str] = None,
         code_root: Optional[Path] = None, state: Optional[Path] = None) -> tuple[Optional[int], str]:
    """(issue number, 'known' | 'not-loaded' | 'reopened' | 'filed'). A failure of the same signature files once (ADR 0041): a repeat
    of an open issue is a comment with its log tail; of one whose fix merged but is not loaded yet, nothing (#654); of one closed in the
    last 24 hours, a comment on it, reopened; else a new issue. With `state`, the dispatcher's own record (<state>/filed.json, sf#731)
    names the signature's last issue, so the 24-hour hold reads that one issue: open (GitHub's search lags a new issue by seconds) is
    known, closed in the last 24 hours reopens. A signature the record does not know falls back to the closed-issue search (held)."""
    record = _filed(state)
    found = existing(repo, failure)
    if found:
        repeat(repo, found, failure, log, task_id)
        return found, 'known'
    if running and code_root:
        fixed = closed_unloaded(repo, failure, running, code_root)
        if fixed:
            return fixed, 'not-loaded'
    recent = _held_by_record(repo, record.get(failure.signature) or {})
    if recent and recent[1]:
        return recent[0], 'known'           # filed moments ago, still open: GitHub's search has not caught up
    recent = recent[0] if recent else held(repo, failure)
    if recent:
        repeat(repo, recent, failure, log, task_id, reopen=True)
        return recent, 'reopened'
    ledger.ensure_label(repo, FIX)
    labels = [FIX]
    if failure.kind == 'outage':
        ledger.ensure_label(repo, OUTAGE)
        labels.append(OUTAGE)
    elif failure.factory:
        ledger.ensure_label(repo, 'step:grill')
        labels.append('step:grill')     # the normal flow: design session, build, review page, the owner's merge
    cause = ('a machine the dispatcher cannot reach; nothing in the factory to fix, a log ticket only' if failure.kind == 'outage' else
             'in the factory; the normal flow runs on this issue' if failure.factory else
             'outside the factory (network or provider); a log ticket only')
    body = (f'{MARK}{failure.signature} -->\n{_repeat_mark(log)}\n'
            f'A run failed: {failure.summary}.\n\n'
            f'Task it hit: {task_id or "none known"}\n'
            f'Cause: {cause}.\n\n'
            f'{_log_block(log)}')
    title = f'Outage: {failure.summary}' if failure.kind == 'outage' else f'Fix: {failure.summary}'
    args = ['issue', 'create', '-R', repo, '--title', title, '--body', body]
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


def _held_by_record(repo: str, was: dict, now: Optional[float] = None) -> Optional[tuple]:
    """(issue, open) for the issue the record names when it is open, or closed in the last HOLD seconds (ADR 0041 on sf#731's record);
    else None. A gh error: None, so the closed-issue search decides."""
    if not was.get('issue'):
        return None
    now = time.time() if now is None else now
    try:
        got = json.loads(ledger.gh('issue', 'view', str(int(was['issue'])), '-R', repo, '--json', 'state,closedAt') or '{}')
        if str(got.get('state', '')).upper() != 'CLOSED':      # open, but missing from the search: it lags only seconds after a filing
            return (int(was['issue']), True) if now - float(was.get('at') or 0) < HOLD else None
        closed = got.get('closedAt')
        if closed and now - datetime.fromisoformat(closed.replace('Z', '+00:00')).timestamp() < HOLD:
            return int(was['issue']), False
    except (ledger.GhError, ValueError, KeyError, TypeError):
        return None
    return None


def _filed(state: Optional[Path]) -> dict:
    try:
        return json.loads((Path(state) / 'filed.json').read_text()) if state is not None else {}
    except (OSError, ValueError):
        return {}
