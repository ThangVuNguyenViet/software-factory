"""One gate for the queue tests: `gate_worker.py NAME LOG HOLD_SECONDS [new|blocking|poll]`.

new       libexec/shipgate.py's machine_gate (the fix)
blocking  the gate of software-factory bin/ship before the fix (main b6ce2c7): a blocking flock, no queue file, no holder file, and the
          memory wait inside the lock
poll      the gate of deepseek-stack's ship: a queue file and a holder file, then a non-blocking flock every SHIP_GATE_POLL_SECONDS

GATE_HEAD gives a `new` gate a head (the temporary directory is not a checkout), so a rerun can claim its kept place.
GATE_RELEASE names a file: after HOLD_SECONDS the gate also holds until that file exists, so a test can keep gates running together for
as long as a loaded Mac takes to start the others.

Appends `NAME asked`, `NAME took` and `NAME left`, each with the time, to LOG. Everything is under SHIP_GATE_LOCK, a temporary path.
"""

import fcntl
import json
import os
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'libexec'))
import shipgate

name, log, hold = sys.argv[1], Path(sys.argv[2]), float(sys.argv[3])
mode = sys.argv[4] if len(sys.argv) > 4 else 'new'
lock_path = Path(os.environ['SHIP_GATE_LOCK'])


def note(event):
    with log.open('a') as out:
        out.write(f'{time.time():.4f} {name} {event}\n')


class blocking_gate:
    """bin/ship's machine_gate at b6ce2c7, unchanged but for the memory wait's timing."""

    def __enter__(self):
        self.lock = open(lock_path, 'w')
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fcntl.flock(self.lock, fcntl.LOCK_EX)
        waited = 0
        while shipgate.memory_level() >= 2 and waited < shipgate.memory_wait_seconds():
            time.sleep(shipgate.memory_poll_seconds())
            waited += shipgate.memory_poll_seconds()

    def __exit__(self, *_):
        self.lock.close()


class poll_gate:
    """deepseek-stack scripts/ship's machine_gate: a queue file, a holder file and a non-blocking flock every poll."""

    def __enter__(self):
        queue = lock_path.with_name(lock_path.name + '.queue')
        queue.mkdir(exist_ok=True)
        self.holder = lock_path.with_name(lock_path.name + '.holder')
        self.me = {'pid': os.getpid(), 'checkout': os.getcwd(), 'branch': name, 'at': time.time()}
        self.entry = queue / f'{os.getpid()}.json'
        self.entry.write_text(json.dumps(self.me))
        self.lock = open(lock_path, 'w')
        while True:
            ahead = []
            for entry in queue.glob('*.json'):
                other = shipgate.read_json(entry)
                if not other or not shipgate.alive(other['pid']):
                    continue
                if (other['at'], other['pid']) < (self.me['at'], self.me['pid']):
                    ahead.append(other)
            if not ahead:
                try:
                    fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.holder.write_text(json.dumps({**self.me, 'at': time.time()}))
                    return
                except BlockingIOError:
                    pass
            time.sleep(shipgate.poll_seconds())

    def __exit__(self, *_):
        self.holder.unlink(missing_ok=True)
        self.entry.unlink(missing_ok=True)
        self.lock.close()


gate = {
    'new': lambda: shipgate.machine_gate({'repo': f'test/{name}', 'pr': name, 'head': os.environ.get('GATE_HEAD')}),
    'blocking': blocking_gate,
    'poll': poll_gate,
}[mode]
# Like bin/ship and gate-run: SIGTERM ends the gate through its clean-up, so its ticket goes.
signal.signal(signal.SIGTERM, lambda number, _frame: sys.exit(128 + number))
note('asked')
with gate():
    note('took')
    time.sleep(hold)
    release = os.environ.get('GATE_RELEASE')
    while release and not Path(release).exists():
        time.sleep(0.02)
    note('left')
