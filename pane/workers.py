"""Every worker software-factory starts joins a Pane Session (retro 3): one place that launches a profile run and makes sure its Pane
is associated with a Session.

    caller_session(run=None, env=None) -> id or None   the Session of the caller: its run's, else the orchestrator's, else the
                                                       Session folder this tab works in ($PANE_SESSION_DIR)
    launch(binary, profile, prompt, ...) -> (result, completed)
                                                       `runpane profiles launch`, its prompt ending with one pointer to the worker
                                                       contract (worker_contract.with_pointer), with --session when the caller has one; Pane puts a
                                                       launch with none in a new Session. Then the run's Pane is associated with the
                                                       run's Session (`runpane sessions associate`), so a worker never ends up in a
                                                       bare Pane where nobody reads its reports.
    join(binary, session, pane) -> bool                that association on its own, for a tab already running (cards.ask_person)

No worker starts without the person's approval (owner, 2026-11-26): `launch` takes the approval id and the workstream it starts, and
refuses (proposals.NotApproved, before any runpane call) unless pane/proposals.py has that approval recorded with the workstream
marked Start. An idea gets its approval from a proposal page and its card (proposals.ask); a start the person already chose on a card
records it with proposals.from_answer.

Every worker is Pi (person, 2026-11-26, sf#415): `launch` refuses (pi_only.NotPi, before any runpane call) a launch whose extra
arguments name another CLI (--harness, --agent-harness, --command); the profiles run every agent on pi.

Nothing here calls `panes create` or `panels create`: software-factory starts workers only as profile runs. Parses on Python 3.9.
"""

import json
import os
import subprocess
from pathlib import Path

import pi_only
import proposals
import worker_cap
import worker_contract

SESSION_DIR_PREFIX = '__orchestration_session_'


def caller_session(run=None, env=None):
    env = os.environ if env is None else env
    found = (run or {}).get('sessionId') or env.get('PANE_ORCHESTRATION_SESSION_ID') or ''
    if not found and env.get('PANE_SESSION_DIR'):
        name = Path(env['PANE_SESSION_DIR']).name
        found = name if name.startswith(SESSION_DIR_PREFIX) else ''
    return found.strip() or None


def call(binary, *args, timeout=120):
    """One runpane call with --json: (its JSON object or {}, the completed process). A missing binary is exit 127, never a crash."""
    command = [binary, *args, '--json']
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=timeout)
    except FileNotFoundError as missing:
        done = subprocess.CompletedProcess(command, 127, '', str(missing))
    except (OSError, subprocess.TimeoutExpired) as failed:
        done = subprocess.CompletedProcess(command, 1, '', str(failed))
    try:
        result = json.JSONDecoder().raw_decode((done.stdout or '').lstrip())[0]
    except ValueError:
        result = {}
    return (result if isinstance(result, dict) else {}), done


def join(binary, session, pane):
    """Associates `pane` with `session`; True when Pane took it. No Session or no Pane: nothing to join, False."""
    if not session or not pane:
        return False
    result, done = call(binary, 'sessions', 'associate', '--session', session, '--pane', pane)
    return done.returncode == 0 and result.get('ok') is not False


def running_panes(binary):
    """`runpane panes list`'s Panes, or None when Pane cannot be read (then no cap applies: the guard never stops a start it cannot judge)."""
    result, done = call(binary, 'panes', 'list')
    panes = result.get('panes')
    return panes if done.returncode == 0 and isinstance(panes, list) else None


def launch(binary, profile, prompt, *, approval, workstream, session=None, repo=None, extra=(), timeout=300, cap=True):
    """Under the worker cap (pane/worker_cap.py, caps in pane/limits.json): a start with no room is queued, not refused; it returns
    ({'queued': True, 'position': n, 'queue_id': id}, a completed process with exit 0) and `drain_queue` starts it when a slot frees.
    `cap=False` is the drain's own start. Otherwise a profile run in the caller's Session (or the new one Pane makes), its Pane associated with that Session. Returns the launch's
    JSON and the completed process; result['joined'] says whether the association went through. Raises proposals.NotApproved, with
    nothing launched, unless `approval` is a recorded approval that marks `workstream` Start, and pi_only.NotPi when `extra` would
    start an agent on a CLI other than pi."""
    proposals.require(approval, workstream)
    if cap and repo is not None:
        panes = running_panes(binary)
        if panes is not None:
            entry = {'repo': str(repo), 'binary': binary, 'profile': profile, 'prompt': prompt, 'approval': approval,
                     'workstream': workstream, 'session': session, 'extra': list(extra)}  # fmt: skip
            verdict, position, ident = worker_cap.admit(
                worker_cap.Queue(worker_cap.state_path()), entry, panes, worker_cap.free_memory_gb()
            )
            if verdict == 'queued':
                done = subprocess.CompletedProcess([binary], 0, '', '')
                return {'queued': True, 'position': position, 'queue_id': ident}, done
    args = ['profiles', 'launch', profile, '--prompt', worker_contract.with_pointer(prompt)]
    if repo is not None:
        args += ['--repo', str(repo)]
    if session:
        args += ['--session', session]
    args += [*extra, '--yes']
    pi_only.require(args)
    result, done = call(binary, *args, timeout=timeout)
    run = result.get('run') or {}
    if done.returncode == 0 and run:
        result['joined'] = join(binary, run.get('sessionId') or session, run.get('paneId'))
        proposals.mark_started(approval, workstream, run.get('id') or '')
    return result, done


def drain_queue(binary=None, queue=None, panes=None, free_gb=None):
    """Starts the queued starts that now have room, oldest first (a worker ended, or memory came back); returns the ids started.
    Called wherever Pane reports a worker's end (the queue keeper's pass, loop/scripts/keeper.py)."""
    queue = queue or worker_cap.Queue(worker_cap.state_path())
    if not queue.entries():
        return []
    entries = queue.entries()
    binary = binary or entries[0]['binary']
    panes = running_panes(binary) if panes is None else panes
    if panes is None:
        return []
    free = worker_cap.free_memory_gb() if free_gb is None else free_gb

    def start(entry):
        launch(entry['binary'], entry['profile'], entry['prompt'], approval=entry['approval'], workstream=entry['workstream'],
               session=entry['session'], repo=entry['repo'], extra=entry['extra'], cap=False)  # fmt: skip

    return worker_cap.drain(queue, panes, free, start)
