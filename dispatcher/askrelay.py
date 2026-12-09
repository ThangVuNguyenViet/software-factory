"""A worker's question that lands in the loop terminal's Orca mail is never read by a person. Each round the loop reads that mail
(`orca orchestration check`) and opens a one-question page in Chrome for each (#597, #605). Plain code, no model call."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Optional

from . import askpage, fixes, frontdesk, ledger, workers

TYPES = 'ask,escalation,decision_gate,status'     # mail that needs a person, and a worker's "Waiting:" status; worker_done is the router's
WAITING = re.compile(r'^\s*waiting\b', re.I)
WAIT_HOURS = 6
STOPPED = re.compile(r'stopped without reporting|exited without reporting', re.I)
CHAT = re.compile(r'\bstructworker_[0-9a-f-]{36}\b')    # "asked once" per chat too: each ask opens a new dispatch on it (9 Dec 2026)


def _wait_file(state: Path, dispatch: str) -> Path:
    return Path(state) / 'waiting-workers' / f'{dispatch}.json'


def note_status(state: Path, dispatch: Optional[str], subject: str) -> bool:
    """A worker said it waits on a long run ("Waiting: <what>"): kept, so its turn ending is not reported as a stop."""
    if not dispatch or not WAITING.match(subject or ''):
        return False
    path = _wait_file(state, dispatch)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'at': time.time(), 'what': subject[:200]}))
    return True


def waiting(state: Path, dispatch: Optional[str], now: Optional[float] = None) -> bool:
    """The worker sent a Waiting status in the last WAIT_HOURS: a stop of its turn is the wait, not a failure."""
    try:
        at = json.loads(_wait_file(state, dispatch or '').read_text())['at']
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return (now or time.time()) - at < WAIT_HOURS * 3600


def _asked_file(state: Path, dispatch: str) -> Path:
    return Path(state) / 'asked-stopped' / f'{dispatch}.json'


def note_asked(state: Path, dispatch: str) -> None:
    path = _asked_file(state, dispatch)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'at': time.time()}))


def _asked(state: Path, dispatch: Optional[str], now: Optional[float] = None) -> bool:
    try:
        at = json.loads(_asked_file(state, dispatch or '').read_text())['at']
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return (now or time.time()) - at < WAIT_HOURS * 3600


def stop_verdict(state: Path, dispatch: Optional[str], text: str, now: Optional[float] = None) -> str:
    """What a stop report means (sf#656, owner 6 Dec 2026): 'quiet' (the worker sent a Waiting note in the last WAIT_HOURS: no news),
    'ask' (no note and the worker not asked in the last WAIT_HOURS: ask it once), 'file' (asked already and silent again: the fix
    path), or 'other' (not a stop report, or a stop with another failure in it: today's path)."""
    if not (STOPPED.search(text or '') or fixes.NO_DONE.search(text or '')):
        return 'other'
    if waiting(state, dispatch, now):
        return 'quiet'
    failure = fixes.classify(text or '')
    if failure is None or failure.kind != 'no-worker-done':
        return 'other'
    if progress_waiting(dispatch, now):
        return 'quiet'
    return 'file' if any(_asked(state, d, now) for d in [dispatch, *CHAT.findall(text or '')[:1]]) else 'ask'


def finished(ref, dispatch: Optional[str] = None) -> bool:
    """The worker's worker_done went out: Orca shows its newest dispatch succeeded. Orca's "ended without worker_done" notice alone is not
    a failure (sf#918, the cause of #655): its real state decides before a worker is asked or a fix is filed. An Orca that cannot say
    leaves today's path. A worker no task owns (GOD's own, sf#877) is read by its dispatch id."""
    if ref is None:
        return bool(dispatch) and worker_show(dispatch).get('state') == 'succeeded'
    try:
        return workers.status(ref).state == 'succeeded'
    except workers.OrcaError:
        return False


ASK_STOPPED = ('Orca reports that your turn ended without worker_done. If you are waiting on a long run, send your Waiting note '
               '(`orca orchestration send --type status --subject "Waiting: <what runs>" --body "<what you do when it ends>"`) and end '
               'your turn. If you are done, send worker_done. If you are stuck, say why with `bin/dispatch ask` or an escalation.\n')


SHOW_TIMEOUT = 20


_SHOWN: dict = {}      # dispatch -> (read at, record): one stop report reads Orca once (critic on #914)
SHOWN_FOR = 60


def worker_show(dispatch: Optional[str]) -> dict:
    """Orca's record of one worker (`orca orchestration worker-show --dispatch <ctx> --json`, concise: no handedOnTo chain, no machine;
    workers.status raises on a failed read, where a stop report must go on); {} when it cannot be read. Read once a minute at most."""
    if not dispatch:
        return {}
    kept = _SHOWN.get(dispatch)
    if kept and time.time() - kept[0] < SHOWN_FOR:
        return kept[1]
    _SHOWN[dispatch] = (time.time(), _read_show(dispatch))
    return _SHOWN[dispatch][1]


def _read_show(dispatch: str) -> dict:
    try:
        done = subprocess.run(['orca', 'orchestration', 'worker-show', '--dispatch', dispatch, '--json'], capture_output=True, text=True,
                              check=False, timeout=SHOW_TIMEOUT)
        data = json.loads(done.stdout) if done.returncode == 0 else {}
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {}
    found = data.get('result', data) if isinstance(data, dict) else {}
    return found if isinstance(found, dict) else {}


def progress_waiting(dispatch: Optional[str], now: Optional[float] = None) -> bool:
    """The worker's progress note in Orca (worker-show: progress, progressUpdatedAt) starts with "Waiting" and was written in the last
    WAIT_HOURS. On this Mac a worker's status send is kept there, never mailed (sf#877, owner Q4); a failed read counts as no note."""
    found = worker_show(dispatch)
    at = workers._epoch(found.get('progressUpdatedAt'))
    return at is not None and bool(WAITING.match(str(found.get('progress') or ''))) and (now or time.time()) - at < WAIT_HOURS * 3600


def unowned_ref(dispatch: str) -> 'ledger.WorkerRef':
    """A worker no task owns (GOD's own worker, sf#877): its Run from Orca, so workers.send binds the Run first (ADR 0004). GOD starts its
    workers on this Mac; worker-show names no machine, so a GOD worker elsewhere is not reached and its stop goes to GOD's chat."""
    return ledger.WorkerRef(dispatch=dispatch, run=worker_show(dispatch).get('runId'), machine='local', role='', step='')


def ask_stopped(state: Path, task, ref=None, dispatch: Optional[str] = None, text: str = '') -> bool:
    """Ask a worker whose turn ended with no Waiting note whether it waits, is done or is stuck; its answer is a fact, a guess is not.
    A worker no task owns is named by its dispatch id (sf#877). False when the message could not be sent (its machine unreachable) or
    there is no worker to ask: the caller files the stop as before, so it is never lost."""
    if ref is None:
        if not dispatch:
            return False
        ref = unowned_ref(dispatch)
    body = Path(state) / 'bounced' / f'{ref.dispatch}-stopped.md'
    body.parent.mkdir(parents=True, exist_ok=True)
    body.write_text(ASK_STOPPED)
    try:
        healed = workers.send(ref, 'Your turn ended without worker_done', body, task_id=task.id if task else None)
        if healed and task is not None:
            ledger.heal_worker(task, healed)        # ADR 0045: the next message binds the right Run at once
    except (workers.OrcaError, OSError):
        return False
    for asked in [ref.dispatch, *CHAT.findall(text)[:1]]:
        note_asked(state, asked)
    return True


def read_mail() -> list:
    done = subprocess.run(['orca', 'orchestration', 'check', '--types', TYPES, '--json'], capture_output=True, text=True, check=False)
    if done.returncode:
        return []
    try:
        data = json.loads(done.stdout)
    except ValueError:
        return []
    found = (data.get('result') or data) if isinstance(data, dict) else data
    return found.get('messages', []) if isinstance(found, dict) else found if isinstance(found, list) else []


def _text(msg: dict) -> str:
    parts = [msg.get('subject'), msg.get('body'), msg.get('question'), (msg.get('payload') or {}).get('question') if isinstance(msg.get('payload'), dict) else None]
    return ' '.join(str(p) for p in parts if p).strip()


def _options(msg: dict) -> list:
    payload = msg.get('payload') if isinstance(msg.get('payload'), dict) else {}
    raw = msg.get('options') or payload.get('options') or []
    return [o if isinstance(o, str) else str(o.get('label') or o.get('text') or o) for o in raw if o]


def waits_for_owner(task, config) -> bool:
    """A task that already waits on an owner page (stopped, or at an owner gate whose page is up): a stop of its worker is no news."""
    if task is None:
        return False
    step = config.step(task.step)
    page = {'grill': 'grill-page', 'merge': 'review-page', 'prototype': 'preview-link'}.get(step.gate) if step and step.kind == 'owner-gate' else None
    return task.stopped or bool(page and step.gate not in task.approvals and task.artifacts.get(page))


def relay(config, state: Path, mail: Optional[list] = None, argv: Optional[list] = None, on_escalation=None) -> list:
    """A question in the loop's mail becomes a one-question page (askpage) with its options, recommended first, and a text box; the owner's
    answer goes back as `orchestration reply`. An escalation is not a question for the owner: `on_escalation(task, ref, text)` files it
    on the fix-task path (dropped when the task waits on a page). Returns [(task id, first line)] for the questions."""
    mail = read_mail() if mail is None else mail
    tasks = ledger.load(config.repos, config) if mail else []
    out = []
    for msg in mail:
        if not isinstance(msg, dict):
            continue
        text = _text(msg)
        ctx = frontdesk.DISPATCH.search(json.dumps(msg))
        task, ref = frontdesk.owning(tasks, ctx.group(0) if ctx else None)
        if str(msg.get('type') or '') == 'status':
            note_status(state, ctx.group(0) if ctx else None, str(msg.get('subject') or ''))
            continue
        if str(msg.get('type') or '') == 'escalation':
            verdict = stop_verdict(state, ctx.group(0) if ctx else None, text)
            if verdict == 'quiet' or (verdict in ('ask', 'file') and finished(ref, ctx.group(0) if ctx else None)):
                continue
            if verdict == 'ask' and not waits_for_owner(task, config) and ask_stopped(state, task, ref, ctx.group(0) if ctx else None, text):
                continue
            if task is None and verdict in ('ask', 'file'):     # sf#877: a worker no task owns is GOD's to judge, never the fix path
                continue
            if on_escalation and not waits_for_owner(task, config):
                on_escalation(task, ref, text)
            continue
        first = re.sub(r'\s+', ' ', text)[:200] or 'A worker asked a question.'
        who = f'{ref.role} worker' if ref else 'a worker'
        msg_id = msg.get('id') or hashlib.sha1(first.encode()).hexdigest()[:10]
        labels = _options(msg)
        links = [{'label': 'The issue', 'url': f'https://github.com/{task.repo}/issues/{task.number}'}] if task else []
        made = askpage.create(state, f'worker:{msg_id}', 'worker', first[:300], askpage.options_of(labels), f'Question from the {who}.',
                              task.id if task else None, task.title if task else 'Worker question', links, 0, True,
                              extra={'reply_to': msg_id})
        if made is not None:
            out.append((task.id if task else config.home_repo, first))
    return out
