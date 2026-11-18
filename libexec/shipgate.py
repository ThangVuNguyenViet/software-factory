"""The machine-wide gate slot that every `ship gate` on this Mac takes before it runs a project's checks, in the order the gates asked.

Gates take a run slot in first-come order, with backfill. There is no count of slots (owner, 2026-11-17, sf#223: "all gates are
computer resource dependent, not depending on the number"): the gate at the front of the queue takes a new slot when the Mac has room
for it, and a gate behind it that fits starts first when the front one does not fit (sf#231), never taking memory a gate ahead of it is
planned to need (`plan`: conservative backfill, as Slurm's sched/backfill).

  queue    each gate writes a ticket, ship-gate.lock.queue/<pid>.json, with one atomic create, and takes a free slot when its ticket
           is first and the Mac has room, or when the plan starts it now past gates ahead that wait for room; it removes the ticket as
           it takes the slot. The decision and the slot are taken under one flock (ship-gate.lock.admit), so two gates never count
           the same free memory. A ticket whose pid is dead, or that has not been refreshed for
           the stale limit, is removed, so a crashed or frozen gate never blocks the queue. A gate whose ticket was removed while it
           was alive (a Mac that slept) writes it again with its first time, so it keeps its place.
  places   a waiting gate also writes its place, ship-gate.lock.places/<key>.json, keyed on its checkout, head, label and kind, and
           removes it when it takes a slot. A gate stopped while it waited (SIGTERM, a kill, a crash) leaves the place behind; a rerun
           with the same key within SHIP_GATE_PLACE_SECONDS (30 min) of the stop asks with the first time, so it gets its old place
           back instead of joining the end. A place is never a ticket: it orders only a live gate that claims it, so a gate that never
           comes back blocks nobody, and an expired place is removed.
  holder   the gate that holds a slot writes who it is beside the lock (ship-gate.lock.holder, ship-gate.lock.slotN.holder) and removes
           it when it ends; `ship status` and the review tooling read it.
  room     with no gate running, the gate at the front always starts. With gates running it starts only while the Mac's available
           memory (vm_stat: free, inactive, speculative and purgeable pages), less what the running gates have still to grow into,
           holds its own expected peak plus SHIP_GATE_FREE_FLOOR_MB, and the 1-minute load per core is under SHIP_GATE_MAX_LOAD.
           A gate's expected peak is the 90th percentile of the measured peaks of recent gates of its kind (static or full) in the
           history, else the default measured on 17 Nov 2026; SHIP_GATE_MEMORY_MB replaces it. Each gate samples its own process
           tree while it runs and writes its peak (peakMB) and its wait (waitedSeconds) to the history, so the estimate follows the
           machine.
  memory   the gate at the front waits while memory pressure is critical (level 4; SHIP_MEMORY_WAIT_LEVEL) before it takes a slot.
           With no gate running it waits for at most SHIP_MEMORY_WAIT_SECONDS (5 min), then runs anyway and says so; with gates
           running it waits until they end or the pressure falls, so nothing is forced in beside them. It keeps its place and never
           holds a slot while it waits. A warning (level 2) does not wait: with swap full it never clears, and a gate measured at
           level 2 ran 500 s with no failure.
  slots    ship-gate.lock is slot 0 and ship-gate.lock.slotN the others, as many as run; a gate takes the first free one. The kernel
           drops a flock when its process dies, however it dies, and children do not inherit it.
  timeout  the caller ends a gate that runs longer than its limit and frees the slot (see `ship gate`).
  disk     a gate refuses to start while the disk holding the queue or the checkout has less than SHIP_GATE_MIN_FREE_GIB (6) free: it
           checks before it queues and again when its turn comes, so it says so plainly instead of failing with ENOSPC halfway.

The files match the queue of the earlier deepseek-stack `ship` (pid, at, checkout, branch; same holder file), so both share one queue.

Settings: SHIP_GATE_LOCK (the lock path; tests point it at a temporary directory), SHIP_GATE_MEMORY_MB, SHIP_GATE_FREE_FLOOR_MB,
SHIP_GATE_MAX_LOAD, SHIP_VM_STAT, SHIP_PS, SHIP_GATE_SAMPLE_SECONDS, SHIP_GATE_POLL_SECONDS, SHIP_GATE_SAY_SECONDS, SHIP_GATE_STALE_SECONDS, SHIP_SYSCTL,
SHIP_MEMORY_POLL_SECONDS, SHIP_MEMORY_WAIT_SECONDS, SHIP_MEMORY_WAIT_LEVEL, SHIP_GATE_MIN_FREE_GIB, SHIP_PROGRESS_FILE, SHIP_GATE_PLACE_SECONDS. No network calls: the queue reads and writes local files only.
"""

import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

# A ticket not refreshed for this long belongs to a frozen gate or a reused pid; a waiting gate refreshes it every poll.
STALE_SECONDS = float(os.environ.get('SHIP_GATE_STALE_SECONDS', '600'))
# A ticket from the earlier deepseek-stack `ship` is never refreshed, so only a dead pid or a day of age removes it.
LEGACY_STALE_SECONDS = 24 * 3600
# A ticket that does not parse may be half written by the earlier `ship`, which writes in place; it is removed only after this long.
UNREADABLE_SECONDS = 60
# What a gate is guessed to take when nothing on this machine says otherwise.
DEFAULT_ESTIMATE_SECONDS = 900
HISTORY_KEEP = 200
# A gate's peak memory (its whole process tree, MiB) until the history holds three measured peaks of its kind. The full one is a
# hackathon gate measured on 17 Nov 2026 (docs/research/research-261117-gate-memory-measured.md); the static one (ESLint) was not
# seen running that day and is a guess that the first three static gates replace.
DEFAULT_GATE_MB = {'full': 4600, 'static': 2500}
# Measured peaks of this many recent gates of a kind set the estimate.
PEAK_SAMPLE = 20
# A running gate past its expected end is taken to end within this long when the queue plans who starts (see `plan`).
OVERDUE_SECONDS = 60


def poll_seconds():
    return float(os.environ.get('SHIP_GATE_POLL_SECONDS', '2'))


def say_seconds():
    return float(os.environ.get('SHIP_GATE_SAY_SECONDS', '30'))


def place_seconds():
    """How long after a waiting gate was stopped a rerun of it gets its place back."""
    return float(os.environ.get('SHIP_GATE_PLACE_SECONDS', '1800'))


def memory_poll_seconds():
    return float(os.environ.get('SHIP_MEMORY_POLL_SECONDS', '5'))


def memory_wait_seconds():
    return float(os.environ.get('SHIP_MEMORY_WAIT_SECONDS', '300'))


def memory_wait_level():
    """The pressure level a gate waits out before it starts: 4, critical. macOS reports 1 normal, 2 warning, 4 critical."""
    return int(os.environ.get('SHIP_MEMORY_WAIT_LEVEL', '4'))


def free_floor_mb():
    """Memory left free beside the gates' expected peaks, for the agent sessions and apps that share the Mac."""
    return float(os.environ.get('SHIP_GATE_FREE_FLOOR_MB', '1024'))


def max_load():
    """The 1-minute load per core above which no further gate starts beside a running one."""
    return float(os.environ.get('SHIP_GATE_MAX_LOAD', '1.5'))


def sample_seconds():
    return float(os.environ.get('SHIP_GATE_SAMPLE_SECONDS', '5'))


def min_free_gib():
    """The free space a gate needs to start. 13 Nov 2026: a gate failed with ENOSPC in ~/.dsh/state with 4.1 GiB free."""
    return float(os.environ.get('SHIP_GATE_MIN_FREE_GIB', '6'))


class DiskTooFull(Exception):
    pass


def require_free_disk(paths=None):
    """Raises DiskTooFull when the disk under the gate's state or the checkout has less than min_free_gib() free."""
    floor = min_free_gib()
    for where in dict.fromkeys(str(p) for p in (paths or [])):
        try:
            usage = shutil.disk_usage(where)
        except OSError:
            continue
        free = usage.free / 1024**3
        if free < floor:
            raise DiskTooFull(
                f'only {free:.1f} GiB is free on the disk holding {where}; a gate needs {floor:.0f} GiB, so it did not start. '
                'Free space (bin/machine disk-report shows what fills the disk), then run it again.'
            )


def sh(args):
    try:
        return subprocess.run(args, check=False, text=True, capture_output=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def memory_level():
    """macOS's memory pressure: 1 normal, 2 warning, 4 critical. A test suite on top of critical pressure can freeze the machine."""
    try:
        return int(
            subprocess.run(
                [os.environ.get('SHIP_SYSCTL', 'sysctl'), '-n', 'kern.memorystatus_vm_pressure_level'],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return 1


def available_mb():
    """Memory the machine can hand a new gate without swapping, MiB: free, inactive, speculative and purgeable pages from vm_stat
    (SHIP_VM_STAT replaces it), else MemAvailable from /proc/meminfo on Linux. None when unknown: then no gate starts beside a
    running one."""
    out = sh([os.environ.get('SHIP_VM_STAT', 'vm_stat')])
    size = re.search(r'page size of (\d+) bytes', out)
    if size:
        pages = 0
        for name in ('free', 'inactive', 'speculative', 'purgeable'):
            found = re.search(rf'^Pages {name}:\s+(\d+)', out, re.MULTILINE)
            pages += int(found.group(1)) if found else 0
        return pages * int(size.group(1)) / 1024**2
    if os.environ.get('SHIP_VM_STAT'):
        return None
    try:
        found = re.search(r'^MemAvailable:\s+(\d+) kB', Path('/proc/meminfo').read_text(), re.MULTILINE)
    except OSError:
        return None
    return int(found.group(1)) / 1024 if found else None


def load_per_core():
    """The 1-minute load average per core, from sysctl (vm.loadavg, hw.ncpu); None when unknown."""
    sysctl = os.environ.get('SHIP_SYSCTL', 'sysctl')
    found = re.search(r'([\d.]+)', sh([sysctl, '-n', 'vm.loadavg']))
    cores = sh([sysctl, '-n', 'hw.ncpu'])
    try:
        return float(found.group(1)) / max(1, int(cores)) if found else None
    except ValueError:
        return None


def process_table():
    """{pid: (ppid, rss KiB)} from one ps call (SHIP_PS replaces ps)."""
    table = {}
    for row in sh([os.environ.get('SHIP_PS', 'ps'), '-axo', 'pid=,ppid=,rss=']).splitlines():
        parts = row.split()
        if len(parts) >= 3 and all(part.isdigit() for part in parts[:3]):
            table[int(parts[0])] = (int(parts[1]), int(parts[2]))
    return table


def tree_mb(pid, table=None):
    """The resident memory of a process and everything under it, MiB. A server a step started and let go (re-parented to launchd)
    is not counted."""
    table = process_table() if table is None else table
    children = {}
    for child, (parent, _) in table.items():
        children.setdefault(parent, []).append(child)
    total, stack, seen = 0, [int(pid)], set()
    while stack:
        current = stack.pop()
        if current in seen or current not in table:
            continue
        seen.add(current)
        total += table[current][1]
        stack.extend(children.get(current, []))
    return total / 1024


def say(text):
    """A status line on stdout and, in a checkout with a ship run (its git directory's ship-run folder), in that run's progress log.
    SHIP_PROGRESS_FILE names another log."""
    print(text, flush=True)
    try:
        log = os.environ.get('SHIP_PROGRESS_FILE')
        if not log:
            git_dir = sh(['git', 'rev-parse', '--absolute-git-dir'])
            log = str(Path(git_dir) / 'ship-run' / 'progress.log') if git_dir else ''
        if log and Path(log).parent.is_dir():
            with open(log, 'a') as out:
                out.write(f'{time.strftime("%H:%M:%S")} {text}\n')
    except OSError:
        pass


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
    def __init__(self, lock=None):
        self.lock = Path(lock or os.environ.get('SHIP_GATE_LOCK') or Path.home() / '.dsh/state/ship-gate.lock')
        self.queue = self.lock.with_name(self.lock.name + '.queue')
        self.config = self.lock.with_name(self.lock.name + '.config.json')
        self.history = self.lock.with_name(self.lock.name + '.history.jsonl')
        self.places = self.lock.with_name(self.lock.name + '.places')
        self.admit = self.lock.with_name(self.lock.name + '.admit')

    def slot(self, index):
        return self.lock if index == 0 else self.lock.with_name(f'{self.lock.name}.slot{index}')

    def holder(self, index):
        return self.slot(index).with_name(self.slot(index).name + '.holder')

    def ticket(self, pid):
        return self.queue / f'{pid}.json'

    def place(self, key):
        return self.places / f'{key}.json'


def place_key(ticket):
    """What makes a rerun the same gate: the same checkout at the same head, running the same thing. None without a head, since
    then a rerun may be checking other code."""
    if not ticket.get('head') or not ticket.get('checkout'):
        return None
    same = [ticket['checkout'], ticket['head'], bool(ticket.get('static')), ticket.get('label') or '']
    return hashlib.sha256(json.dumps(same).encode()).hexdigest()[:20]


def remembered_places(paths, reap=True):
    """The places of gates stopped while they waited, still within the window, oldest first; expired ones are removed. Each has
    `stoppedAt`, its file's last refresh."""
    now, found = time.time(), []
    for entry in sorted(paths.places.glob('*.json')) if paths.places.is_dir() else []:
        place = read_json(entry)
        try:
            stopped = entry.stat().st_mtime
        except OSError:
            continue
        if not isinstance(place, dict) or 'at' not in place:
            if reap and now - stopped > UNREADABLE_SECONDS:
                entry.unlink(missing_ok=True)
            continue
        # A waiting gate touches its place every poll; a live pid with an untouched place is another program that reused it.
        if alive(place.get('pid')) and now - stopped <= STALE_SECONDS:
            continue
        if now - stopped > place_seconds():
            if reap:
                entry.unlink(missing_ok=True)
            continue
        found.append({**place, 'stoppedAt': stopped})
    return sorted(found, key=order)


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


def slot_indexes(paths):
    """The slots that have a lock or a holder file: ship-gate.lock[.holder] is 0, ship-gate.lock.slotN[.holder] is N."""
    found = {0} if paths.lock.exists() or paths.holder(0).exists() else set()
    for file in paths.lock.parent.glob(paths.lock.name + '.slot*'):
        match = re.fullmatch(re.escape(paths.lock.name) + r'\.slot(\d+)(\.holder)?', file.name)
        if match:
            found.add(int(match.group(1)))
    return sorted(found)


def holders(paths, reap=True):
    """Who holds each slot, from the holder files; a file whose gate died is removed."""
    found = []
    for index in slot_indexes(paths):
        file = paths.holder(index)
        if not file.exists():
            continue
        holder = read_json(file)
        if not isinstance(holder, dict) or not alive(holder.get('pid')):
            if reap and holder is not None:
                file.unlink(missing_ok=True)
            continue
        found.append({**holder, 'slot': index})
    return found


def slot_free(paths, index):
    """Whether nobody holds the slot's flock, for `ship status`; it takes and drops the lock in one step, never while waiting."""
    try:
        with open(paths.slot(index), 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
    except BlockingIOError:
        return False
    except OSError:
        return True


def gate_seconds(report):
    """How long the last gate in `report` ran, from its gate.json, or None."""
    result = read_json(Path(report) / 'gate.json') if report else None
    steps = [step.get('seconds') for step in (result or {}).get('steps', []) if isinstance(step.get('seconds'), (int, float))]
    return sum(steps) if steps else None


def history(paths, static=None):
    lines = []
    try:
        lines = paths.history.read_text().splitlines()[-HISTORY_KEEP:]
    except OSError:
        pass
    runs = []
    for line in lines:
        try:
            run = json.loads(line)
        except ValueError:
            continue
        if static is None or bool(run.get('static')) == bool(static):
            runs.append(run)
    return runs


def memory_estimate(paths, ticket):
    """The peak memory a gate is expected to reach, MiB: SHIP_GATE_MEMORY_MB, else the 90th percentile of the measured peaks of recent
    gates of its kind (static or full, and the same gate-run label), else the measured default."""
    if os.environ.get('SHIP_GATE_MEMORY_MB'):
        return float(os.environ['SHIP_GATE_MEMORY_MB'])
    kind = 'static' if ticket.get('static') else 'full'
    # A gate-run's label (capture, install) is a kind of its own: a capture peaks far below a full test gate.
    label = ticket.get('label') or ''
    runs = [run for run in history(paths, ticket.get('static')) if (run.get('label') or '') == label]
    peaks = sorted(run['peakMB'] for run in runs[-PEAK_SAMPLE:] if isinstance(run.get('peakMB'), (int, float)))
    if len(peaks) < 3:
        return DEFAULT_GATE_MB[kind]
    return peaks[min(len(peaks) - 1, int(0.9 * len(peaks)))]


def machine_view(held):
    """One reading of the Mac for an admission decision: available memory (MiB), the load per core and each running gate's process
    tree (MiB), so every waiting gate is judged against the same numbers."""
    table = process_table() if held else {}
    return {'available': available_mb(), 'load': load_per_core(), 'trees': {int(h['pid']): tree_mb(h['pid'], table) for h in held}}


def needs_mb(paths, ticket):
    return float(ticket.get('memoryMB') or memory_estimate(paths, ticket))


def growth_mb(paths, held, view):
    """What the running gates may still take: a gate that started recently has not reached its peak, so the rest is kept for it."""
    return sum(max(0.0, needs_mb(paths, h) - view['trees'].get(int(h['pid']), 0.0)) for h in held)


def room(paths, ticket, held, view=None):
    """None when the Mac has room for this gate beside the gates in `held`, else why not. With none running there is always room."""
    if not held:
        return None
    view = view or machine_view(held)
    growth = growth_mb(paths, held, view)
    need = needs_mb(paths, ticket)
    available = view['available']
    if available is None:
        return f'{len(held)} gate(s) running and the free memory is unknown'
    if available - growth < need + free_floor_mb():
        return (
            f'{len(held)} gate(s) running and {available / 1024:.1f} GiB available, {growth / 1024:.1f} GiB of it kept for the running '
            f'gates to grow; this gate needs {need / 1024:.1f} GiB plus {free_floor_mb() / 1024:.1f} GiB left free'
        )
    load = view['load']
    if load is not None and load >= max_load():
        return f'{len(held)} gate(s) running and the load is {load:.2f} per core, the limit for another gate is {max_load():.2f}'
    return None


def plan(paths, waiting, held, view, now=None):
    """When each gate in `waiting` (queue order) is expected to start, in seconds from now: conservative backfill.

    The queue was strictly first come (sf#231): a large gate at the front that did not fit kept a small one behind it waiting, though
    the small one fitted. This is the rule batch schedulers use for that head-of-line blocking. Slurm's sched/backfill "will start lower
    priority jobs if doing so does not delay the expected start time of any higher priority job" (slurm.schedmd.com/sched_config.html),
    the conservative backfill of Mu'alem and Feitelson (IEEE TPDS 12(6), 2001); Kueue's BestEffortFIFO likewise lets "older Workloads
    that can't be admitted ... not block newer Workloads that fit" (kueue.sigs.k8s.io/docs/concepts/cluster_queue).

    Each gate in turn gets the earliest time at which it fits for its whole expected run: beside the running gates (each frees its
    expected peak, or what it holds if more, at its expected end) and beside the gates planned before it (each holds its expected peak
    from its planned start for its expected run). A later gate is planned around the earlier ones' times, so it can start now only
    where it never takes memory an earlier gate is planned to need: it ends before then, or it fits beside it. Nothing waits behind a
    gate that fits, and an earlier gate is never pushed back. With nothing running a gate always fits; with the free memory unknown it
    fits only then; the load limit holds only now, as the future load is not known.

    The expected ends are guesses (the median of recent runs), not Slurm's hard time limits, so a running gate past its expected end is
    taken to end within OVERDUE_SECONDS: no gate expected to run longer than that starts in front of a gate waiting for its memory."""
    now = time.time() if now is None else now
    floor = free_floor_mb()
    loaded = view['load'] is not None and view['load'] >= max_load()
    base = None if view['available'] is None else view['available'] - growth_mb(paths, held, view)
    running = []
    for h in held:
        left = float(estimate(paths, h)) - (now - float(h.get('since', h.get('at', now))))
        frees = max(needs_mb(paths, h), view['trees'].get(int(h['pid']), 0.0))
        running.append((left if left > 0 else OVERDUE_SECONDS, frees))
    planned, starts = [], []

    def fits(at, need):
        busy = any(end > at for end, _ in running) or any(start <= at < end for start, end, _ in planned)
        if not busy:
            return True
        if base is None or (at == 0 and loaded):
            return False
        pool = base + sum(frees for end, frees in running if end <= at) - sum(mb for start, end, mb in planned if start <= at < end)
        return pool >= need + floor

    for ticket in waiting:
        need, seconds = needs_mb(paths, ticket), max(1.0, float(estimate(paths, ticket)))
        for at in sorted({0.0, *(end for end, _ in running), *(end for _, end, _ in planned)}):
            # Memory only falls where a planned gate starts, so the run fits if it fits at its start and at each of those.
            if all(fits(point, need) for point in [at, *(start for start, _, _ in planned if at < start < at + seconds)]):
                break
        planned.append((at, at + seconds, need))
        starts.append(at)
    return starts


def next_to_start(paths, waiting, held, view):
    """The first gate in `waiting` that the plan starts now, or None: gates that fit start in the order they asked."""
    for ticket, at in zip(waiting, plan(paths, waiting, held, view)):
        if at == 0:
            return ticket
    return None


def estimate(paths, ticket):
    """Seconds a gate is expected to run: its own last run in the same report (gate.json), else the median of recent runs of the same
    kind on this machine, else 15 minutes."""
    if isinstance(ticket.get('estimateSeconds'), (int, float)):
        return ticket['estimateSeconds']
    own = gate_seconds(ticket.get('report'))
    if own:
        return own
    recent = [run['seconds'] for run in history(paths, ticket.get('static'))[-20:] if isinstance(run.get('seconds'), (int, float))]
    return round(statistics.median(recent)) if recent else DEFAULT_ESTIMATE_SECONDS


def snapshot(paths=None):
    """Who holds the gate and who waits, with each waiting gate's place, the gates ahead of it and a guess at its wait."""
    paths = paths or Paths()
    now = time.time()
    held = holders(paths)
    holder_pids = {int(holder['pid']) for holder in held}
    # The earlier deepseek-stack `ship` keeps its ticket while it runs.
    waiting = [ticket for ticket in live_tickets(paths) if int(ticket['pid']) not in holder_pids]
    # A slot whose flock is taken with no holder file belongs to an older `ship` that leaves no trace.
    unknown = [index for index in slot_indexes(paths) if not any(h['slot'] == index for h in held) and not slot_free(paths, index)]
    # Read before the plan, which runs ps and vm_stat: a place is kept for a set window from its stop.
    places = [
        {**place, 'stoppedSeconds': round(now - place['stoppedAt'])}
        for place in remembered_places(paths)
        if int(place.get('pid', 0)) not in {int(t['pid']) for t in waiting}
    ]
    # A slot an older `ship` holds counts as a gate of unknown size, guessed to end in the default time.
    running = held + [{'pid': -1 - index, 'since': now, 'estimateSeconds': DEFAULT_ESTIMATE_SECONDS, 'memoryMB': 1} for index in unknown]
    starts = plan(paths, waiting, running, machine_view(held), now) if waiting else []
    queue = []
    for position, (ticket, wait) in enumerate(zip(waiting, starts), 1):
        queue.append(
            {
                **ticket,
                'position': position,
                'ahead': position - 1,
                'waitedSeconds': round(now - float(ticket['at'])),
                'estimatedWaitSeconds': round(wait),
                # Starts before a gate that asked earlier: it fits where that one does not (backfill, see `plan`).
                'passes': sum(1 for earlier in starts[: position - 1] if earlier > wait),
            }
        )
    return {
        'lock': str(paths.lock),
        'running': len(held) + len(unknown),
        'holders': [{**holder, 'heldSeconds': round(now - float(holder.get('since', holder.get('at', now))))} for holder in held],
        'unknownHolders': unknown,
        'queue': queue,
        'places': places,
    }


def minutes(seconds):
    return f'{round(seconds / 60)} min'


def describe(who):
    """One line naming a gate: repository, PR, head and session when known, else its checkout."""
    parts = [who.get('label') or who.get('repo') or who.get('branch') or who.get('checkout') or 'a gate']
    if who.get('label') and who.get('repo'):
        parts.append(who['repo'])
    if who.get('pr'):
        parts.append(f'PR {who["pr"]}')
    if who.get('head'):
        parts.append(f'head {str(who["head"])[:9]}')
    if who.get('session'):
        parts.append(f'session {who["session"]}')
    parts.append(f'pid {who.get("pid")}')
    return ' '.join(parts[:1]) + (f' ({", ".join(parts[1:])})' if len(parts) > 1 else '')


def status_text(state):
    lines = [f'gate: {state["running"]} running at {state["lock"]}; another starts while the Mac has free memory and CPU for it']
    for holder in state['holders']:
        lines.append(f'  held by {describe(holder)} for {minutes(holder["heldSeconds"])}')
    for index in state['unknownHolders']:
        lines.append(f'  slot {index} held by an older `ship` that writes no holder file')
    if not state['holders'] and not state['unknownHolders']:
        lines.append('  free')
    if not state['queue']:
        lines.append('queue: empty')
    for ticket in state['queue']:
        lines.append(
            f'queue {ticket["position"]}: {describe(ticket)}, waited {minutes(ticket["waitedSeconds"])}, {ticket["ahead"]} ahead, '
            f'about {minutes(ticket["estimatedWaitSeconds"])} to wait'
            + (f'; fits before {ticket["passes"]} gate(s) ahead that wait for more memory' if ticket.get('passes') else '')
        )
    for place in state.get('places', []):
        lines.append(
            f'kept place: {describe(place)}, stopped {minutes(place["stoppedSeconds"])} ago while waiting; a rerun within '
            f'{minutes(place_seconds())} of the stop gets it back'
        )
    return '\n'.join(lines)


def worker_session():
    """The worker session this gate runs for, from its harness (loop/scripts/harness.py), or None outside one."""
    scripts = str(Path(__file__).resolve().parent.parent / 'loop' / 'scripts')
    if scripts not in sys.path:
        sys.path.append(scripts)
    import harness

    return harness.here().session


def checkout_info():
    """What a gate says about itself from its checkout and environment; no network."""
    origin = sh(['git', 'config', '--get', 'remote.origin.url'])
    match = re.search(r'[:/]([^/:]+/[^/]+?)(?:\.git)?/?$', origin)
    return {
        'checkout': os.getcwd(),
        'branch': sh(['git', 'branch', '--show-current']),
        'repo': match.group(1) if match else Path(sh(['git', 'rev-parse', '--show-toplevel']) or os.getcwd()).name,
        'head': sh(['git', 'rev-parse', 'HEAD']),
        'session': worker_session(),
        'pr': os.environ.get('SHIP_PR') or None,
    }


def keep_awake():
    """Keeps the Mac awake while this process lives, in the queue and in the run: a sleeping Mac freezes the gate in the slot."""
    try:
        return subprocess.Popen(
            [os.environ.get('SHIP_CAFFEINATE', 'caffeinate'), '-is', '-w', str(os.getpid())],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return None


def open_slot(paths, index):
    """The slot's lock file, kept open by the gate that holds it for as long as it runs (the flock lives as long as the file)."""
    return paths.slot(index).open('a')


class admission:
    """`with admission(paths):` one gate at a time decides whether it starts and takes its slot, so two waiting gates never both
    count the same free memory. The flock is held for one reading of the Mac, never while a gate waits."""

    def __init__(self, paths):
        self.paths = paths
        self.file = None

    def __enter__(self):
        self.file = self.paths.admit.open('a')
        fcntl.flock(self.file, fcntl.LOCK_EX)
        return self

    def __exit__(self, *_):
        self.file.close()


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


class GateAlreadyRunning(Exception):
    """A gate is already running or queued for this worktree; its pid and what it runs are in the message."""


def worktree_root():
    return sh(['git', 'rev-parse', '--show-toplevel']) or os.getcwd()


class worktree_guard:
    """At most one gate per worktree: a second start in the same checkout (an agent that started its run twice, a retry beside a
    queued run) is refused at once instead of queueing a duplicate. A non-blocking flock in the worktree's git directory, so a dead
    gate frees it with no clean-up; the file says who holds it."""

    def __init__(self, command='', name='ship-gate.running'):
        self.command = command
        self.name = name
        self.file = None

    def __enter__(self):
        git_dir = sh(['git', 'rev-parse', '--absolute-git-dir'])
        folder = Path(git_dir) if git_dir else Path(worktree_root()) / '.git'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / self.name
        self.file = path.open('a+')
        try:
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.file.seek(0)
            holder = {}
            try:
                holder = json.loads(self.file.read() or '{}')
            except ValueError:
                pass
            self.file.close()
            self.file = None
            started = time.strftime('%H:%M', time.localtime(holder['at'])) if holder.get('at') else 'earlier'
            raise GateAlreadyRunning(
                f'a gate is already running for {worktree_root()} (pid {holder.get("pid", "unknown")}, since {started}: '
                f'{holder.get("command", "")[:120]}); wait for it or stop it, never start a second one'
            ) from None
        self.file.seek(0)
        self.file.truncate()
        self.file.write(json.dumps({'pid': os.getpid(), 'at': time.time(), 'command': self.command, 'worktree': worktree_root()}))
        self.file.flush()
        return self

    def __exit__(self, *_):
        if self.file:
            self.file.seek(0)
            self.file.truncate()
            self.file.close()
            self.file = None


def ancestor_pids(pid=None):
    """This process's parent, grandparent and so on, from one `ps` call."""
    out = sh(['ps', '-axo', 'pid=,ppid='])
    parent = {}
    for row in out.splitlines():
        parts = row.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            parent[int(parts[0])] = int(parts[1])
    chain, pid = [], parent.get(pid or os.getpid())
    while pid and pid > 1 and pid not in chain:
        chain.append(pid)
        pid = parent.get(pid)
    return chain


def held_by_ancestor(paths=None):
    """The pid of a gate up this process's ancestry that holds a slot, or None. SHIP_GATE_HELD names it when the holder set it; the
    holder files cover a `ship` that does not (the deepseek-stack copy), so a check started inside a gate never queues behind it."""
    held = os.environ.get('SHIP_GATE_HELD')
    chain = ancestor_pids()
    if held and held.isdigit() and int(held) in chain:
        return int(held)
    holding = {int(h['pid']) for h in holders(paths or Paths(), reap=False)}
    return next((pid for pid in chain if pid in holding), None)


class machine_gate:
    """`with machine_gate(info):` waits for this gate's turn and holds a run slot for the block. `info` adds what the ticket and holder
    file say (repo, pr, head, session, static, report); the checkout fills in the rest."""

    def __init__(self, info=None, paths=None):
        self.paths = paths or Paths()
        self.info = {key: value for key, value in (info or {}).items() if value is not None}
        self.lock = None
        self.slot = None
        self.since = None
        self.awake = None
        # Set when the gate started while memory pressure was critical, after the bounded wait.
        self.ran_under_pressure = None
        # Set by the gate when a step ran past the time limit; the history line says so.
        self.timed_out = False
        # The largest resident memory of this gate's process tree while it held its slot, MiB.
        self.peak_mb = 0.0
        self.waited = None
        self.sampler = None

    def disk_paths(self):
        return [self.paths.lock.parent, os.getcwd()]

    def __enter__(self):
        self.paths.lock.parent.mkdir(parents=True, exist_ok=True)
        require_free_disk(self.disk_paths())
        self.paths.queue.mkdir(exist_ok=True)
        now = time.time()
        self.ticket = {**checkout_info(), **self.info, 'pid': os.getpid(), 'at': now, 'beat': now}
        self.ticket['estimateSeconds'] = estimate(self.paths, self.ticket)
        self.ticket['memoryMB'] = round(memory_estimate(self.paths, self.ticket))
        self.last_beat = now
        self.file = self.paths.ticket(os.getpid())
        self.place = self.claim_place()
        self.file.unlink(missing_ok=True)
        write_atomic(self.file, self.ticket, exclusive=True)
        self.awake = keep_awake()
        try:
            self.wait_for_turn()
            require_free_disk(self.disk_paths())
        except BaseException:
            self.leave()
            raise
        return self

    def claim_place(self):
        """The file that keeps this gate's place if it is stopped while it waits. A place left by an earlier run of the same gate,
        stopped within the window, gives this run its first time. None when another live gate holds the place, or there is no key."""
        key = place_key(self.ticket)
        if not key:
            return None
        self.paths.places.mkdir(exist_ok=True)
        remembered = {place_key(place): place for place in remembered_places(self.paths)}
        file = self.paths.place(key)
        current = read_json(file)
        if isinstance(current, dict) and int(current.get('pid', 0)) != os.getpid() and key not in remembered and alive(current.get('pid')):
            # Another live gate of the same checkout and head waits with this place (the worktree guard usually prevents it).
            return None
        earlier = remembered.get(key)
        if earlier and float(earlier['at']) < self.ticket['at']:
            self.ticket['at'] = float(earlier['at'])
            say(
                f'ship: this gate was stopped while it waited {minutes(time.time() - earlier["stoppedAt"])} ago; it keeps the place it '
                f'first asked for at {time.strftime("%H:%M", time.localtime(self.ticket["at"]))}'
            )
        place = {name: self.ticket.get(name) for name in ('checkout', 'head', 'static', 'label', 'repo', 'pr', 'session', 'branch')}
        write_atomic(file, {**place, 'pid': os.getpid(), 'at': self.ticket['at']})
        return file

    def beat(self):
        """Refreshes the ticket, and writes it again with its first time if it was removed. Touches the place, whose last refresh is
        when the gate was stopped if it never comes back."""
        now = time.time()
        self.last_beat, self.ticket['beat'] = now, now
        write_atomic(self.file, self.ticket)
        if self.place:
            try:
                os.utime(self.place)
            except OSError:
                pass

    def drop_place(self):
        """Removes this gate's place once it has taken a slot: it got its turn, so a later run starts a new place."""
        if self.place:
            place = read_json(self.place)
            if isinstance(place, dict) and int(place.get('pid', 0)) == os.getpid():
                self.place.unlink(missing_ok=True)
            self.place = None

    def holder_record(self):
        record = {key: value for key, value in self.ticket.items() if key != 'beat'}
        return {**record, 'at': self.since, 'since': self.since, 'slot': self.slot}

    def take(self):
        """The first free slot, as (index, open lock file). With no count of slots one is always free; a slot an older `ship` holds
        is skipped like any other held one."""
        index = 0
        while True:
            lock = open_slot(self.paths, index)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return index, lock
            except BlockingIOError:
                lock.close()
                index += 1

    def wait_for_turn(self):
        asked, next_say, memory_waited, said_room = time.monotonic(), 0.0, 0.0, None
        while True:
            frozen = time.time() - self.last_beat > STALE_SECONDS
            self.beat()
            ahead = [t for t in live_tickets(self.paths, skip_stale=frozen) if order(t) < order(self.ticket)]
            if not ahead:
                held = holders(self.paths)
                # Memory pressure is waited out here, before a slot is taken: this gate keeps its place and holds nothing.
                level = memory_level()
                if level >= memory_wait_level():
                    if held:
                        # Never forced in beside running gates: it waits for them to end or the pressure to fall.
                        if said_room != 'pressure':
                            say(f'ship: next in the queue; memory pressure is critical with {len(held)} gate(s) running, so waiting')
                            said_room = 'pressure'
                        time.sleep(memory_poll_seconds())
                        continue
                    if memory_waited < memory_wait_seconds():
                        if not memory_waited:
                            say('ship: next in the queue; memory pressure is critical, so waiting for it to fall before taking the gate')
                        time.sleep(memory_poll_seconds())
                        memory_waited += memory_poll_seconds()
                        continue
                    if not self.ran_under_pressure:
                        say(f'ship: memory pressure is still critical after {minutes(memory_waited)}; running the gate anyway')
                    self.ran_under_pressure = {'level': level, 'waitedSeconds': round(memory_waited)}
                with admission(self.paths):
                    held = holders(self.paths)
                    short = room(self.paths, self.ticket, held)
                    if short is None:
                        self.start(asked)
                        return
                if said_room != short.split(' and ')[0]:
                    say(f'ship: next in the queue; waiting for room: {short}')
                    said_room = short.split(' and ')[0]
            elif memory_level() < memory_wait_level():
                # Backfill: a gate that fits starts past gates ahead that do not, never taking memory they are planned to need.
                with admission(self.paths):
                    held = holders(self.paths)
                    running = {int(h['pid']) for h in held}
                    waiting = [t for t in live_tickets(self.paths, skip_stale=frozen) if int(t['pid']) not in running]
                    if held and (next_to_start(self.paths, waiting, held, machine_view(held)) or {}).get('pid') == os.getpid():
                        say(f'ship: {len(ahead)} gate(s) ahead wait for more memory than is free; this one fits beside them, so it starts')
                        self.start(asked)
                        return
            now = time.monotonic()
            if now >= next_say:
                say(self.position_line(ahead, now - asked))
                next_say = now + say_seconds()
            time.sleep(poll_seconds())

    def start(self, asked):
        """Takes a free slot; called under the admission lock."""
        index, lock = self.take()
        self.slot, self.lock, self.since = index, lock, time.time()
        self.waited = round(time.monotonic() - asked)
        # The holder file is written before the ticket goes, so the next gate deciding counts this one.
        write_atomic(self.paths.holder(index), self.holder_record())
        self.file.unlink(missing_ok=True)
        self.drop_place()
        self.start_sampler()
        if time.monotonic() - asked > 1:
            say(f'ship: took the gate after {minutes(time.monotonic() - asked)} in the queue')

    def start_sampler(self):
        """Samples this gate's process tree while it holds its slot, for the peak the history records."""
        stop = threading.Event()

        def sample():
            while True:
                self.peak_mb = max(self.peak_mb, tree_mb(os.getpid()))
                if stop.wait(sample_seconds()):
                    return

        thread = threading.Thread(target=sample, daemon=True)
        thread.start()
        self.sampler = (stop, thread)

    def stop_sampler(self):
        if self.sampler:
            stop, thread = self.sampler
            stop.set()
            thread.join(timeout=10)
            self.sampler = None

    def position_line(self, ahead, waited):
        state = snapshot(self.paths)
        mine = next((t for t in state['queue'] if int(t['pid']) == os.getpid()), None)
        held = '; '.join(f'held by {describe(h)} for {minutes(h["heldSeconds"])}' for h in state['holders'])
        if state['unknownHolders'] and not held:
            held = 'held by an older `ship` that writes no holder file'
        wait = f', about {minutes(mine["estimatedWaitSeconds"])} to wait' if mine else ''
        return f'ship: queued at position {len(ahead) + 1}, {len(ahead)} ahead; gate {held or "free"}; waited {minutes(waited)}{wait}'

    def leave(self):
        if self.slot is not None:
            self.stop_sampler()
            holder = read_json(self.paths.holder(self.slot))
            if holder and int(holder.get('pid', 0)) == os.getpid():
                self.paths.holder(self.slot).unlink(missing_ok=True)
            self.record_run()
        if hasattr(self, 'file'):
            self.file.unlink(missing_ok=True)
        # A gate stopped while it waited keeps its place for a rerun; the file's time is the stop.
        if getattr(self, 'place', None):
            try:
                os.utime(self.place)
            except OSError:
                pass
        if self.lock:
            self.lock.close()
            self.lock = None
        self.slot = None
        if self.awake:
            self.awake.terminate()
            self.awake = None

    def record_run(self):
        run = {
            'at': self.since,
            'seconds': round(time.time() - self.since),
            'repo': self.ticket.get('repo'),
            'pr': self.ticket.get('pr'),
            'static': bool(self.ticket.get('static')),
            **({'label': self.ticket['label']} if self.ticket.get('label') else {}),
            **({'waitedSeconds': self.waited} if self.waited is not None else {}),
            **({'peakMB': round(self.peak_mb)} if self.peak_mb else {}),
            **({'timedOut': True} if self.timed_out else {}),
        }
        try:
            with open(self.paths.history, 'a') as out:
                out.write(json.dumps(run) + '\n')
            lines = self.paths.history.read_text().splitlines()
            if len(lines) > 2 * HISTORY_KEEP:
                write_lines = '\n'.join(lines[-HISTORY_KEEP:]) + '\n'
                tmp = self.paths.history.with_name(self.paths.history.name + f'.{os.getpid()}.tmp')
                tmp.write_text(write_lines)
                os.replace(tmp, self.paths.history)
        except OSError:
            pass

    def __exit__(self, *_):
        self.leave()
