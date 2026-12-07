"""Where the tick runs (acceptance test, 4 Dec 2026). Orca names the caller of worker-start, send and run-use from the live Orca
terminal or session it runs in; a launchd job has neither, so its ticks could not start or message a worker. The tick therefore runs
in a loop inside an Orca terminal (`dispatch loop`), which binds the dispatcher Run each round, and launchd only keeps that terminal
alive (`dispatch ensure-loop`): when the loop's heartbeat is stale it opens a new terminal running the loop. No model call."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

EVERY = 60                   # seconds between fast tick starts: read the open task issues and act (owner, 4 Dec 2026: tick every minute)
REST = 15                    # seconds of rest after a tick that ran over EVERY (ADR 0037)
KEEP_EVERY = 30              # seconds between page keeper passes (ADR 0036)
HOUSEKEEPING_EVERY = 600     # seconds between housekeeping rounds: wt-cap on both machines, the rules sync, wiki lint, doctor
STALE = 30 * 60              # a heartbeat older than this means the loop is gone or stuck
RAISES = 3                   # ticks that raise in a row before the owner gets a page
RESTARTS = 3                 # ensure-loop restarts within RESTART_WINDOW before the owner gets a page
RESTART_WINDOW = 3600
WORKSPACE = 'folder:015bac1d-df1b-44e9-9c82-979fdabe88fc'   # GOD's home folder workspace in Orca (DISPATCH_LOOP_WORKSPACE)
TITLE = 'GOD dispatcher'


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


def next_start(started: float, ended: float, every: int = EVERY, rest: int = REST) -> float:
    """When the next fast tick starts (ADR 0037): `every` seconds after this one started, or `rest` seconds after it ended when it ran
    over. Fixed rate: the gap is a minute whenever the tick fits inside it."""
    return started + every if ended <= started + every else ended + rest


CHILDREN = {}       # name -> the last child process spawn_once started (reaped when the next one is due)


def spawn_once(name: str, state: Path, argv: list) -> bool:
    """Start `argv` as a child beside the loop unless the last one still holds <state>/<name>.lock (ADR 0036). The child takes that lock
    itself (a non-blocking flock, `bin/dispatch housekeeping` and `keep-pages`); this only tests it, so a child that dies frees it. Output
    goes to <state>/<name>.log. The child stays in the loop's process group and terminal (ADR 0035: the sweep spares the dispatcher loop's
    box, and a loop that ends takes its children with it). Never waits for it. True when started."""
    import fcntl
    Path(state).mkdir(parents=True, exist_ok=True)
    old = CHILDREN.get(name)
    if old is not None and old.poll() is None:
        return False
    with open(Path(state) / f'{name}.lock', 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False            # one started by another loop or by hand still runs
        fcntl.flock(lock, fcntl.LOCK_UN)
    with open(Path(state) / f'{name}.log', 'a') as log:
        CHILDREN[name] = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    return True


def loop(config, state: Path, tick, every: int = EVERY, rounds: int = 0, mail=None, housekeeping=None, housekeeping_every: int = HOUSEKEEPING_EVERY,
         failing=None, clock=time.time, restart=None, housekeeping_argv=None, keeper_argv=None, keep_every: float = KEEP_EVERY,
         sleep=time.sleep, spawn=None) -> int:
    """A fast tick every `every` seconds, started on the minute (ADR 0037): the next tick starts `every` seconds after this one started,
    or REST seconds after it ended when it ran over, never `every` seconds after the work. Each round binds the Runs, ticks, reads the
    loop's own mail (`mail`: a worker's question becomes a page in Chrome, #597), starts housekeeping as its own process when
    `housekeeping_every` seconds have passed (`housekeeping_argv`, ADR 0036), beats, waits for the next start and pulls main. The page
    keeper runs as its own process every `keep_every` seconds (`keeper_argv`), on a thread of its own, so a long tick never delays it.
    `housekeeping` (a function) runs inline instead when no argv is given (tests). `failing(text)` is called once when the tick raised
    RAISES times in a row (the loop itself failing is a page, #605)."""

    if not (os.environ.get('ORCA_TERMINAL_HANDLE') or os.environ.get('ORCA_AGENT_SESSION_ID')):
        print('dispatch loop: not inside an Orca terminal; worker-start would be refused. Use `dispatch ensure-loop`.', file=sys.stderr)
        return 2
    code_root = Path(os.environ.get('DISPATCH_CODE_ROOT') or ROOT)
    LOADED.setdefault(str(code_root), _head(code_root))
    spawn = spawn or spawn_once
    done = threading.Event()
    if keeper_argv:
        def keeper():
            while not done.is_set():
                _guarded('page keeper', lambda: spawn('page-keeper', state, keeper_argv))
                done.wait(keep_every)
        threading.Thread(target=keeper, name='page-keeper', daemon=True).start()
    try:
        return _rounds(config, state, tick, every, rounds, mail, housekeeping, housekeeping_every, failing, clock, restart, housekeeping_argv,
                       sleep, spawn)
    finally:
        done.set()


def _rounds(config, state, tick, every, rounds, mail, housekeeping, housekeeping_every, failing, clock, restart, housekeeping_argv, sleep,
            spawn) -> int:
    n = 0
    raised = 0
    last_housekeeping = None
    while True:
        started = clock()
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
        if (housekeeping_argv or housekeeping) and (last_housekeeping is None or now - last_housekeeping >= housekeeping_every):
            last_housekeeping = now
            if housekeeping_argv:
                _guarded('housekeeping', lambda: spawn('housekeeping', state, housekeeping_argv))
            else:
                _guarded('housekeeping', lambda: housekeeping(config, state))
        beat_file(state).write_text(f'{time.time()} {os.getpid()}\n')
        n += 1
        if rounds and n >= rounds:
            return 0
        wait = next_start(started, clock(), every, min(REST, every)) - clock()     # a shorter period (tests, --every) rests no longer than it
        if wait > 0:
            sleep(wait)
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
    """Open an Orca terminal running the loop unless the loop's heartbeat is fresh."""
    if fresh(state):
        return {'action': 'ensure-loop', 'running': True}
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


def _quote(a: str) -> str:
    import shlex
    return shlex.quote(str(a))
