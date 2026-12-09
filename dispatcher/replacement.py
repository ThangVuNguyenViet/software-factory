"""A lost worker is replaced in its own workspace, under its own Orca Task (owner, 9 Dec 2026; ADR 0046).

9 Dec 2026, 14:45: resume_lost started ten replacements with a new spec each, each in a new `<name>-2` worktree on a new branch, and
left the old worktrees (123 staged changes in carehub-1146-build) beside them under the same name. Each start was a new Orca Task, so
Orca's lock (a Task with an active Dispatch starts nothing more: task_not_startable) never applied. Now, one worker per task and step:
1. Retry in place: stop the lost Dispatch unless settled, then `worker-start --task <its Task> --retry-of <it>` (same workspace).
2. After RETRIES retries, a refused retry, or a gone folder: stop the Dispatch, commit and push the old work (its branch, else
   wip/<branch>-<date>), remove the workspace, make (or reuse) the one worktree with that name on that branch on `move_to()`, retry the
   Task there.
3. A failed save removes nothing (SaveFailed). The old workspace is gone before the new one is made. Model: Replace.tla (PR #996)."""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, replace as _replace
from typing import Callable, Optional

from . import resume
from .ledger import WorkerRef
from .workers import OrcaError

RETRIES = 2                     # owner, 9 Dec 2026: "if fail continuously, then remove the dead one and spawn new one"
SETTLED = ('failed', 'stopped', 'succeeded', 'blocked', 'cancelled', 'gone')
ACTIVE = re.compile(r'is dispatched|already has an active Dispatch')


class Busy(Exception):
    """Orca refused the retry: a Dispatch of the Task is active. Nobody is lost; nothing moves."""


class NoRoom(Exception):
    """move_to() found no machine: nothing was saved, stopped or removed."""


class SaveFailed(Exception):
    """The old work could not be committed and pushed: nothing is removed; the owner gets the error."""


@dataclass(frozen=True)
class Lost:
    ref: WorkerRef              # the newest Dispatch of the lost worker
    task: Optional[str]         # its Orca Task
    path: Optional[str]         # its workspace folder, when still on its machine
    state: str = ''


@dataclass(frozen=True)
class Done:
    ref: WorkerRef
    how: str                    # 'retry' | 'move'
    branch: Optional[str] = None
    wip: Optional[str] = None   # where the work went when its branch had moved on


# Commit everything with hooks off (a WIP save is never refused by a lint), push to the branch, else to wip/...; then prove it.
SAVE = r'''set -e
cd "$1"; name="$2"; day="$3"
git add -A
git diff --cached --quiet || git -c core.hooksPath=/dev/null commit -q -m "WIP saved by the dispatcher before its worker moved ($name)"
branch=$(git symbolic-ref --short -q HEAD || true)
wip=
if [ -z "$branch" ] || ! git push -q origin "HEAD:refs/heads/$branch" 2>/dev/null; then
  wip="wip/${branch:-$name}-$day"; git push -q origin "HEAD:refs/heads/$wip"
fi
git fetch -q origin
test -z "$(git status --porcelain)"
test -n "$(git branch -r --contains HEAD)"
echo "branch=$branch"; echo "wip=$wip"; echo "saved=1"
'''


class IO:
    """Orca and git on the worker's machine (`local`, or an ssh host and Orca environment of that name)."""

    def read(self, ref: WorkerRef) -> Lost:
        from . import workers
        try:
            d = workers.status(ref, raw=True)
        except workers.MachineDown:
            raise
        except OrcaError as err:
            if workers.GONE.search(str(err)):
                return Lost(ref, ref.task, None, 'gone')
            raise
        path = resume.workspace_path(d.get('workspace'))
        if path and resume.folder_exists(ref.machine, path) is not True:
            path = None
        return Lost(_replace(ref, dispatch=d.get('dispatchId') or ref.dispatch), d.get('taskId') or ref.task, path, d.get('state') or '')

    def stop(self, ref: WorkerRef) -> None:
        from . import workers
        try:
            workers.stop(ref)
        except OrcaError as err:
            if not workers.GONE.search(str(err)):
                raise

    def save(self, machine: str, path: str, name: str) -> dict:
        args = [path, name, time.strftime('%Y%m%d')]
        cmd = ['bash', '-c', SAVE, 'save', *args] if machine == 'local' else \
            ['ssh', '-o', 'BatchMode=yes', machine, 'bash -c ' + shlex.quote(SAVE) + ' save ' + ' '.join(map(shlex.quote, args))]
        try:
            done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=900, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as err:
            raise SaveFailed(f'{machine}:{path}: {err}') from err
        got = dict(line.split('=', 1) for line in done.stdout.splitlines() if '=' in line)
        if done.returncode or got.get('saved') != '1':
            raise SaveFailed(f'{machine}:{path}: {(done.stderr + done.stdout).strip()[-400:] or "exit " + str(done.returncode)}')
        return {'branch': got.get('branch') or None, 'wip': got.get('wip') or None}

    def remove(self, machine: str, path: str) -> None:
        # --force skips only Orca's proof that the stopped session closed (it reads unverifiable); the work was pushed just before
        from . import workers
        workers._orca(['worktree', 'rm', '--worktree', f'path:{path}', '--force', '--json', *workers._env(machine)])

    def create(self, machine: str, repo: str, name: str, branch: Optional[str]) -> str:
        """The one worktree named `name` on `machine`: an existing one is reused (a move whose start failed, or a tick that died after
        the create), a stale entry whose folder is gone is removed first. Orca names a second worktree of a taken name `<name>-2`."""
        from . import workers
        for wt in self._named(machine, repo, name):
            there = resume.folder_exists(machine, wt['path'])
            if there is None:
                raise OrcaError(f'{machine} cannot say whether {wt["path"]} is there; nothing is created')
            if there:
                return wt['path']
            self.remove(machine, wt['path'])
        out = workers._orca(['worktree', 'create', '--name', name, '--repo', f'name:{repo.split("/")[-1]}', '--no-parent', '--json',
                             *workers._env(machine), *(['--branch', branch, '--base-branch', f'origin/{branch}'] if branch else [])])
        try:
            return json.loads(out)['result']['worktree']['path']
        except (ValueError, KeyError, TypeError):
            raise OrcaError(f'worktree create printed no path: {out.strip()[:200]}')

    def _named(self, machine: str, repo: str, name: str) -> list:
        from . import workers
        out = workers._orca(['worktree', 'list', '--repo', f'name:{repo.split("/")[-1]}', '--json', *workers._env(machine)])
        try:
            rows = json.loads(out)['result']['worktrees']
        except (ValueError, KeyError, TypeError):
            raise OrcaError(f'worktree list printed no worktrees: {out.strip()[:200]}')
        return [wt for wt in rows if wt.get('displayName') == name and wt.get('path') and not wt.get('isMainWorktree')]


def replace(old: WorkerRef, repo: str, name: str, retries: int, start: Callable[..., WorkerRef], move_to: Callable[[], Optional[str]],
            branch_hint: Optional[str] = None, io: Optional[IO] = None) -> Done:
    """`retries`: retries in place since the last move; `start(machine, where=, retry_of=, note=)` starts and records the worker;
    `branch_hint`: the task's branch when the old folder is gone (the PR's)."""
    io = io or IO()
    lost = io.read(old)
    stopped = lost.state in SETTLED
    if lost.task and lost.path and retries < RETRIES:
        if not stopped:
            io.stop(lost.ref)               # Orca retries only a settled Dispatch
            stopped = True
        try:
            return Done(start(old.machine, where=None, retry_of=(lost.task, lost.ref.dispatch), note=note('retry')), 'retry')
        except OrcaError as err:
            if ACTIVE.search(str(err)):
                raise Busy(str(err)) from err
    machine = move_to()
    if machine is None:
        raise NoRoom('no machine has room for the replacement')
    if not stopped:                         # stopped before the save: nothing writes between the save and the removal
        io.stop(lost.ref)
    branch, wip = branch_hint, None
    if lost.path:
        saved = io.save(old.machine, lost.path, name)
        branch, wip = (saved['branch'], saved['wip']) if saved['branch'] else (saved['wip'], None)    # detached: its wip branch
    if lost.path:
        io.remove(old.machine, lost.path)
    where = io.create(machine, repo, name, branch)
    line = note('move', branch, wip)
    try:
        ref = start(machine, where=where, retry_of=(lost.task, lost.ref.dispatch) if lost.task else None, note=line)
    except OrcaError:
        if not lost.task:
            raise
        ref = start(machine, where=where, retry_of=None, note=line)    # Orca would not retry the Task: a new Task, same folder
    return Done(ref, 'move', branch, wip)


def note(how: str, branch: Optional[str] = None, wip: Optional[str] = None) -> str:
    """The line for the new worker's brief: where it works and where the old work is."""
    if how == 'retry':
        return 'You work in the same workspace as the lost worker, as an Orca retry of its Task: read git status and git log first.'
    return (f'The lost worker\'s workspace was saved and removed; you work on branch {branch or "(new)"}.'
            + (f' Its work did not fit on {branch} (the branch moved on): it is on {wip}; carry over what is missing.' if wip else ''))
