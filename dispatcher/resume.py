"""Resume an open task that lost its worker or workspace (sf#702, ADR 0030; model: models/workspace/Workspace.tla, action Resume).

carehub#1135 (5 Dec 2026): an audit closed the issue by mistake and its grill session was stopped; the issue was reopened and the owner
answered round 1 on the page three minutes later, but no session was there to read it and the tick only said "waiting on the owner".
Here the tick finds such a task: the worker the current step waits on was told about the step, has not reported, and Orca says its
session was stopped or is gone, or its workspace folder is no longer on its machine. The tick then starts one fresh worker of the same role
on the same machine, briefed from the issue (ADR 0023) and told to drain the grill page's unread answers before anything else.
Plain code, no model call."""
from __future__ import annotations

import re
import time
import subprocess
from pathlib import Path
from typing import Callable, Optional

from . import reach
from .ledger import DESIGN_ROLES, LOST_MARK, PENDING, Task, WorkerRef
from .workers import OrcaError

IDLE_MINUTES = 45
ENDED = ('stopped',)     # Orca's state for a session someone ended (operator_close, an audit, a hand stop); 'failed' takes the fix path
SESSION = re.compile(r'(/\S*?\.grill-with-ui/sessions/[^\s,;)`]+)')


def active(task: Task, config) -> Optional[WorkerRef]:
    """The worker the task waits on now: the ref the current step was sent to, which has not reported. None when the step waits on
    nobody (the owner's prototype and merge gates are served by the dispatcher's own pages) or its worker was not told yet (the step's
    ResumeWorker reaches it, or starts a fresh one when Orca no longer knows it)."""
    step = config.step(task.step)
    if step is None:
        return None
    if step.kind == 'owner-gate':
        if step.gate != 'grill' or 'grill' in task.approvals:
            return None
        ref = task.design
    else:
        ref = task.design if step.role in DESIGN_ROLES else task.reviewer if step.role == 'review' else task.implementor
    if ref is None:
        return None
    # a resume whose last write failed leaves the lost session first in the block and its replacement (or the pending start) after it:
    # the newest session of that role is the one the task waits on, and a pending start means one is on its way
    same = [w for w in task.workers if (w.role in DESIGN_ROLES if ref.role in DESIGN_ROLES else w.role == ref.role)]
    if any(w.dispatch == PENDING for w in same):
        return None
    ref = same[-1] if same else ref
    if ref.dispatch == PENDING or ref.done or (step.role and step.role in ref.finished):
        return None
    told = step.name in ref.sent or (step.role == 'review' and any(s.startswith('review:') for s in ref.sent))
    return ref if told else None


def workspace_path(workspace) -> Optional[str]:
    """'<repo-id>::<path>' (Orca's workspace field) -> the folder; None for a folder workspace or nothing."""
    text = str(workspace or '')
    path = text.split('::', 1)[1] if '::' in text else ''
    return path if path.startswith('/') else None


def folder_exists(machine: str, path: str) -> Optional[bool]:
    """True / False when the machine answers, None when it cannot be asked (an unreachable machine never makes a task look lost)."""
    if machine == 'local':
        return Path(path).is_dir()
    if not reach.probe(machine)[0]:
        return None
    try:
        done = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', machine, 'test', '-d', path],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return {0: True, 1: False}.get(done.returncode)


def lost(task: Task, config, rows: Optional[list], show: Callable, exists: Callable = folder_exists) -> Optional[str]:
    """'worker' | 'workspace' | None for the worker the task waits on (active). Orca's rows (gate.orca_rows) answer for a live session
    without another call; otherwise `show` (workers.status_or_gone, which follows the handed-on dispatches) says whether the session was
    stopped or is gone, and `exists(machine, path)` whether its workspace folder is still there. No rows (Orca cannot say): None."""
    if rows is None:
        return None
    ref = active(task, config)
    if ref is None:
        return None
    row = next((r for r in rows if r.get('dispatchId') == ref.dispatch), None)
    if row is not None and row.get('liveness') == 'live':
        return None             # a running session has its folder
    try:
        st = show(ref)
    except OrcaError:       # Orca cannot say this tick: never a start, never a failed tick (critic, #719)
        return None
    if st.live:
        return None
    if st.stage == 'gone' or st.state in ENDED:
        return 'worker'
    # owner, 9 Dec 2026 ("these issue are not picked up"): 47 of 54 tasks waited on a session idle for up to 4 days, its process gone
    # after a "Waiting: <tests>" note whose background job died with it (carehub#1158); nothing counted it lost
    if st.liveness == 'exited' and st.state == 'ready' and (st.progress_at is None or time.time() - st.progress_at > IDLE_MINUTES * 60):
        return 'idle'
    path = workspace_path(st.workspace or (row or {}).get('workspace'))
    if path and exists(ref.machine, path) is False:
        return 'workspace'
    return None


def grill_session(task: Task) -> Optional[str]:
    """The grill-with-ui session folder: recorded by `dispatch grill-ready`, else named in a state comment (tasks from before it)."""
    if task.artifacts.get('grill-session'):
        return task.artifacts['grill-session']
    for state in reversed(task.states):
        found = SESSION.search(state.get('text') or '')
        if found:
            return found.group(1).rstrip('.')
    return None


def why(task: Task, old: WorkerRef, kind: str) -> str:
    """The resume part of the fresh worker's brief (after the cold brief of ADR 0023)."""
    gone = {'worker': 'its session was stopped or is gone', 'idle': 'its session sat idle, its process gone'}.get(kind, 'its workspace folder was removed')
    name = f'{task.repo.split("/")[-1]}-{task.number}-{old.role}'
    lines = [f'\nResumed by the dispatcher (sf#702, ADR 0030): the previous {old.role} session {old.dispatch} on {old.machine} is lost '
             f'({gone}) while the task is open. Start from what it pushed: `git fetch origin` and check out '
             + (f'the PR branch (PR #{task.artifacts["pr"]})' if task.artifacts.get('pr') else
                f'its branch if it pushed one (`git ls-remote --heads origin "*{name}"`), else start from main')
             + ('. Its work never leaves with it: you work in its own workspace, or its uncommitted work was committed and pushed first '
                f'(`orca orchestration worker-show --dispatch {old.dispatch} --json` names its workspace; the line below says which).\n'
                if kind != 'workspace' else '. Its workspace folder was removed before it pushed; redo what is missing from the issue.\n')]
    session, page = grill_session(task), task.artifacts.get('grill-page')
    if old.role in DESIGN_ROLES and (session or page):
        lines.append('The owner may have answered on the grill page while no session listened. Before anything else, resume the grill '
                     f'(/grill-with-ui resume) on its session folder {session or "(find it: node $SKILL/server.mjs sessions --all)"}'
                     f'{" on " + old.machine if old.machine != "local" else ""}: run `node $SKILL/server.mjs pending --session '
                     f'{session or "<session>"}` and apply every line it prints, in order, first; then serve the page again on its port '
                     f'({page or "the one it used"}) without --open, and run `bin/dispatch grill-ready {task.id} --url <url> --session '
                     f'{session or "<session>"}` when the url changed.\n')
    return ''.join(lines)


def line(old: WorkerRef, new: WorkerRef, kind: str, done=None) -> str:
    """The one line on the issue. It starts with LOST_MARK, so it counts toward the rework cap (ledger.returns_of)."""
    gone = {'worker': 'its session ended', 'idle': 'its session sat idle, its process gone'}.get(kind, 'its workspace was removed')
    if done is not None and done.how == 'retry':
        how = f'{new.dispatch} retries it in the same workspace on {new.machine} (the same Orca Task).'
    elif done is not None:
        how = (f'its work was saved{" to " + done.wip if done.wip else ""} and its workspace removed; {new.dispatch} continues on '
               f'branch {done.branch or "(new)"} on {new.machine}.')
    else:
        how = f'{new.dispatch} starts from the pushed branch.'
    return f'{LOST_MARK} the {old.role} worker {old.dispatch} on {old.machine} was lost ({gone}); {how}'
