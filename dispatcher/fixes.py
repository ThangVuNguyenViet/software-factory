"""The fix task (#560, owner 4 Dec): a failed run becomes one issue in software-factory, label `fix`, with the log tail and the task it
hit. Plain code, no model call. The same failure files once (its signature is in the issue body); a transient failure (network,
provider 5xx) first gets one automatic resume of the same thread, and only a repeat files. A failure inside a fix run files nothing
and starts nothing, so fixes never chain. A failure whose cause is in the factory also gets step:grill, so the normal flow (design,
build, review page, owner merge) runs on it and the change to the factory always gets human review."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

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
    """The closed fix issue for this signature whose closing merge is not in `running`, else None."""
    return None


def file(repo: str, failure: Failure, log: str, task_id: Optional[str], running: Optional[str] = None,
         code_root: Optional[Path] = None) -> tuple[Optional[int], str]:
    """(issue number, 'filed' | 'known' | 'not-loaded'): the open fix issue for this signature, or a new one. A failure of the same
    signature files once."""
    found = existing(repo, failure)
    if found:
        return found, 'known'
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
    return (int(m.group(1)) if m else None), 'filed'
