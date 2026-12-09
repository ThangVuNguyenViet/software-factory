"""Where the tick runs (acceptance test, 4 Dec 2026). Orca names the caller of worker-start, send and run-use from the live Orca
terminal or session it runs in; a launchd job has neither, so its ticks could not start or message a worker. The tick therefore runs
in a loop inside an Orca terminal (`dispatch loop`), which binds the dispatcher Run each round, and launchd only keeps that terminal
alive (`dispatch ensure-loop`): when the loop's heartbeat is stale it opens a new terminal running the loop. No model call."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import proc

EVERY = 60                   # seconds between fast ticks: read the open task issues and act (owner, 4 Dec 2026: tick every minute)
HOUSEKEEPING_EVERY = 600     # seconds between housekeeping rounds: wt-cap on both machines, the rules sync, wiki lint, doctor
STALE = 30 * 60              # a heartbeat older than this means the loop is gone or stuck
RAISES = 3                   # ticks that raise in a row before the owner gets a page
RESTARTS = 3                 # ensure-loop restarts within RESTART_WINDOW before the owner gets a page
RESTART_WINDOW = 3600
WORKSPACE = 'folder:015bac1d-df1b-44e9-9c82-979fdabe88fc'   # GOD's home folder workspace in Orca (DISPATCH_LOOP_WORKSPACE)
TITLE = 'GOD dispatcher'
WAKE = 'loop.wake'           # sf#807: written by a process outside Orca; the sleeping loop ticks at once


def wake(state: Path) -> None:
    """sf#807: the loop ticks at once (see nap). Written by a process outside Orca that recorded something the tick carries out."""
    Path(state).mkdir(parents=True, exist_ok=True)
    (Path(state) / WAKE).write_text(f'{time.time()} {os.getpid()}\n')


# The variables by which Orca names the calling session. A server the dispatcher leaves running (the ask page server, the grill and
# review page servers) must not carry them: it would speak as whichever session happened to start it, often a worker, and Orca refuses a
# worker's run-use on its own Run (worker_cannot_coordinate_own_run). That is how the owner's answers on ask pages never reached their
# workers from 7 to 9 Dec 2026 (carehub#1158, #1212, #1301, paino#174: the answer comment posted, the send refused, the ask then closed
# as "Answered elsewhere"). Without them the server speaks as GOD's bot (workers._caller), which Orca accepts.
SESSION_IDENTITY = ('ORCA_TERMINAL_HANDLE', 'ORCA_AGENT_SESSION_ID', 'ORCA_AGENT_SESSION_SPAWN_TOKEN', 'ORCA_STRUCTURED_SESSION',
                    'ORCA_PI_STATUS_OWNED', 'ORCA_ENVIRONMENT')


def server_env(base=None) -> dict:
    """This process's environment without the calling Orca session's identity: for every long-lived server it starts."""
    return {k: v for k, v in (os.environ if base is None else base).items() if k not in SESSION_IDENTITY}


def in_orca() -> bool:
    """Inside an Orca terminal or agent session: Orca lets this process coordinate a Run. Outside (the page server's hook, a shell,
    launchd) Orca refuses run-use (stable_pane_required), so only the loop ticks (sf#807)."""
    return bool(os.environ.get('ORCA_TERMINAL_HANDLE') or os.environ.get('ORCA_AGENT_SESSION_ID'))


def nap(state: Path, every: int, sleep=time.sleep, clock=time.time, since: float = None) -> None:
    """Sleep up to `every` seconds in 1-second steps; return early when loop.wake was written after `since` (the round's start, so a
    click handled while the round's tick ran counts; default: the nap's start) (sf#807)."""
    start = clock()
    since = start if since is None else since
    path = Path(state) / WAKE
    while clock() - start < every:
        try:
            if path.stat().st_mtime >= since:
                return
        except OSError:
            pass
        sleep(min(1, every - (clock() - start)))


def beat_file(state: Path) -> Path:
    Path(state).mkdir(parents=True, exist_ok=True)
    return Path(state) / 'loop.beat'


def fresh(state: Path, now: float = None) -> bool:
    try:
        return (now or time.time()) - float(beat_file(state).read_text().split()[0]) < STALE
    except (OSError, ValueError, IndexError):
        return False


def bind_runs(config) -> list:
    """run-use for every Run the dispatcher coordinates from the Mac. Returns the errors (said, never fatal)."""
    errors = []
    for run in sorted({m.run for m in config.machines.values() if m.run}):
        done = subprocess.run(['orca', 'orchestration', 'run-use', '--id', run, '--json'], capture_output=True, text=True, check=False)
        if done.returncode and 'worker_cannot_coordinate_own_run' not in (done.stderr or done.stdout):    # #623
            errors.append(f'run-use {run}: {(done.stderr or done.stdout).strip()[:200]}')
    return errors


ROOT = Path(__file__).resolve().parent.parent


def _head(root: Path) -> str:
    done = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=False)
    return done.stdout.strip()


LOADED = {}     # checkout -> the HEAD whose code this process runs (set at the first update_code)


def code_root() -> Path:
    return Path(os.environ.get('DISPATCH_CODE_ROOT') or ROOT)


def running_code(root: Path = None) -> str:
    """The commit whose code this process runs: what it loaded (LOADED), else HEAD of the checkout."""
    root = root or code_root()
    return LOADED.get(str(root)) or _head(root)


def update_code(root: Path = None) -> bool:
    """Pull main into the checkout the loop runs from (only on main, only fast-forward, only when clean). True when the code moved.
    The loop is one long-lived process: without this, merged dispatcher changes and dispatcher.yaml edits never took effect
    (4 Dec 2026). A pull that fails is said and the loop goes on with the code it has."""
    root = root or Path(os.environ.get('DISPATCH_CODE_ROOT') or ROOT)
    before = LOADED.setdefault(str(root), _head(root))     # what this process loaded, not the head before this pull: someone else's
    # pull in the same checkout (the coordinator works there) left the loop on old code for an hour (5 Dec 2026)
    error = pull_main(root)
    if error:
        print(f'dispatch loop: git pull failed: {error}', file=sys.stderr, flush=True)
    return bool(before) and _head(root) != before


def pull_main(root: Path) -> str:
    """Fast-forward the checkout to origin's main, one pull at a time (#766): two `git pull` in the shared checkout at once failed with
    'Cannot fast-forward to multiple branches'. Holds an flock on <git-dir>/dispatch-pull.lock, then fetch origin <branch> and
    merge --ff-only origin/<branch>. Only on main (or master) and only when clean; anything else is left alone. Returns the error, '' when fine."""
    import fcntl
    git = lambda *a: subprocess.run(['git', '-C', str(root), *a], capture_output=True, text=True, check=False)
    branch = git('branch', '--show-current').stdout.strip()
    if branch not in ('main', 'master') or git('status', '--porcelain', '--untracked-files=no').stdout.strip():
        return ''
    gitdir = Path(git('rev-parse', '--absolute-git-dir').stdout.strip() or Path(root) / '.git')
    with open(gitdir / 'dispatch-pull.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)          # released when the file closes, also when this process dies
        for step in (('fetch', '-q', 'origin', branch), ('merge', '-q', '--ff-only', f'origin/{branch}')):
            done = git(*step)
            if done.returncode:
                return (done.stderr or done.stdout).strip()[:200]
    return ''


def loop(config, state: Path, tick, every: int = EVERY, rounds: int = 0, mail=None, housekeeping=None, housekeeping_every: int = HOUSEKEEPING_EVERY,
         failing=None, clock=time.time, restart=None) -> int:
    """Fast tick every `every` seconds for ever (rounds=0) or `rounds` times; housekeeping (wt-cap, sync, wiki lint, doctor: minutes, over ssh)
    every `housekeeping_every` seconds, never inside the fast tick. Each round binds the Runs first, then ticks, then reads the loop's
    own mail (`mail`: a worker's question becomes a page in Chrome, #597), then beats. `failing(text)` is called once when the tick raised
    RAISES times in a row (the loop itself failing is a page, #605)."""

    if not in_orca():
        print('dispatch loop: not inside an Orca terminal; worker-start would be refused. Use `dispatch ensure-loop`.', file=sys.stderr)
        return 2
    code_root = Path(os.environ.get('DISPATCH_CODE_ROOT') or ROOT)
    LOADED.setdefault(str(code_root), _head(code_root))
    n = 0
    raised = 0
    last_housekeeping = None
    while True:
        round_start = time.time()
        for err in bind_runs(config):
            print(f'dispatch loop: {err}', file=sys.stderr, flush=True)
        try:
            tick(config, state)
            raised = 0
        except Exception as err:      # a round that raises is said; the loop goes on
            raised += 1
            print(f'dispatch loop: tick raised {type(err).__name__}: {err}', file=sys.stderr, flush=True)
            if raised == RAISES and failing:
                _guarded('failing', lambda: failing(f'The dispatcher tick raised {RAISES} times in a row. Last error: {type(err).__name__}: {str(err)[:300]}'))
        if mail:
            _guarded('mail', lambda: mail(config, state))
        now = clock()
        if housekeeping and (last_housekeeping is None or now - last_housekeeping >= housekeeping_every):
            last_housekeeping = now
            _guarded('housekeeping', lambda: housekeeping(config, state))
        beat_file(state).write_text(f'{time.time()} {os.getpid()}\n')
        n += 1
        if rounds and n >= rounds:
            return 0
        nap(state, every, since=round_start)
        if update_code():         # new code or config on main: start again with it (same process id, same Orca terminal)
            print('dispatch loop: main moved; restarting with the new code', file=sys.stderr, flush=True)
            (restart or _reexec)()


def _reexec():
    os.execv(sys.executable, [sys.executable, *sys.argv])


def _guarded(name: str, call) -> None:
    try:
        call()
    except Exception as err:
        print(f'dispatch loop: {name} raised {type(err).__name__}: {err}', file=sys.stderr, flush=True)


def restarts(state: Path, now: float = None, record: bool = False) -> int:
    """ensure-loop restarts in the last hour (a log of epoch seconds); record=True adds this one."""
    now = now or time.time()
    log = Path(state) / 'loop-restarts.log'
    kept = []
    try:
        kept = [float(x) for x in log.read_text().split() if now - float(x) < RESTART_WINDOW]
    except (OSError, ValueError):
        pass
    if record:
        kept.append(now)
    Path(state).mkdir(parents=True, exist_ok=True)
    log.write_text(''.join(f'{x}\n' for x in kept))
    return len(kept)


def ensure(state: Path, argv_prefix: list, workspace: str = None) -> dict:
    """Open an Orca terminal running the loop unless the loop's heartbeat is fresh, or the loop that wrote it is still alive (a round
    slower than STALE is a slow loop, not a gone one: on 8 Dec 2026 a loaded Mac made rounds take over 30 minutes and every ensure-loop
    opened one more loop, three at once, each adding load and fighting for the tick lock)."""
    if fresh(state):
        return {'action': 'ensure-loop', 'running': True}
    pid = beat_pid(state)
    if pid and proc.alive(pid):
        return {'action': 'ensure-loop', 'running': True, 'slow': True, 'pid': pid}
    cmd = ' '.join(_quote(a) for a in [*argv_prefix, 'loop'])
    log = Path(state) / 'loop.log'
    full = ['orca', 'terminal', 'create', '--worktree', workspace or os.environ.get('DISPATCH_LOOP_WORKSPACE', WORKSPACE),
            '--title', TITLE, '--command', f'{cmd} 2>&1 | tee -a {_quote(str(log))}', '--json']
    done = subprocess.run(full, capture_output=True, text=True, check=False)
    if done.returncode:
        return {'action': 'ensure-loop', 'started': False, 'why': (done.stderr or done.stdout).strip()[:300]}
    beat_file(state).write_text(f'{time.time()} starting\n')     # give the new loop one STALE window before another is opened
    try:
        handle = json.loads(done.stdout.split('\n{')[0])['result']['terminal']['handle']
    except (ValueError, KeyError, TypeError):
        handle = None
    return {'action': 'ensure-loop', 'started': True, 'terminal': handle, 'restarts': restarts(state, record=True)}


def beat_pid(state: Path):
    """The pid of the loop that wrote the heartbeat, or None (a 'starting' beat, no beat)."""
    try:
        got = beat_file(state).read_text().split()[1]
        return int(got)
    except (OSError, ValueError, IndexError):
        return None


def _quote(a: str) -> str:
    import shlex
    return shlex.quote(str(a))
