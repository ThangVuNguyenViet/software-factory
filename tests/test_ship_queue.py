"""The machine's gate queue (libexec/shipgate.py), replayed with real processes under a temporary lock path, never the live one.

The first test reproduces what held hackathon's gates for 89 minutes on 12 Nov 2026: software-factory's bin/ship took the lock with a
blocking flock, so a gate that polls every few seconds lost every hand-over. The rest show the fix: first come, first served; memory
waits outside the slot; dead, crashed and stale gates are reaped; a waiting gate sees its place; a timeout. GateRoom shows that how many
gates run is set by the Mac's free memory and CPU, never by a count (sf#223).
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIP = ROOT / 'bin' / 'ship'
WORKER = ROOT / 'tests' / 'fixtures' / 'ship_queue' / 'gate_worker.py'


class QueueCase(unittest.TestCase):
    """A temporary lock path, fake memory pressure and helpers that start and watch gate processes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.lock = root / 'state' / 'ship-gate.lock'
        self.lock.parent.mkdir()
        self.log = root / 'events.log'
        self.log.touch()
        self.level = root / 'level'
        self.level.write_text('1')
        self.load = root / 'load'
        self.load.write_text('0.5')
        sysctl = root / 'sysctl'
        sysctl.write_text(
            f'#!/bin/sh\ncase "$2" in vm.loadavg) echo "{{ $(cat {self.load}) 0 0 }}" ;; hw.ncpu) echo 1 ;; *) cat {self.level} ;; esac\n'
        )
        sysctl.chmod(0o755)
        # The memory vm_stat reports; none to spare by default, so a gate starts beside a running one only in GateRoom.
        self.free = root / 'free-mb'
        self.free.write_text('0')
        vm_stat = root / 'vm_stat'
        vm_stat.write_text(
            '#!/bin/sh\necho "Mach Virtual Memory Statistics: (page size of 1048576 bytes)"\n'
            f'echo "Pages free:    $(cat {self.free})."\necho "Pages inactive:    0."\n'
        )
        vm_stat.chmod(0o755)
        self.env = {
            **os.environ,
            'SHIP_GATE_LOCK': str(self.lock),
            'SHIP_SYSCTL': str(sysctl),
            'SHIP_VM_STAT': str(vm_stat),
            'SHIP_CAFFEINATE': 'true',
            'SHIP_GATE_POLL_SECONDS': '0.1',
            'SHIP_GATE_SAY_SECONDS': '0.2',
            'SHIP_MEMORY_POLL_SECONDS': '0.1',
            'SHIP_PROGRESS_FILE': str(root / 'progress.log'),
        }
        for key in (
            'SHIP_GATE_MEMORY_MB',
            'SHIP_GATE_FREE_FLOOR_MB',
            'SHIP_GATE_MAX_LOAD',
            'SHIP_GATE_STALE_SECONDS',
            'AO_SESSION_ID',
            'SHIP_PR',
        ):
            self.env.pop(key, None)
        self.procs = []

    def tearDown(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            for stream in (proc.stdout, proc.stderr):
                if stream:
                    stream.close()
        self.tmp.cleanup()

    def start(self, name, hold, mode='new', **env):
        proc = subprocess.Popen(
            [sys.executable, str(WORKER), name, str(self.log), str(hold), mode],
            cwd=self.tmp.name,
            env={**self.env, **env},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.procs.append(proc)
        self.wait_for(f'{name} asked')
        return proc

    def events(self):
        rows = [line.split() for line in self.log.read_text().splitlines()]
        return [(float(at), name, event) for at, name, event in rows]

    def wait_for(self, text, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            if any(f'{name} {event}' == text for _, name, event in self.events()):
                return
            time.sleep(0.02)
        self.fail(f'{text!r} never happened: {self.log.read_text()}')

    def took_order(self):
        return [name for _, name, event in self.events() if event == 'took']

    def finish(self):
        for proc in self.procs:
            proc.wait(timeout=30)
            if proc.returncode != -signal.SIGKILL:
                self.assertEqual(proc.returncode, 0, proc.stderr.read())

    def status(self):
        done = subprocess.run([str(SHIP), 'status', '--json'], check=False, cwd=self.tmp.name, env=self.env, text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def queue_dir(self):
        return self.lock.with_name(self.lock.name + '.queue')

    def holder_file(self):
        return self.lock.with_name(self.lock.name + '.holder')


class GateQueue(QueueCase):
    # The bug, with the code before this change.

    def test_before_the_fix_a_polling_gate_loses_every_hand_over_to_blocking_gates(self):
        # deepseek-stack's gate polls every 0.5 s; software-factory's old gates block in the kernel and win each release.
        # The poller tries every 3 s and each blocking gate holds 1 s, so its tries land while someone holds the lock and only a
        # hand-over (a few ms) would let it in; the kernel hands each release to a gate already asleep in flock.
        self.start('H', 2.5, 'blocking')
        self.wait_for('H took')
        self.start('P', 0.1, 'poll', SHIP_GATE_POLL_SECONDS='3')
        for name in ('B1', 'B2', 'B3'):
            self.start(name, 1.0, 'blocking')
        self.finish()
        # P asked second, yet ran last: with "0 queued ahead" all along, as hackathon's loop-618 gate reported.
        self.assertEqual(self.took_order(), ['H', 'B1', 'B2', 'B3', 'P'])

    def test_before_the_fix_a_gate_held_the_lock_while_it_waited_for_memory(self):
        self.level.write_text('2')
        self.start('A', 0.1, 'blocking', SHIP_MEMORY_WAIT_SECONDS='30')
        time.sleep(0.5)
        state = self.status()
        # Nothing runs, but the slot is taken.
        self.assertEqual(state['unknownHolders'], [0])
        self.level.write_text('1')
        self.finish()

    # The fix.

    def test_gates_run_in_the_order_they_asked_whoever_else_arrives(self):
        self.start('H', 0.6)
        self.wait_for('H took')
        for name in ('P', 'B1', 'B2', 'B3'):
            self.start(name, 0.2)
        self.finish()
        self.assertEqual(self.took_order(), ['H', 'P', 'B1', 'B2', 'B3'])

    def test_a_gate_waiting_on_memory_keeps_its_place_without_holding_the_slot(self):
        """The replay the owner asked for: A then B, A meets critical memory pressure, A still runs first and B second."""
        self.level.write_text('4')
        self.start('A', 0.3)
        self.start('B', 0.3)
        time.sleep(0.6)
        state = self.status()
        # Nobody holds the slot while memory is high: no holder file and the flock is free.
        self.assertEqual(state['holders'], [])
        self.assertEqual(state['unknownHolders'], [])
        self.assertEqual([(t['pr'], t['position']) for t in state['queue']], [('A', 1), ('B', 2)])
        self.assertEqual(self.took_order(), [])
        self.level.write_text('1')
        self.finish()
        self.assertEqual(self.took_order(), ['A', 'B'])
        events = self.events()
        a_left = next(at for at, name, event in events if (name, event) == ('A', 'left'))
        b_took = next(at for at, name, event in events if (name, event) == ('B', 'took'))
        self.assertLessEqual(a_left, b_took)

    def test_a_memory_warning_does_not_hold_a_gate_back(self):
        # Level 2 never clears while swap is full; a gate measured at level 2 ran 500 s with no failure (software-factory-36).
        self.level.write_text('2')
        self.start('A', 0.1)
        self.wait_for('A took', timeout=3)
        self.finish()

    def test_critical_pressure_is_waited_out_for_a_bounded_time_then_the_gate_runs_and_says_so(self):
        self.level.write_text('4')
        proc = self.start('A', 0.1, SHIP_MEMORY_WAIT_SECONDS='0.5')
        self.wait_for('A took', timeout=5)
        self.finish()
        self.assertIn('still critical after 0 min; running the gate anyway', proc.stdout.read())

    def test_the_level_that_waits_is_configurable(self):
        self.level.write_text('2')
        self.start('A', 0.1, SHIP_MEMORY_WAIT_LEVEL='2')
        time.sleep(0.5)
        self.assertEqual(self.took_order(), [])
        self.level.write_text('1')
        self.wait_for('A took', timeout=5)
        self.finish()

    def test_a_crashed_holder_is_reaped_and_the_next_gate_runs(self):
        crashed = self.start('A', 60)
        self.wait_for('A took')
        self.start('B', 0.1)
        self.assertEqual(self.status()['holders'][0]['pr'], 'A')
        crashed.send_signal(signal.SIGKILL)
        crashed.wait()
        self.wait_for('B took', timeout=5)
        self.finish()
        self.assertEqual(self.took_order(), ['A', 'B'])
        # A's holder file named a dead pid; B wrote over it and removed its own on exit.
        self.assertFalse(self.holder_file().exists())

    def test_a_holder_file_of_a_dead_gate_is_removed_by_status(self):
        dead = subprocess.run(
            [sys.executable, '-c', 'import os; print(os.getpid())'], check=False, capture_output=True, text=True
        ).stdout.strip()
        self.holder_file().write_text(json.dumps({'pid': int(dead), 'at': time.time(), 'since': time.time(), 'repo': 'gone'}))
        self.assertEqual(self.status()['holders'], [])
        self.assertFalse(self.holder_file().exists())

    def test_a_ticket_of_a_dead_gate_is_reaped(self):
        dead = int(
            subprocess.run([sys.executable, '-c', 'import os; print(os.getpid())'], check=False, capture_output=True, text=True).stdout
        )
        self.queue_dir().mkdir()
        (self.queue_dir() / f'{dead}.json').write_text(json.dumps({'pid': dead, 'at': time.time() - 100, 'beat': time.time()}))
        self.start('B', 0.1)
        self.wait_for('B took', timeout=5)
        self.finish()
        self.assertFalse((self.queue_dir() / f'{dead}.json').exists())

    def test_a_stale_ticket_of_a_live_but_frozen_process_is_reaped(self):
        # A live pid (this test) whose ticket stopped being refreshed: a frozen gate, or a pid reused by another program.
        self.queue_dir().mkdir()
        frozen = self.queue_dir() / f'{os.getpid()}.json'
        frozen.write_text(json.dumps({'pid': os.getpid(), 'at': time.time() - 100, 'beat': time.time() - 100}))
        self.start('B', 0.1, SHIP_GATE_STALE_SECONDS='5')
        self.wait_for('B took', timeout=5)
        self.finish()
        self.assertFalse(frozen.exists())

    def test_a_fresh_ticket_of_a_live_process_is_not_reaped(self):
        self.queue_dir().mkdir()
        live = self.queue_dir() / f'{os.getpid()}.json'
        live.write_text(json.dumps({'pid': os.getpid(), 'at': time.time() - 1, 'beat': time.time() + 3600}))
        self.start('B', 0.1)
        time.sleep(0.5)
        self.assertEqual(self.took_order(), [])
        live.unlink()
        self.wait_for('B took', timeout=5)
        self.finish()

    def test_a_ticket_of_deepseek_stacks_ship_keeps_its_place(self):
        # Both programs share one queue: a gate of either kind waits for the other's earlier ticket.
        self.start('H', 0.5)
        self.wait_for('H took')
        self.start('P', 0.2, 'poll', SHIP_GATE_POLL_SECONDS='0.1')
        self.start('N', 0.2)
        self.finish()
        self.assertEqual(self.took_order(), ['H', 'P', 'N'])

    def test_a_waiting_gate_prints_its_place_and_status_reports_the_queue(self):
        report = Path(self.tmp.name) / 'report'
        report.mkdir()
        (report / 'gate.json').write_text(json.dumps({'steps': [{'seconds': 300}, {'seconds': 120}]}))
        self.start('A', 60)
        self.wait_for('A took')
        b = self.start('B', 0.1)
        self.start('C', 0.1)
        time.sleep(0.6)
        state = self.status()
        holder = state['holders'][0]
        self.assertEqual((holder['repo'], holder['pr']), ('test/A', 'A'))
        self.assertIn('since', holder)
        self.assertEqual([(t['pr'], t['position'], t['ahead']) for t in state['queue']], [('B', 1, 0), ('C', 2, 1)])
        # The holder is guessed at 15 minutes (no history yet); C waits for the holder and for B.
        self.assertGreater(state['queue'][1]['estimatedWaitSeconds'], state['queue'][0]['estimatedWaitSeconds'])
        text = subprocess.run([str(SHIP), 'status'], check=False, cwd=self.tmp.name, env=self.env, text=True, capture_output=True).stdout
        self.assertIn('held by test/A (PR A', text)
        self.assertIn('queue 2: test/C (PR C', text)
        progress = (Path(self.tmp.name) / 'progress.log').read_text()
        self.assertIn('queued at position 2, 1 ahead; gate held by test/A (PR A', progress)
        for proc in list(self.procs):
            proc.kill()
        b.wait()

    def test_the_wait_is_estimated_from_recent_runs(self):
        history = self.lock.with_name(self.lock.name + '.history.jsonl')
        history.write_text(''.join(json.dumps({'seconds': s, 'static': False}) + '\n' for s in (100, 200, 300)))
        self.start('A', 60)
        self.wait_for('A took')
        self.start('B', 0.1)
        self.start('C', 0.1)
        time.sleep(0.4)
        queue = self.status()['queue']
        # Median of recent runs: 200 s for the holder, then 200 s more for B.
        # Less what the holder already ran, which is a few seconds on a loaded machine.
        self.assertAlmostEqual(queue[0]['estimatedWaitSeconds'], 200, delta=20)
        self.assertAlmostEqual(queue[1]['estimatedWaitSeconds'], 400, delta=20)


class GateRoom(QueueCase):
    """No count of gates (owner, 2026-11-17, sf#223): the gate at the front starts beside running gates while the Mac's free memory,
    less what the running gates may still grow into, holds its expected peak plus the floor, and the load per core is under the limit."""

    def setUp(self):
        super().setUp()
        self.env.update({'SHIP_GATE_MEMORY_MB': '1000', 'SHIP_GATE_FREE_FLOOR_MB': '0', 'SHIP_GATE_SAMPLE_SECONDS': '0.1'})

    def times(self, event):
        return {name: at for at, name, kind in self.events() if kind == event}

    def held(self):
        """Gates started with this hold until release(): a loaded Mac can take longer to start the next gate than any fixed hold."""
        self.release_file = Path(self.tmp.name) / 'release'
        self.env['GATE_RELEASE'] = str(self.release_file)

    def release(self):
        self.release_file.touch()

    def said(self, proc, text):
        """Read the gate's output until it says `text`; the gate prints with flush, so this returns as soon as it decides. A gate that
        took the slot instead never says it: after 60 s the held gates are released, so its output ends and the test fails."""
        timer = threading.Timer(60, self.release)
        timer.start()
        lines = []
        try:
            for line in proc.stdout:
                lines.append(line)
                if text in line:
                    return
        finally:
            timer.cancel()
        self.fail(f'{text!r} never said: {"".join(lines)}')

    def test_a_lone_gate_starts_with_no_memory_to_spare(self):
        self.free.write_text('0')
        self.start('A', 0.1)
        self.wait_for('A took', timeout=5)
        self.finish()

    def test_gates_start_together_while_memory_is_free_in_the_order_they_asked(self):
        self.free.write_text('100000')
        self.held()
        for name in ('A', 'B', 'C', 'D'):
            self.start(name, 0.1)
        self.wait_for('D took')
        self.release()
        self.finish()
        took, left = self.times('took'), self.times('left')
        self.assertLess(max(took.values()), min(left.values()))
        self.assertEqual(self.took_order(), ['A', 'B', 'C', 'D'])

    def test_a_gate_waits_while_memory_is_short_and_starts_when_the_running_gate_ends(self):
        self.free.write_text('1500')
        self.held()
        self.start('A', 0.1)
        self.wait_for('A took')
        b = self.start('B', 0.1)
        self.said(b, 'waiting for room: 1 gate(s) running and 1.5 GiB available')
        self.release()
        self.finish()
        self.assertGreaterEqual(self.times('took')['B'], self.times('left')['A'])

    def test_memory_a_new_gate_may_still_take_is_kept_so_a_burst_does_not_overfill_the_mac(self):
        # 2.5 GiB free fits A and one 1 GiB gate beside it, not two: B is kept what it may grow into, so C waits.
        self.free.write_text('2500')
        self.held()
        self.start('A', 0.1)
        self.wait_for('A took')
        self.start('B', 0.1)
        self.wait_for('B took')
        c = self.start('C', 0.1)
        self.said(c, 'waiting for room: 2 gate(s) running')
        self.release()
        self.finish()
        took, left = self.times('took'), self.times('left')
        self.assertLess(took['B'], left['A'])
        self.assertGreaterEqual(took['C'], min(left['A'], left['B']))

    def test_a_gate_waits_while_the_cpu_is_loaded(self):
        self.free.write_text('100000')
        self.load.write_text('3.0')
        self.held()
        self.start('A', 0.1)
        self.wait_for('A took')
        b = self.start('B', 0.1)
        self.said(b, 'the load is 3.00 per core')
        self.release()
        self.finish()
        self.assertGreaterEqual(self.times('took')['B'], self.times('left')['A'])

    def test_critical_pressure_never_forces_a_gate_in_beside_a_running_one(self):
        self.free.write_text('100000')
        self.held()
        self.start('A', 0.1)
        self.wait_for('A took')
        self.level.write_text('4')
        # The bounded wait ends long before A does; with A running, B still waits for it.
        b = self.start('B', 0.1, SHIP_MEMORY_WAIT_SECONDS='0.2')
        self.said(b, 'memory pressure is critical with 1 gate(s) running')
        self.release()
        self.finish()
        self.assertGreaterEqual(self.times('took')['B'], self.times('left')['A'])

    def test_the_history_records_each_gates_wait_and_peak_memory_and_the_estimate_follows_it(self):
        self.free.write_text('0')
        self.start('A', 0.5)
        self.wait_for('A took')
        self.start('B', 0.3)
        self.finish()
        runs = [json.loads(line) for line in self.lock.with_name(self.lock.name + '.history.jsonl').read_text().splitlines()]
        self.assertEqual(len(runs), 2)
        self.assertTrue(all(run['peakMB'] > 0 for run in runs), runs)
        self.assertIn('waitedSeconds', runs[1])
        sys.path.insert(0, str(ROOT / 'libexec'))
        import shipgate

        paths = shipgate.Paths(self.lock)
        with open(paths.history, 'a') as out:
            out.writelines(json.dumps({'seconds': 10, 'static': False, 'peakMB': peak}) + '\n' for peak in (900, 1200, 4000))
        os.environ.pop('SHIP_GATE_MEMORY_MB', None)
        # The 90th percentile of the measured peaks of its kind.
        self.assertEqual(shipgate.memory_estimate(paths, {'static': False}), 4000)
        self.assertEqual(shipgate.memory_estimate(paths, {'static': True}), shipgate.DEFAULT_GATE_MB['static'])
        # A capture's peaks set the capture's estimate, apart from the full gates'.
        with open(paths.history, 'a') as out:
            out.writelines(json.dumps({'seconds': 10, 'static': False, 'label': 'capture', 'peakMB': p}) + '\n' for p in (1300, 1500, 1400))
        self.assertEqual(shipgate.memory_estimate(paths, {'static': False, 'label': 'capture'}), 1500)
        self.assertEqual(shipgate.memory_estimate(paths, {'static': False}), 4000)

    def test_status_counts_the_running_gates_with_no_slot_count(self):
        self.free.write_text('100000')
        self.held()
        self.start('A', 0.1)
        self.start('B', 0.1)
        self.wait_for('B took')
        state = self.status()
        self.release()
        self.assertEqual(state['running'], 2)
        self.assertNotIn('maxConcurrency', state)
        self.assertEqual(sorted(h['slot'] for h in state['holders']), [0, 1])
        self.finish()


class Backfill(unittest.TestCase):
    """sf#231: a gate that fits starts past gates ahead that do not, and never takes memory a gate ahead is planned to need (the plan in
    libexec/shipgate.py, conservative backfill as in Slurm's sched/backfill). Pure: the Mac's readings are given, nothing runs."""

    def setUp(self):
        sys.path.insert(0, str(ROOT / 'libexec'))
        import shipgate

        self.shipgate = shipgate
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = shipgate.Paths(Path(self.tmp.name) / 'ship-gate.lock')
        env = {key: value for key, value in os.environ.items() if not key.startswith('SHIP_GATE_')}
        self.env = unittest.mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.now = 1_000_000.0

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def gate(self, pid, mb, seconds, ran=None, **extra):
        found = {'pid': pid, 'at': self.now - 60, 'memoryMB': mb, 'estimateSeconds': seconds, **extra}
        if ran is not None:
            found['since'] = self.now - ran
        return found

    def plan(self, waiting, held, view):
        return self.shipgate.plan(self.paths, waiting, held, view, self.now)

    def test_issue_231_the_small_gate_starts_past_two_full_gates_that_do_not_fit(self):
        # 18 Nov 2026 01:08: one hackathon full gate running, two more waiting at the front (4.6 GB each), a 1.8 GB gate third.
        running = [self.gate(1, 4600, 900, ran=300)]
        view = {'available': 5530, 'load': 0.5, 'trees': {1: 4600 - 1843}}
        full_a, full_b, small = self.gate(2, 4600, 900), self.gate(3, 4600, 900), self.gate(4, 1800, 600)
        self.assertEqual(
            self.shipgate.room(self.paths, full_a, running, view),
            '1 gate(s) running and 5.4 GiB available, 1.8 GiB of it kept for the running gates to grow; this gate needs 4.5 GiB plus '
            '1.0 GiB left free',
        )
        self.assertIsNone(self.shipgate.room(self.paths, small, running, view))
        # The first full gate starts when the running one ends (600 s), the second after it; the small one now, beside both plans.
        self.assertEqual(self.plan([full_a, full_b, small], running, view), [600, 1500, 0])
        self.assertIs(self.shipgate.next_to_start(self.paths, [full_a, full_b, small], running, view), small)

    def test_a_gate_ahead_that_fits_goes_first(self):
        running = [self.gate(1, 1000, 900, ran=0)]
        view = {'available': 100_000, 'load': 0.5, 'trees': {1: 1000}}
        first, second = self.gate(2, 4600, 900), self.gate(3, 1000, 900)
        self.assertEqual(self.plan([first, second], running, view), [0, 0])
        self.assertIs(self.shipgate.next_to_start(self.paths, [first, second], running, view), first)

    def test_a_gate_that_would_take_memory_planned_for_a_gate_ahead_starts_only_if_it_ends_first(self):
        # 4 GiB free beside a 3 GiB gate that ends in 100 s; the 5 GiB gate at the front is planned for then and leaves 2 GiB.
        running = [self.gate(1, 3000, 900, ran=800)]
        view = {'available': 4000, 'load': 0.5, 'trees': {1: 3000}}
        front = self.gate(2, 5000, 900)
        # 1.5 GiB plus the 1 GiB floor fits now, not beside the front gate: it may start only if it ends before 100 s.
        self.assertEqual(self.plan([front, self.gate(3, 1500, 50)], running, view), [100, 0])
        self.assertEqual(self.plan([front, self.gate(3, 1500, 300)], running, view), [100, 1000])

    def test_a_running_gate_past_its_expected_end_holds_back_any_long_gate(self):
        # The running gate's guess (900 s) ran out 100 s ago: it is taken to end within a minute, so only a shorter gate goes first.
        running = [self.gate(1, 3000, 900, ran=1000)]
        view = {'available': 4000, 'load': 0.5, 'trees': {1: 3000}}
        front = self.gate(2, 5000, 900)
        overdue = self.shipgate.OVERDUE_SECONDS
        self.assertEqual(self.plan([front, self.gate(3, 1500, overdue - 10)], running, view), [overdue, 0])
        self.assertNotEqual(self.plan([front, self.gate(3, 1500, overdue + 10)], running, view)[1], 0)

    def test_with_the_free_memory_unknown_or_the_cpu_loaded_nothing_starts_beside_a_running_gate(self):
        running = [self.gate(1, 1000, 900, ran=0)]
        small = self.gate(2, 100, 10)
        self.assertEqual(self.plan([small], running, {'available': None, 'load': 0.5, 'trees': {1: 1000}}), [900])
        self.assertEqual(self.plan([small], running, {'available': 100_000, 'load': 9.0, 'trees': {1: 1000}}), [900])
        self.assertEqual(self.plan([small], [], {'available': None, 'load': 9.0, 'trees': {}}), [0])

    def test_status_names_a_gate_that_fits_before_the_gates_ahead(self):
        state = {'running': 1, 'lock': 'L', 'holders': [], 'unknownHolders': [], 'places': []}
        state['queue'] = [
            {'pid': 2, 'pr': 'F1', 'position': 1, 'ahead': 0, 'waitedSeconds': 60, 'estimatedWaitSeconds': 600, 'passes': 0},
            {'pid': 4, 'pr': 'S', 'position': 2, 'ahead': 1, 'waitedSeconds': 60, 'estimatedWaitSeconds': 0, 'passes': 1},
        ]
        text = self.shipgate.status_text(state)
        self.assertIn('queue 2: a gate (PR S, pid 4), waited 1 min, 1 ahead, about 0 min to wait; fits before 1 gate(s) ahead', text)
        self.assertNotIn('fits before', text.splitlines()[2])


class BackfillQueue(QueueCase):
    """The same with real gate processes under a temporary lock: gates that asked later start first only where they fit."""

    def setUp(self):
        super().setUp()
        self.env.update({'SHIP_GATE_FREE_FLOOR_MB': '1024', 'SHIP_GATE_SAMPLE_SECONDS': '0.1'})

    times, held, release, said = GateRoom.times, GateRoom.held, GateRoom.release, GateRoom.said

    def test_issue_231_a_small_gate_starts_while_two_full_gates_wait_and_they_keep_their_places(self):
        # A full gate takes nearly all of its 4.6 GB later, so 8.3 GB free leaves 3.6 GB: under a full gate's 5.6, over the small's 2.8.
        self.free.write_text('8280')
        self.held()
        self.start('A', 0.1, SHIP_GATE_MEMORY_MB='4600')
        self.wait_for('A took')
        self.start('F1', 0.1, SHIP_GATE_MEMORY_MB='4600')
        self.start('F2', 0.1, SHIP_GATE_MEMORY_MB='4600')
        small = self.start('S', 0.1, SHIP_GATE_MEMORY_MB='1800')
        self.said(small, 'this one fits beside them, so it starts')
        self.wait_for('S took')
        queue = self.status()['queue']
        self.assertEqual([t['pr'] for t in queue], ['F1', 'F2'])
        self.release()
        self.finish()
        self.assertEqual(self.took_order(), ['A', 'S', 'F1', 'F2'])
        self.assertGreaterEqual(self.times('took')['F1'], self.times('left')['A'])

    def test_the_gate_ahead_is_never_starved_by_smaller_gates_that_keep_arriving(self):
        # 6 GB free beside a 3 GB gate: a 1.5 GB gate fits now but not beside the 5 GB gate planned for when the first ends.
        self.free.write_text('6000')
        self.held()
        self.start('A', 0.1, SHIP_GATE_MEMORY_MB='3000')
        self.wait_for('A took')
        self.start('B', 0.1, SHIP_GATE_MEMORY_MB='5000')
        self.start('S1', 0.1, SHIP_GATE_MEMORY_MB='1500')
        self.start('S2', 0.1, SHIP_GATE_MEMORY_MB='1500')
        time.sleep(1.0)
        self.assertEqual(self.took_order(), ['A'])
        self.release()
        self.start('S3', 0.1, SHIP_GATE_MEMORY_MB='1500')
        self.finish()
        self.assertEqual(self.took_order(), ['A', 'B', 'S1', 'S2', 'S3'])


class RerunKeepsItsPlace(QueueCase):
    """A gate stopped while it waits in the queue and run again gets its old place back (hackathon-104 and hackathon-144, 12 Nov 2026:
    each was stopped by SIGTERM after waiting, and the rerun joined the end of the queue)."""

    def stop(self, proc):
        """SIGTERM to a gate once it waits in the queue, as an agent's harness stops it."""
        end = time.time() + 10
        while not (self.queue_dir() / f'{proc.pid}.json').exists() and time.time() < end:
            time.sleep(0.02)
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=10)
        self.assertEqual(proc.returncode, 128 + signal.SIGTERM, proc.stderr.read())
        self.procs.remove(proc)
        for stream in (proc.stdout, proc.stderr):
            stream.close()

    def places_dir(self):
        return self.lock.with_name(self.lock.name + '.places')

    def window(self, seconds):
        self.env['SHIP_GATE_PLACE_SECONDS'] = str(seconds)

    def queued(self, count, timeout=10):
        """The waiting gates' PRs once `count` of them have written their tickets."""
        end = time.time() + timeout
        while time.time() < end:
            queue = [t['pr'] for t in self.status()['queue']]
            if len(queue) >= count:
                return queue
            time.sleep(0.05)
        self.fail(f'fewer than {count} gates queued: {queue}')

    def test_a_rerun_from_the_same_worktree_and_head_gets_its_old_place(self):
        self.start('H', 2.0, GATE_HEAD='h')
        self.wait_for('H took')
        a = self.start('A', 0.1, GATE_HEAD='a')
        self.start('B', 0.1, GATE_HEAD='b')
        self.stop(a)
        rerun = self.start('A', 0.1, GATE_HEAD='a')
        self.assertEqual(self.queued(2), ['A', 'B'])
        self.finish()
        # Before: H, B, A; the rerun joined behind B, who first asked after it.
        self.assertEqual(self.took_order(), ['H', 'A', 'B'])
        self.assertIn('it keeps the place it first asked for', rerun.stdout.read())
        # The place is given up once the gate has its turn.
        self.assertEqual(list(self.places_dir().glob('*.json')), [])

    def test_a_rerun_after_the_window_joins_the_back(self):
        self.window(0.5)
        self.start('H', 2.5, GATE_HEAD='h')
        self.wait_for('H took')
        a = self.start('A', 0.1, GATE_HEAD='a')
        self.start('B', 0.1, GATE_HEAD='b')
        self.stop(a)
        self.assertEqual([p['pr'] for p in self.status()['places']], ['A'])
        time.sleep(0.8)
        self.start('A', 0.1, GATE_HEAD='a')
        self.finish()
        self.assertEqual(self.took_order(), ['H', 'B', 'A'])

    def test_a_rerun_for_a_different_head_joins_the_back(self):
        self.start('H', 2.0, GATE_HEAD='h')
        self.wait_for('H took')
        a = self.start('A', 0.1, GATE_HEAD='a')
        self.start('B', 0.1, GATE_HEAD='b')
        self.stop(a)
        self.start('A', 0.1, GATE_HEAD='a2')
        self.finish()
        self.assertEqual(self.took_order(), ['H', 'B', 'A'])
        # The place of head a is still kept for a rerun of that head.
        self.assertEqual([(p['pr'], p['head']) for p in self.status()['places']], [('A', 'a')])

    def test_a_place_whose_gate_never_comes_back_blocks_nobody(self):
        self.window(2)
        self.start('H', 1.0, GATE_HEAD='h')
        self.wait_for('H took')
        a = self.start('A', 0.1, GATE_HEAD='a')
        self.start('B', 0.1, GATE_HEAD='b')
        self.stop(a)
        # B runs as soon as H leaves, while A's place is still kept.
        self.wait_for('B took', timeout=5)
        took = {name: at for at, name, event in self.events() if event == 'took'}
        left = {name: at for at, name, event in self.events() if event == 'left'}
        self.assertLess(took['B'] - left['H'], 1.0)
        self.assertEqual([p['pr'] for p in self.status()['places']], ['A'])
        self.finish()
        # Past the window the place is removed.
        time.sleep(2.2)
        self.assertEqual(self.status()['places'], [])
        self.assertEqual(list(self.places_dir().glob('*.json')), [])

    def test_a_kept_place_never_takes_the_running_gates_slot(self):
        self.start('X', 1.0, GATE_HEAD='x')
        self.wait_for('X took')
        a = self.start('A', 0.1, GATE_HEAD='a')
        self.stop(a)
        self.start('B', 2.0, GATE_HEAD='b')
        self.wait_for('B took', timeout=5)
        self.start('C', 0.1, GATE_HEAD='c')
        # A asked before B, but B holds the slot now; the rerun waits for B and goes ahead of C.
        self.start('A', 0.1, GATE_HEAD='a')
        self.assertEqual(self.queued(2), ['A', 'C'])
        self.assertEqual([h['pr'] for h in self.status()['holders']], ['B'])
        self.finish()
        self.assertEqual(self.took_order(), ['X', 'B', 'A', 'C'])
        took = {name: at for at, name, event in self.events() if event == 'took'}
        left = {name: at for at, name, event in self.events() if event == 'left'}
        self.assertGreaterEqual(took['A'], left['B'])


class GateTimeout(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo, self.report = root / 'repo', root / 'report'
        self.repo.mkdir()
        self.lock = root / 'gate.lock'
        self.env = {
            **os.environ,
            'SHIP_GATE_LOCK': str(self.lock),
            'SHIP_SYSCTL': 'false',
            'SHIP_CAFFEINATE': 'true',
            'SHIP_MEMORY_POLL_SECONDS': '0.1',
            'SHIP_GATE_TIMEOUT_SECONDS': '1',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        for args in (('init', '-q', '-b', 'main'), ('commit', '-q', '--allow-empty', '-m', 'base'), ('switch', '-qc', 'work')):
            subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True)
        (self.repo / 'a.py').write_text('a = 1\n')
        (self.repo / 'ship.json').write_text(
            json.dumps({'steps': [{'name': 'hangs', 'run': 'trap "" TERM; sleep 30'}, {'name': 'after', 'run': 'true'}]})
        )
        subprocess.run(['git', 'add', '.'], cwd=self.repo, check=True)
        subprocess.run(['git', 'commit', '-qm', 'work'], cwd=self.repo, env=self.env, check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_hung_gate_is_ended_and_frees_the_slot(self):
        started = time.time()
        done = subprocess.run(
            [str(SHIP), 'gate', '--report', str(self.report), '--base', 'main', '--pr', '7'],
            check=False,
            cwd=self.repo,
            env=self.env,
            text=True,
            capture_output=True,
        )
        self.assertLess(time.time() - started, 15)
        self.assertEqual(done.returncode, 124, done.stdout + done.stderr)
        steps = json.loads((self.report / 'gate.json').read_text())['steps']
        self.assertTrue(steps[0]['timedOut'])
        self.assertTrue(steps[1]['skipped'])
        self.assertIn('time limit', done.stdout)
        self.assertFalse(self.lock.with_name(self.lock.name + '.holder').exists())
        self.assertEqual(list(self.lock.with_name(self.lock.name + '.queue').glob('*.json')), [])
        history = self.lock.with_name(self.lock.name + '.history.jsonl').read_text().splitlines()
        self.assertEqual(json.loads(history[-1])['pr'], '7')

    def test_a_markdown_only_change_never_waits_in_the_queue(self):
        # A review page or document change skips the suite, so it must not queue behind a gate that holds the slot.
        self.env['SHIP_GATE_TIMEOUT_SECONDS'] = '60'
        (self.repo / 'notes.md').write_text('# Notes\n')
        subprocess.run(['git', 'rm', '-q', 'a.py', 'ship.json'], cwd=self.repo, check=True)
        subprocess.run(['git', 'add', '.'], cwd=self.repo, check=True)
        subprocess.run(['git', 'reset', '-q', '--soft', 'HEAD~1'], cwd=self.repo, check=True)
        subprocess.run(['git', 'commit', '-qm', 'notes only'], cwd=self.repo, env=self.env, check=True)
        holder = subprocess.Popen(
            [sys.executable, str(WORKER), 'H', str(Path(self.tmp.name) / 'events.log'), '30'], env=self.env, cwd=self.tmp.name
        )
        try:
            while not self.lock.with_name(self.lock.name + '.holder').exists():
                time.sleep(0.05)
            started = time.time()
            done = subprocess.run(
                [str(SHIP), 'gate', '--report', str(self.report), '--base', 'main'],
                check=False,
                cwd=self.repo,
                env=self.env,
                text=True,
                capture_output=True,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn('only Markdown changed', done.stdout)
            self.assertLess(time.time() - started, 10)
        finally:
            holder.kill()
            holder.wait()

    def test_a_gate_that_ran_under_critical_pressure_says_so_in_gate_json(self):
        level = Path(self.tmp.name) / 'level'
        level.write_text('4')
        sysctl = Path(self.tmp.name) / 'sysctl'
        sysctl.write_text(f'#!/bin/sh\ncat {level}\n')
        sysctl.chmod(0o755)
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': 'quick', 'run': f'echo 1 > {level}'}]}))
        subprocess.run(['git', 'commit', '-qam', 'quick'], cwd=self.repo, env=self.env, check=True)
        env = {**self.env, 'SHIP_SYSCTL': str(sysctl), 'SHIP_MEMORY_WAIT_SECONDS': '0.3', 'SHIP_GATE_TIMEOUT_SECONDS': '300'}
        done = subprocess.run(
            [str(SHIP), 'gate', '--report', str(self.report), '--base', 'main'],
            check=False,
            cwd=self.repo,
            env=env,
            text=True,
            capture_output=True,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = json.loads((self.report / 'gate.json').read_text())
        self.assertEqual(result['ranUnderMemoryPressure']['level'], 4)
        self.assertIn('running the gate anyway', done.stdout)

    def test_ship_json_sets_the_time_limit_in_minutes(self):
        env = {k: v for k, v in self.env.items() if k != 'SHIP_GATE_TIMEOUT_SECONDS'}
        code = (
            'import importlib.machinery as m, importlib.util as u; loader = m.SourceFileLoader("s", "bin/ship"); '
            's = u.module_from_spec(u.spec_from_loader("s", loader)); loader.exec_module(s); '
            'print(s.gate_timeout({"timeoutMinutes": 2}), s.gate_timeout({}))'
        )
        out = subprocess.run([sys.executable, '-c', code], check=False, cwd=ROOT, env=env, text=True, capture_output=True)
        self.assertEqual(out.stdout.split(), ['120.0', '3600.0'], out.stderr)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie still answers kill(0); ps shows its state as Z.
    state = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], check=False, text=True, capture_output=True).stdout.strip()
    return bool(state) and not state.startswith('Z')


class GateTimeLimit(unittest.TestCase):
    """One test per rule of the gate's time limit (ship-fixes fix 4). software-factory PR 118 held the slot for 22,301 s against a
    3,600 s limit: the Mac slept 21,999 s of it with the lid closed, and macOS's monotonic clock, the only one the deadline read,
    stops while the Mac sleeps."""

    LIMIT = 2

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo, self.report = self.root / 'repo', self.root / 'report'
        self.repo.mkdir()
        self.lock = self.root / 'gate.lock'
        self.env = {
            **os.environ,
            'SHIP_GATE_LOCK': str(self.lock),
            'SHIP_SYSCTL': 'false',
            'SHIP_CAFFEINATE': 'true',
            'SHIP_MEMORY_POLL_SECONDS': '0.1',
            'SHIP_GATE_TIMEOUT_SECONDS': str(self.LIMIT),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        for args in (('init', '-q', '-b', 'main'), ('commit', '-q', '--allow-empty', '-m', 'base'), ('switch', '-qc', 'work')):
            subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True)
        (self.repo / 'a.py').write_text('a = 1\n')
        self.pids = []

    def tearDown(self):
        for pid in self.pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.tmp.cleanup()

    def steps(self, *steps):
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': name, 'run': run} for name, run in steps]}))
        subprocess.run(['git', 'add', '.'], cwd=self.repo, check=True)
        subprocess.run(['git', 'commit', '-qm', 'work'], cwd=self.repo, env=self.env, check=True)

    def gate(self, env=None):
        started = time.time()
        done = subprocess.run(
            [str(SHIP), 'gate', '--report', str(self.report), '--base', 'main', '--pr', '7'],
            check=False,
            cwd=self.repo,
            env=env or self.env,
            text=True,
            capture_output=True,
        )
        return done, time.time() - started

    def history(self):
        return [json.loads(line) for line in self.lock.with_name(self.lock.name + '.history.jsonl').read_text().splitlines()]

    def test_a_step_that_sleeps_past_the_limit_is_stopped_and_frees_the_slot_within_seconds(self):
        pid_file = self.root / 'step.pid'
        self.steps(('sleeps', f'echo $$ > {pid_file}; trap "" TERM; sleep 60'))
        done, took = self.gate()
        self.assertEqual(done.returncode, 124, done.stdout + done.stderr)
        self.assertLess(took, self.LIMIT + 3)
        self.assertFalse(alive(int(pid_file.read_text())))
        self.assertFalse(self.lock.with_name(self.lock.name + '.holder').exists())
        self.assertLessEqual(self.history()[-1]['seconds'], self.LIMIT + 3)

    def test_a_grandchild_in_a_new_session_is_still_stopped(self):
        # start_new_session leaves the step's process group, so ending the group alone missed it; its parent exits, so it is not in
        # the step's tree either. It is a Python process, like the test runners and servers a step starts: macOS hides the
        # environment of its own binaries (/bin/sleep) from ps.
        pid_file = self.root / 'grandchild.pid'
        escape = (
            f'{sys.executable} -c "import subprocess, sys; '
            f"p = subprocess.Popen([sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            f"time.sleep(60)'], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
            f"open('{pid_file}', 'w').write(str(p.pid))\"; sleep 60"
        )
        self.steps(('escapes', escape))
        done, took = self.gate()
        self.assertEqual(done.returncode, 124, done.stdout + done.stderr)
        grandchild = int(pid_file.read_text())
        self.pids.append(grandchild)
        self.assertLess(took, self.LIMIT + 5)
        self.assertFalse(alive(grandchild), 'the grandchild in its own session outlived the gate')

    def test_the_slot_is_bounded_by_the_wall_clock_when_the_monotonic_clock_stops_in_sleep(self):
        # A Mac asleep: once the step has started, the wall clock is an hour ahead while time.monotonic() has not moved.
        # sitecustomize makes bin/ship see that.
        hooks, slept = self.root / 'hooks', self.root / 'slept'
        hooks.mkdir()
        (hooks / 'sitecustomize.py').write_text(
            f'import os, time\n_wall = time.time\ntime.time = lambda: _wall() + (3600 if os.path.exists({str(slept)!r}) else 0)\n'
        )
        env = {**self.env, 'PYTHONPATH': str(hooks), 'SHIP_GATE_TIMEOUT_SECONDS': '600'}
        self.steps(('tests', f'touch {slept}; sleep 60'), ('after', 'true'))
        done, took = self.gate(env)
        self.assertEqual(done.returncode, 124, done.stdout + done.stderr)
        self.assertLess(took, 10, 'the gate kept the slot after the wall clock passed its limit')
        steps = json.loads((self.report / 'gate.json').read_text())['steps']
        self.assertTrue(steps[0]['timedOut'])
        self.assertTrue(steps[1]['skipped'])

    def test_gate_json_and_the_history_mark_a_run_that_timed_out(self):
        self.steps(('sleeps', 'sleep 60'))
        done, _ = self.gate()
        self.assertEqual(done.returncode, 124, done.stdout + done.stderr)
        self.assertTrue(json.loads((self.report / 'gate.json').read_text()).get('timedOut'))
        self.assertTrue(self.history()[-1].get('timedOut'))
        self.assertEqual(self.history()[-1]['pr'], '7')


if __name__ == '__main__':
    unittest.main()
