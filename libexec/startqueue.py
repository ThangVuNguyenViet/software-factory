"""The Mac's session start queue (sf#196): every agent session start waits here, first come first served, until the Mac has room,
and two starts are at least CAPACITY_LAUNCH_GAP_SECONDS (10) apart. No fixed "one at a time": as many start as there is room for.

Reused, not invented:
  queue    libexec/py's ticket queue: one ticket file per waiter (<state>/capacity-start.lock.queue/<pid>.json, one atomic
           create), oldest first, a dead or unrefreshed waiter removed (live_tickets).
  wait     each waiter holds a kernel flock on its own <pid>.lock while it waits; the one behind it blocks on that flock, so it
           wakes the moment the waiter ahead starts, gives up or dies (the kernel drops a flock with its process). No polling.
  room     bin/machine capacity's checks (decide): memory pressure, swap, free disk, live sessions per project and on the Mac. Sessions
           still queued are not counted: they have not started work.
  wake     the front waiter without room sleeps on the exit of any live session (kqueue NOTE_EXIT on macOS). Memory freeing with
           no session exiting has no event, so it also rechecks every CAPACITY_RECHECK_SECONDS (60) while it waits: the one
           remaining poll, and only while a waiter exists (a memory-pressure notification helper can replace it).
  log      one JSON line per decision (queued, refused, launched, failed, retried, gave-up) in runs/capacity.jsonl (CAPACITY_LOG).

Settings: CAPACITY_STATE_DIR (default ~/.dsh/state), CAPACITY_LAUNCH_GAP_SECONDS, CAPACITY_RECHECK_SECONDS,
CAPACITY_LAUNCH_FAIL_SECONDS (a command that fails within this many seconds, 30, failed to launch and is queued again once).
"""

import fcntl
import json
import os
import select
import signal
import threading
import time
from pathlib import Path

import machine

ROOT = Path(__file__).resolve().parent.parent

# A ticket not refreshed for this long belongs to a frozen waiter or a reused pid; a waiting start refreshes it every poll.
STALE_SECONDS = float(os.environ.get('SHIP_GATE_STALE_SECONDS', '600'))
# A ticket that does not parse may be half written; it is removed only after this long.
UNREADABLE_SECONDS = 60
LEGACY_STALE_SECONDS = 24 * 3600


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (TypeError, ValueError):
        return False
    return True


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def write_atomic(path, value, exclusive=False):
    """Writes the whole file or nothing, so no reader sees half of it; `exclusive` fails when the file exists."""
    path = Path(path)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    tmp.write_text(json.dumps(value))
    try:
        if exclusive:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Paths:
    """The queue's files beside its lock: <lock>.queue/<pid>.json, one ticket per waiter."""

    def __init__(self, lock):
        self.lock = Path(lock)
        self.queue = self.lock.with_name(self.lock.name + '.queue')

    def ticket(self, pid):
        return self.queue / f'{pid}.json'


def order(ticket):
    return (float(ticket.get('at', 0)), int(ticket.get('pid', 0)))


def live_tickets(paths, reap=True, skip_stale=False):
    """The queue's tickets, oldest first. Removes those of dead gates and, unless `skip_stale` (the caller itself was frozen, as on a
    Mac that slept, so every other gate looks stale too), those not refreshed within the stale limit."""
    now, tickets = time.time(), []
    for entry in sorted(paths.queue.glob('*.json')) if paths.queue.is_dir() else []:
        ticket = read_json(entry)
        if not isinstance(ticket, dict) or 'pid' not in ticket or 'at' not in ticket:
            try:
                if reap and now - entry.stat().st_mtime > UNREADABLE_SECONDS:
                    entry.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        if 'beat' in ticket:
            stale = not skip_stale and now - float(ticket['beat']) > STALE_SECONDS
        else:
            stale = now - float(ticket['at']) > LEGACY_STALE_SECONDS
        if not alive(ticket['pid']) or stale:
            if reap:
                entry.unlink(missing_ok=True)
            continue
        tickets.append(ticket)
    return sorted(tickets, key=order)


def minutes(seconds):
    return f'{round(seconds / 60)} min'


class _Tick(Exception):
    pass


def lock_or_wait(lock, seconds):
    """Waits up to `seconds` in the kernel for the flock, beside any older `ship` blocked on the same file, so the front of the queue
    is not outrun by a waiter that blocks; True when it holds the lock."""
    if threading.current_thread() is not threading.main_thread() or seconds <= 0:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            time.sleep(max(seconds, 0))
            return False
    armed = [True]

    def tick(*_):
        if armed[0]:
            raise _Tick

    previous = signal.signal(signal.SIGALRM, tick)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        armed[0] = False
        return True
    except _Tick:
        armed[0] = False
        # The tick may land just after the lock was taken; asking again on the same open file says which.
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
    finally:
        armed[0] = False
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def gap_seconds():
    return float(os.environ.get('CAPACITY_LAUNCH_GAP_SECONDS', '10'))


def recheck_seconds():
    return float(os.environ.get('CAPACITY_RECHECK_SECONDS', '60'))


def launch_fail_seconds():
    return float(os.environ.get('CAPACITY_LAUNCH_FAIL_SECONDS', '30'))


def paths():
    return Paths(lock=machine.state_dir() / 'capacity-start.lock')


def last_launch_path(where):
    return where.lock.with_name(where.lock.name + '.last-launch.json')


def log_path():
    return Path(os.environ.get('CAPACITY_LOG') or ROOT / 'runs' / 'capacity.jsonl')


def log(event, **fields):
    record = {'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'event': event, 'pid': os.getpid(), **fields}
    try:
        log_path().parent.mkdir(parents=True, exist_ok=True)
        with open(log_path(), 'a') as out:
            out.write(json.dumps(record) + '\n')
    except OSError:
        pass


def lock_file(where, pid):
    return where.queue / f'{pid}.lock'


def queued_session_pids(where):
    """The agent processes of sessions still in the queue: they wait in their start hook, so they are not counted as running."""
    return {int(t['sessionPid']) for t in live_tickets(where, reap=False) if t.get('sessionPid')}


def wait_for_exit(pids, seconds):
    """Sleeps until one of `pids` exits (kqueue on macOS) or `seconds` pass."""
    if seconds <= 0:
        return
    if not pids or not hasattr(select, 'kqueue'):
        time.sleep(seconds)
        return
    queue = select.kqueue()
    try:
        watched = 0
        for pid in pids:
            event = select.kevent(
                pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT, fflags=select.KQ_NOTE_EXIT
            )
            try:
                queue.control([event], 0, 0)
                watched += 1
            except OSError:
                return  # already gone: room may have freed
        if watched:
            queue.control(None, 1, seconds)
        else:
            time.sleep(seconds)
    finally:
        queue.close()


class Waiter:
    """One start waiting its turn. `room(excluded_pids)` gives the reasons there is no room (empty when there is)."""

    def __init__(self, room, project=None, session_pid=None, label=None, where=None, first_at=None):
        self.room, self.where = room, where or paths()
        self.ticket = {'pid': os.getpid(), 'at': first_at or time.time(), 'project': project or '', 'label': (label or '')[:160],
                       **({'sessionPid': session_pid} if session_pid else {})}  # fmt: skip
        self.lock = None
        self.file = self.where.ticket(os.getpid())

    def enter(self):
        self.where.queue.mkdir(parents=True, exist_ok=True)
        self.lock = open(lock_file(self.where, os.getpid()), 'a')  # noqa: SIM115 held until leave()
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.beat()
        log('queued', project=self.ticket['project'], label=self.ticket['label'], ahead=len(self.ahead()))

    def beat(self, waiting_for=None):
        self.ticket['beat'] = time.time()
        if waiting_for is not None:
            self.ticket['waitingFor'] = waiting_for
        write_atomic(self.file, self.ticket)

    def ahead(self):
        return [t for t in live_tickets(self.where) if order(t) < order(self.ticket)]

    def leave(self):
        self.file.unlink(missing_ok=True)
        if self.lock:
            lock_file(self.where, os.getpid()).unlink(missing_ok=True)
            self.lock.close()
            self.lock = None

    def wait_behind(self, before, seconds):
        """Blocks in the kernel on the flock of the waiter just ahead until it leaves, or `seconds` pass."""
        try:
            theirs = open(lock_file(self.where, before['pid']))  # noqa: SIM115 closed by the with below
        except FileNotFoundError:
            return  # it left between the read and the open
        with theirs:
            if lock_or_wait(theirs, seconds):
                fcntl.flock(theirs, fcntl.LOCK_UN)

    def turn(self, deadline=None):
        """Waits until this start is first, the Mac has room and the launch gap has passed; then records the launch and leaves the
        queue. True when it may start, False when the deadline passed first."""
        self.enter()
        said = None
        try:
            while True:
                left = None if deadline is None else deadline - time.time()
                if left is not None and left <= 0:
                    log('gave-up', project=self.ticket['project'], waitedSeconds=round(time.time() - self.ticket['at']),
                        waitingFor=self.ticket.get('waitingFor'))  # fmt: skip
                    return False
                step = recheck_seconds() if left is None else min(recheck_seconds(), left)
                ahead = self.ahead()
                if ahead:
                    self.beat(f'{len(ahead)} ahead in the queue')
                    self.wait_behind(ahead[-1], step)
                    continue
                excluded = queued_session_pids(self.where)
                reasons = self.room(excluded)
                if reasons:
                    self.beat('; '.join(reasons))
                    if reasons != said:
                        log('refused', project=self.ticket['project'], reasons=reasons)
                        said = reasons
                    live = [s['pid'] for s in machine.live_sessions() if s['pid'] not in excluded] if hasattr(select, 'kqueue') else []
                    wait_for_exit(live, step)
                    continue
                last = read_json(last_launch_path(self.where)) or {}
                wait = float(last.get('at', 0)) + gap_seconds() - time.time()
                if wait > 0:
                    self.beat(f'launch gap, {wait:.0f} s')
                    time.sleep(min(wait, step))
                    continue
                now = time.time()
                write_atomic(last_launch_path(self.where), {'at': now, 'pid': os.getpid(), 'project': self.ticket['project']})
                log(
                    'launched',
                    project=self.ticket['project'],
                    label=self.ticket['label'],
                    waitedSeconds=round(now - self.ticket['at'], 1),
                    epoch=round(now, 3),
                )
                return True
        finally:
            self.leave()


def status(where=None):
    """The queue now: each waiter's position, wait and reason, and the last launch."""
    where = where or paths()
    now, lines = time.time(), []
    tickets = live_tickets(where, reap=False)
    for place, ticket in enumerate(tickets, 1):
        what = ticket.get('label') or ticket.get('project') or 'session'
        lines.append(f'  {place}. pid {ticket["pid"]} {what}: waited {minutes(now - float(ticket["at"]))}, '
                     f'waiting for: {ticket.get("waitingFor") or "its turn"}')  # fmt: skip
    last = read_json(last_launch_path(where))
    head = f'capacity: {len(tickets)} waiting to start' + (':' if tickets else '')
    tail = f'last start {minutes(now - float(last["at"]))} ago ({last.get("project") or "standalone"})' if last else 'no start yet'
    return '\n'.join([head, *lines, tail])
