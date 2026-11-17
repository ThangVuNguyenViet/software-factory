"""Ship runs that outlive the session that started them (sf#231).

On 18 Nov 2026 the owner restarted the Claude app and every ship run an agent session had started died with it; the one run started
with nohup lived. So `bin/ship` and `ship gate-run`, when an agent or a person starts them, start the real run detached: in a session
and process group of its own, stdin from /dev/null, its output in files. The caller then becomes a waiter (`ship wait <id>`) that
prints the run's output as it comes and exits with the run's exit code, so a caller sees what it saw before. When the caller goes
(the app quits, a harness ends it), the run goes on; `ship wait <id>` follows it again from any session and gives its result.

  <runs>/<id>/run.json     what runs: argv, cwd, the caller's pid, the run's pids, when it started
  <runs>/<id>/stdout.log   the run's stdout; stderr.log its stderr
  <runs>/<id>/exit.json    written by the run's keeper when the run ends: its exit code (or the signal that ended it)

<runs> is SHIP_RUNS_DIR, else ship-runs beside the gate lock (~/.dsh/state/ship-runs). A run never detaches again: everything it
starts carries SHIP_RUN_ID, and a step inside a gate that holds a slot (SHIP_GATE_HELD) runs in place. SHIP_DETACH=0 runs in place.

Signals: Ctrl-C (SIGINT) on the waiter stops the run too, as it did before. SIGHUP and SIGTERM on the waiter, and SIGKILL, end only the
waiter: those are what a closing app or harness sends. `kill <keeper pid>` (in run.json) stops a run on purpose; the keeper passes it on.
Runs on macOS's /usr/bin/python3 (3.9).
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Runs kept in the runs folder; older ones that have ended are removed when a new one starts.
KEEP = 200


def runs_dir():
    if os.environ.get('SHIP_RUNS_DIR'):
        return Path(os.environ['SHIP_RUNS_DIR'])
    lock = os.environ.get('SHIP_GATE_LOCK') or str(Path.home() / '.dsh/state/ship-gate.lock')
    return Path(lock).parent / 'ship-runs'


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def write_json(path, value):
    tmp = Path(f'{path}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(value))
    os.replace(tmp, path)


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, TypeError, ValueError):
        return False
    except PermissionError:
        return True
    return True


def detached():
    """Whether this process should run in place: it is already a detached run, a step inside a held gate, or detaching is off."""
    return bool(os.environ.get('SHIP_RUN_ID') or os.environ.get('SHIP_GATE_HELD') or os.environ.get('SHIP_DETACH') == '0')


def prune(folder):
    ended = sorted((p for p in folder.iterdir() if (p / 'exit.json').exists()), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    for old in ended[:-KEEP]:
        for file in old.iterdir():
            file.unlink(missing_ok=True)
        old.rmdir()


def detach(name):
    """Restarts this command as a detached run and makes this process its waiter; returns at once when it should run in place.
    `name` is what the run is called in `ship runs`."""
    if detached():
        return
    folder = runs_dir()
    folder.mkdir(parents=True, exist_ok=True)
    prune(folder)
    run_id = f'{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}'
    run = folder / run_id
    run.mkdir()
    argv = [sys.executable, str(Path(sys.argv[0]).resolve()), *sys.argv[1:]]
    write_json(run / 'run.json', {'id': run_id, 'name': name, 'argv': argv, 'cwd': os.getcwd(), 'caller': os.getpid(), 'at': time.time()})
    keeper = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), 'keep', str(run)],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, 'SHIP_RUN_ID': run_id, 'PYTHONUNBUFFERED': '1'},
    )
    print(
        f'ship: running detached as {run_id} (pid {keeper.pid}), so it outlives this session; if this session goes, '
        f'`ship wait {run_id}` follows it and gives its result. Output: {run}',
        file=sys.stderr,
        flush=True,
    )
    # The caller becomes the waiter: same pid, so whoever waits on it still gets the run's output and exit code.
    os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), 'wait', run_id, '--keeper', str(keeper.pid)])


def keep(run):
    """The run's keeper, in its own session: starts the command, passes on SIGTERM and SIGINT, and writes exit.json when it ends."""
    run = Path(run)
    info = read_json(run / 'run.json')
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    with open(run / 'stdout.log', 'ab') as out, open(run / 'stderr.log', 'ab') as err:
        child = subprocess.Popen(info['argv'], cwd=info['cwd'], stdin=subprocess.DEVNULL, stdout=out, stderr=err)
    write_json(run / 'run.json', {**info, 'keeper': os.getpid(), 'pid': child.pid})

    def forward(number, _frame):
        try:
            child.send_signal(number)
        except ProcessLookupError:
            pass

    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGINT, forward)
    code = child.wait()
    result = {'code': code if code >= 0 else 128 - code, 'at': time.time()}
    if code < 0:
        result['signal'] = -code
    write_json(run / 'exit.json', result)
    return result['code']


def find(run_id):
    folder = runs_dir()
    if run_id:
        return folder / run_id
    started = sorted(folder.glob('*/run.json'), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    mine = [p.parent for p in started if (read_json(p) or {}).get('cwd') == os.getcwd()]
    return mine[-1] if mine else None


def wait(run_id=None, keeper=None):
    """Prints the run's output from the start as it comes and exits with its code. Without an id, the latest run from this folder."""
    run = find(run_id)
    if not run or not (run / 'run.json').exists():
        print(f'ship wait: no run {run_id or "started from " + os.getcwd()} in {runs_dir()}', file=sys.stderr)
        return 2
    info = read_json(run / 'run.json') or {}
    keeper_pid = keeper or info.get('keeper')

    def stop(number, _frame):
        if number == signal.SIGINT and keeper_pid:
            # Ctrl-C at the caller stops the run, as it did when the run was the caller.
            try:
                os.kill(int(keeper_pid), signal.SIGINT)
            except ProcessLookupError:
                pass
            return
        print(f'\nship: stopped waiting; run {run.name} goes on. `ship wait {run.name}` follows it.', file=sys.stderr, flush=True)
        os._exit(128 + number)

    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, stop)
    streams = [[run / 'stdout.log', sys.stdout.buffer, 0], [run / 'stderr.log', sys.stderr.buffer, 0]]

    def drain():
        for stream in streams:
            try:
                with open(stream[0], 'rb') as handle:
                    handle.seek(stream[2])
                    chunk = handle.read()
            except OSError:
                continue
            if chunk:
                stream[1].write(chunk)
                stream[1].flush()
                stream[2] += len(chunk)

    gone_since = None
    while True:
        if keeper:
            # This process started the keeper, so it reaps it; a keeper reaped here can no longer be seen alive.
            try:
                if os.waitpid(int(keeper), os.WNOHANG)[0]:
                    keeper = None
            except ChildProcessError:
                keeper = None
        done = read_json(run / 'exit.json')
        drain()
        if done:
            return int(done.get('code', 1))
        keeper_pid = keeper_pid or (read_json(run / 'run.json') or {}).get('keeper')
        if keeper_pid and not keeper and not alive(keeper_pid):
            # The keeper writes exit.json as it ends; give a write in flight a moment.
            gone_since = gone_since or time.monotonic()
            if time.monotonic() - gone_since > 2:
                print(f'ship: run {run.name} ended without a result (its keeper, pid {keeper_pid}, was killed)', file=sys.stderr)
                return 1
        time.sleep(0.1)


def runs(as_json=False):
    """The runs in the runs folder, newest last: id, what, where, and running or the exit code."""
    folder = runs_dir()
    rows = []
    for path in sorted(folder.glob('*/run.json'), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []:
        info = read_json(path) or {}
        done = read_json(path.parent / 'exit.json')
        state = f'exit {done.get("code")}' if done else ('running' if alive(info.get('keeper') or 0) else 'ended without a result')
        rows.append({**info, 'state': state, 'dir': str(path.parent)})
    if as_json:
        print(json.dumps(rows, indent=1))
    else:
        for row in rows[-30:]:
            started = time.strftime('%m-%d %H:%M', time.localtime(row.get('at', 0)))
            what = ' '.join(Path(a).name if i < 2 else a for i, a in enumerate(row.get('argv', [])[1:]))[:90]
            print(f'{row.get("id")}  {started}  {row["state"]:<22} {what}  ({row.get("cwd")})')
        if not rows:
            print(f'no ship runs in {folder}')
    return 0


def main(argv):
    if argv[:1] == ['keep']:
        return keep(argv[1])
    if argv[:1] == ['wait']:
        rest = argv[1:]
        keeper = int(rest[rest.index('--keeper') + 1]) if '--keeper' in rest else None
        ids = [a for i, a in enumerate(rest) if not a.startswith('--') and (i == 0 or rest[i - 1] != '--keeper')]
        return wait(ids[0] if ids else None, keeper)
    if argv[:1] == ['runs']:
        return runs('--json' in argv)
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
