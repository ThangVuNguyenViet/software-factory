"""bin/ship gate-run, the one wrapper every gate entry point calls, and bin/ship gate-census, which finds gates that skipped it.

12 Nov 2026: ten hackathon ship runs were alive in five worktrees, two per worktree, and an ao-patch vitest ran with no gate at all.
These replay that with real processes under a temporary lock path (SHIP_GATE_LOCK), never the machine's own gate.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATE_RUN = ROOT / 'libexec' / 'gate-run'
CENSUS = ROOT / 'libexec' / 'gate-census'
SHIP = ROOT / 'bin' / 'ship'


class GateRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.lock = root / 'state' / 'ship-gate.lock'
        self.lock.parent.mkdir()
        self.log = root / 'events.log'
        self.log.touch()
        self.env = {
            **os.environ,
            'SHIP_GATE_LOCK': str(self.lock),
            # These tests stop a gate by stopping its caller; that a session's gate-run outlives its caller is tests/test_ship_detach.py.
            'SHIP_DETACH': '0',
            'SHIP_SYSCTL': 'false',
            # No memory to spare beside a running gate (sf#223 admits by free memory), so gates here run one after the other.
            'SHIP_VM_STAT': 'true',
            'SHIP_CAFFEINATE': 'true',
            'SHIP_GATE_POLL_SECONDS': '0.1',
            'SHIP_GATE_SAY_SECONDS': '0.2',
            'SHIP_PROGRESS_FILE': str(root / 'progress.log'),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        for key in ('SHIP_GATE_HELD', 'SHIP_GATE_MEMORY_MB', 'AO_SESSION_ID', 'SHIP_PR'):
            self.env.pop(key, None)
        self.trees = {name: self.worktree(name) for name in ('one', 'two')}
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

    def worktree(self, name):
        path = Path(self.tmp.name) / name
        path.mkdir()
        for args in (('init', '-q', '-b', 'main'), ('commit', '-q', '--allow-empty', '-m', 'base')):
            subprocess.run(['git', *args], cwd=path, env=self.env, check=True)
        return path

    def step(self, name, hold):
        """A shell command that logs when it starts and ends, holding the gate in between."""
        return [
            'sh',
            '-c',
            f'echo "$(date +%s.%N) {name} start" >> {self.log}; sleep {hold}; echo "$(date +%s.%N) {name} end" >> {self.log}',
        ]

    def start(self, tree, name, hold, *extra, cwd=None):
        proc = subprocess.Popen(
            [sys.executable, str(GATE_RUN), '--label', name, *extra, '--', *self.step(name, hold)],
            cwd=cwd or self.trees[tree],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.procs.append(proc)
        return proc

    def events(self):
        return [line.split()[1:] for line in self.log.read_text().splitlines()]

    def wait_until(self, check, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail(f'timed out; log: {self.log.read_text()}')

    def queued(self):
        return list(self.lock.with_name(self.lock.name + '.queue').glob('*.json'))

    def test_two_concurrent_starts_run_one_after_the_other_in_the_order_they_asked(self):
        first = self.start('one', 'A', 4.0)
        self.wait_until(lambda: ['A', 'start'] in self.events())
        second = self.start('two', 'B', 0.2)
        self.wait_until(lambda: len(self.queued()) == 1 or ['A', 'end'] in self.events())
        out = {}
        for proc in (first, second):
            out[proc.pid] = proc.communicate(timeout=120)
            self.assertEqual(proc.returncode, 0, out[proc.pid][1])
        self.assertEqual(self.events(), [['A', 'start'], ['A', 'end'], ['B', 'start'], ['B', 'end']])
        # The second said where it stood and who held the gate while it waited: on stderr and in the run's progress log, never on
        # stdout, which belongs to the command (capture.py parses the capture's JSON from it).
        self.assertIn('queued at position 1, 0 ahead; gate held by A', (Path(self.tmp.name) / 'progress.log').read_text())
        self.assertIn('queued at position 1', out[second.pid][1])
        self.assertEqual(out[second.pid][0], '')

    def test_a_second_gate_in_the_same_worktree_is_refused_at_once(self):
        first = self.start('one', 'A', 60)
        self.wait_until(lambda: ['A', 'start'] in self.events())
        second = self.start('one', 'B', 0.1)
        second.wait(timeout=60)
        # It did not wait for A: A still runs.
        self.assertIsNone(first.poll())
        self.assertEqual(second.returncode, 3)
        err = second.stderr.read()
        self.assertIn(f'a gate is already running for {self.trees["one"].resolve()}', err)
        self.assertIn(f'pid {first.pid}', err)
        first.kill()
        self.assertNotIn(['B', 'start'], self.events())

    def test_a_subfolder_of_the_same_worktree_is_the_same_worktree(self):
        sub = self.trees['one'] / 'apps' / 'web'
        sub.mkdir(parents=True)
        self.start('one', 'A', 60)
        self.wait_until(lambda: ['A', 'start'] in self.events())
        second = self.start('one', 'B', 0.1, cwd=sub)
        second.wait(timeout=60)
        self.assertEqual(second.returncode, 3)

    def test_a_queued_gate_also_blocks_a_second_start_in_its_worktree(self):
        self.start('two', 'H', 60)
        self.wait_until(lambda: ['H', 'start'] in self.events())
        self.start('one', 'A', 0.1)
        self.wait_until(lambda: len(self.queued()) == 1, timeout=60)
        again = self.start('one', 'B', 0.1)
        again.wait(timeout=60)
        self.assertEqual(again.returncode, 3)

    def test_a_gate_run_inside_ship_gate_runs_in_its_slot_instead_of_queueing_behind_it(self):
        tree = self.trees['one']
        (tree / 'a.py').write_text('a = 1\n')
        inner = f'{sys.executable} {GATE_RUN} --label inner -- sh -c "echo inner ran"'
        (tree / 'ship.json').write_text(json.dumps({'steps': [{'name': 'project gate', 'run': inner}]}))
        subprocess.run(['git', 'switch', '-qc', 'work'], cwd=tree, check=True)
        subprocess.run(['git', 'add', '.'], cwd=tree, check=True)
        subprocess.run(['git', 'commit', '-qm', 'work'], cwd=tree, env=self.env, check=True)
        done = subprocess.run(
            [str(SHIP), 'gate', '--report', str(Path(self.tmp.name) / 'report'), '--base', 'main'],
            cwd=tree,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=180,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('inner ran', done.stdout)

    def test_ship_gate_refuses_a_second_gate_for_the_same_worktree(self):
        tree = self.trees['one']
        (tree / 'ship.json').write_text(json.dumps({'gate': 'true'}))
        (tree / 'a.py').write_text('a = 1\n')
        subprocess.run(['git', 'add', '.'], cwd=tree, check=True)
        subprocess.run(['git', 'commit', '-qm', 'gate'], cwd=tree, env=self.env, check=True)
        self.start('one', 'A', 60)
        self.wait_until(lambda: ['A', 'start'] in self.events())
        done = subprocess.run(
            [str(SHIP), 'gate', '--report', str(Path(self.tmp.name) / 'report'), '--base', 'HEAD~1'],
            cwd=self.trees['one'],
            env=self.env,
            text=True,
            capture_output=True,
            timeout=120,
            check=False,
        )
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('a gate is already running for', done.stderr)

    def test_one_per_worktree_refuses_a_second_ship_run_without_queueing_the_first(self):
        # hackathon's run.sh: the run itself takes no slot (its heavy steps do), but two runs in one worktree are refused.
        def ship_run(name, hold):
            return subprocess.Popen(
                [sys.executable, str(GATE_RUN), '--one-per-worktree', 'ship-run', '--', *self.step(name, hold)],
                cwd=self.trees['one'],
                env=self.env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )

        first = ship_run('A', 60)
        self.procs.append(first)
        self.wait_until(lambda: ['A', 'start'] in self.events())
        self.assertEqual(self.queued(), [])
        second = ship_run('B', 0.1)
        self.procs.append(second)
        second.wait(timeout=60)
        self.assertEqual(second.returncode, 3)
        self.assertIn('a ship-run is already running for', second.stderr.read())
        # A gate in the same worktree is still allowed: the run's own gate step takes it.
        gate = self.start('one', 'G', 0.1)
        gate.wait(timeout=60)
        self.assertEqual(gate.returncode, 0, gate.stderr.read())

    def test_a_check_under_a_holder_that_sets_no_variable_runs_in_its_slot(self):
        # deepseek-stack's ship writes a holder file but no SHIP_GATE_HELD; a gate-run beneath it must not queue behind it.
        holder = self.lock.with_name(self.lock.name + '.holder')
        holder.write_text(json.dumps({'pid': os.getpid(), 'checkout': str(self.trees['two'])}))
        env = {k: v for k, v in self.env.items() if k != 'SHIP_GATE_HELD'}
        done = subprocess.run(
            [sys.executable, str(GATE_RUN), '--', 'sh', '-c', 'echo inside'],
            cwd=self.trees['one'],
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('inside', done.stdout)

    def test_a_timeout_ends_the_command_and_frees_the_gate(self):
        proc = self.start('one', 'A', 60, '--timeout', '2')
        proc.wait(timeout=60)
        self.assertEqual(proc.returncode, 124)
        self.assertFalse(self.lock.with_name(self.lock.name + '.holder').exists())
        self.assertNotIn(['A', 'end'], self.events())

    def test_the_exit_status_is_the_commands(self):
        done = subprocess.run([sys.executable, str(GATE_RUN), '--', 'sh', '-c', 'exit 7'], cwd=self.trees['one'], env=self.env, check=False)
        self.assertEqual(done.returncode, 7)

    # 13 Nov 2026: a gate started with 4.1 GiB free and failed halfway with ENOSPC in ~/.dsh/state. A floor no disk meets stands in
    # for a full disk.
    def test_a_gate_refuses_to_start_when_the_disk_is_below_the_floor(self):
        env = {**self.env, 'SHIP_GATE_MIN_FREE_GIB': '1000000'}
        done = subprocess.run(
            [sys.executable, str(GATE_RUN), '--label', 'A', '--', *self.step('A', 0)],
            cwd=self.trees['one'],
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(done.returncode, 4, done.stderr)
        self.assertIn('GiB is free on the disk holding', done.stderr)
        self.assertIn('a gate needs 1000000 GiB, so it did not start', done.stderr)
        self.assertNotIn('Traceback', done.stderr)
        self.assertEqual(self.events(), [])
        self.assertEqual(self.queued(), [])
        self.assertFalse(self.lock.with_name(self.lock.name + '.holder').exists())
        # The worktree is free again: a gate with room starts at once.
        self.assertEqual(self.start('one', 'B', 0).wait(timeout=60), 0)

    def test_ship_gate_refuses_to_start_when_the_disk_is_below_the_floor(self):
        tree = self.trees['one']
        (tree / 'ship.json').write_text(json.dumps({'steps': [{'name': 'touch', 'run': f'echo ran >> {self.log}'}]}))
        (tree / 'a.py').write_text('a = 1\n')
        subprocess.run(['git', 'add', '.'], cwd=tree, check=True)
        subprocess.run(['git', 'commit', '-qm', 'gate'], cwd=tree, env=self.env, check=True)
        done = subprocess.run(
            [str(SHIP), 'gate', '--report', str(Path(self.tmp.name) / 'report'), '--base', 'HEAD~1'],
            cwd=tree,
            env={**self.env, 'SHIP_GATE_MIN_FREE_GIB': '1000000'},
            text=True,
            capture_output=True,
            timeout=120,
            check=False,
        )
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('ship: only', done.stderr)
        self.assertIn('so it did not start', done.stderr)
        self.assertNotIn('Traceback', done.stderr)
        self.assertEqual(self.log.read_text(), '')
        self.assertEqual(self.queued(), [])


class GateCensus(unittest.TestCase):
    """The census reads a fake `ps` (SHIP_PS) of the 12 Nov picture and the holder file of a temporary gate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.lock = root / 'ship-gate.lock'
        self.table = root / 'ps.txt'
        ps = root / 'ps'
        ps.write_text(f'#!/bin/sh\ncat {self.table}\n')
        ps.chmod(0o755)
        self.env = {**os.environ, 'SHIP_GATE_LOCK': str(self.lock), 'SHIP_PS': str(ps)}
        # Live pids for the holder file: this test process is the gate in the slot.
        self.holder = os.getpid()

    def tearDown(self):
        self.tmp.cleanup()

    def census(self, rows, holder=True):
        self.table.write_text('\n'.join(rows) + '\n')
        if holder:
            self.lock.with_name(self.lock.name + '.holder').write_text(json.dumps({'pid': self.holder, 'checkout': '/w/122', 'since': 0}))
        done = subprocess.run([str(CENSUS), '--json'], env=self.env, text=True, capture_output=True, check=False)
        return done.returncode, json.loads(done.stdout)

    def test_one_gate_in_the_slot_and_others_waiting_passes(self):
        code, state = self.census(
            [
                f'{self.holder} 1 01:50:00 python3 bin/ship gate --report r122',
                f'900001 {self.holder} 30:00 node scripts/ship-gate.mjs',
                '900002 900001 09:00 node node_modules/.bin/vitest run',
                '900010 1 01:41:00 bash scripts/ship/run.sh summary',
                '900011 900010 01:41:00 python3 deepseek-stack/bin/ship gate --report r144',
            ]
        )
        self.assertEqual(code, 0, state)
        self.assertEqual([(g['state'], g['pid']) for g in state['running']], [('in gate', self.holder)])
        self.assertEqual([g['pid'] for g in state['waiting']], [900010])

    def test_a_check_started_outside_the_gate_fails_the_census(self):
        code, state = self.census(
            [
                f'{self.holder} 1 01:50:00 python3 bin/ship gate --report r122',
                f'900001 {self.holder} 30:00 node scripts/ship-gate.mjs',
                # ao-patch watch's vitest and a hand-run lint: no ship gate or gate-run above them.
                '900020 1 58:00 python3 libexec/ao-patch watch',
                '900021 900020 05:00 npm exec vitest run --no-file-parallelism src/a.test.tsx',
                '900030 1 01:47 node scripts/lint-gate.mjs eslint apps/web',
                '900031 900030 01:44 node node_modules/.bin/tsc -p tsconfig.json',
            ]
        )
        self.assertEqual(code, 1)
        outside = sorted(w['pid'] for g in state['running'] if g['state'] == 'OUTSIDE' for w in g['work'])
        # The tsc under the lint script is the lint's own work, not a third gate.
        self.assertEqual(outside, [900021, 900030])

    def test_a_gate_run_waiting_in_the_queue_is_waiting_even_when_it_names_a_heavy_check(self):
        # 17 Nov 2026: hackathon captures waiting their turn showed as OUTSIDE, because `capture-pairs.mjs` in gate-run's own command
        # line matched the heavy pattern. These are the rows `ps` showed then.
        code, state = self.census(
            [
                f'{self.holder} 1 24:10 python3 software-factory/bin/ship gate --report plans/reports/ship-656',
                f'900001 {self.holder} 03:28 node scripts/ship-gate.mjs',
                '935979 1 14:59 python3 software-factory/libexec/gate-run --one-per-worktree ship-run -- scripts/ship/run.sh A staff answer',
                '936141 935979 14:54 bash scripts/ship/run.sh A staff answer',
                '936143 936141 14:54 python3 software-factory/libexec/gate-run --label capture -- node scripts/ship/capture-pairs.mjs r/screens.yaml',
                '957985 1 07:32 python3 software-factory/libexec/gate-run --label capture -- node scripts/ship/capture-pairs.mjs r2/screens.yaml',
            ]
        )
        self.assertEqual(code, 0, state)
        self.assertEqual([(g['state'], g['pid']) for g in state['running']], [('in gate', self.holder)])
        self.assertEqual(sorted(w['pid'] for w in state['waiting']), [935979, 957985])

    def test_a_capture_in_its_slot_is_in_the_gate(self):
        code, state = self.census(
            [
                f'{self.holder} 1 05:00 python3 software-factory/libexec/gate-run --label capture -- node scripts/ship/capture-pairs.mjs s.yaml',
                f'900001 {self.holder} 04:59 node scripts/ship/capture-pairs.mjs s.yaml',
            ]
        )
        self.assertEqual(code, 0, state)
        self.assertEqual([(g['state'], [w['pid'] for w in g['work']]) for g in state['running']], [('in gate', [900001])])

    def test_two_gates_in_one_worktree_are_a_duplicate(self):
        # Two real ship runs in one temporary worktree, as hackathon-144 and four others had on 12 Nov; the real `ps` lists them.
        tree = Path(self.tmp.name) / 'tree'
        (tree / 'scripts' / 'ship').mkdir(parents=True)
        subprocess.run(['git', 'init', '-q'], cwd=tree, check=True)
        run_sh = tree / 'scripts' / 'ship' / 'run.sh'
        run_sh.write_text('#!/bin/sh\nsleep 30\n')
        run_sh.chmod(0o755)
        runs = [subprocess.Popen(['sh', 'scripts/ship/run.sh', 'summary'], cwd=tree) for _ in range(2)]
        try:
            env = {k: v for k, v in self.env.items() if k != 'SHIP_PS'}
            for _ in range(50):
                done = subprocess.run([str(CENSUS), '--json'], env=env, text=True, capture_output=True, check=False)
                state = json.loads(done.stdout)
                if any(Path(t).resolve() == tree.resolve() for t in state['duplicates']):
                    break
                time.sleep(0.1)
            mine = {t: pids for t, pids in state['duplicates'].items() if Path(t).resolve() == tree.resolve()}
            self.assertEqual(sorted(next(iter(mine.values()))), sorted(r.pid for r in runs), state['duplicates'])
            self.assertEqual(done.returncode, 1)
        finally:
            for run in runs:
                run.kill()
                run.wait()

    def test_a_gate_above_the_census_hides_no_duplicate(self):
        # The duplicate test failed in every software-factory gate on 12-13 Nov: inside `bin/ship gate`, that gate was an ancestor of
        # both run.sh processes and of the census, so both counted as nested in it and no duplicate was found. Here a process named
        # `bin/ship gate` stands above the two runs and the census, as the gate does.
        tree = Path(self.tmp.name) / 'tree'
        (tree / 'scripts' / 'ship').mkdir(parents=True)
        subprocess.run(['git', 'init', '-q'], cwd=tree, check=True)
        run_sh = tree / 'scripts' / 'ship' / 'run.sh'
        run_sh.write_text('#!/bin/sh\nsleep 120\n')
        run_sh.chmod(0o755)
        inner = (
            'import json, os, subprocess, sys, time\n'
            "runs = [subprocess.Popen(['sh', 'scripts/ship/run.sh', 'summary'], stdout=subprocess.DEVNULL, start_new_session=True) for _ in range(2)]\n"
            'try:\n'
            '    end, found = time.time() + 60, {}\n'
            '    while time.time() < end and not found:\n'
            f"        out = subprocess.run([{str(CENSUS)!r}, '--json'], text=True, capture_output=True).stdout\n"
            "        found = json.loads(out)['duplicates']\n"
            '        time.sleep(0.1)\n'
            "    print(json.dumps({'runs': sorted(r.pid for r in runs), 'duplicates': found}))\n"
            'finally:\n'
            '    for r in runs:\n'
            '        os.killpg(r.pid, 9)\n'
            '        r.wait()\n'
        )
        # `exec -a` renames argv[0]; a relocatable Python (uv's, which the durable worker runs) finds its standard library from
        # argv[0], so it is told its real path (macOS reads PYTHONEXECUTABLE; `ps` still shows the renamed argv[0]).
        env = {k: v for k, v in self.env.items() if k != 'SHIP_PS'} | {'PYTHONEXECUTABLE': sys.executable}
        done = subprocess.run(
            ['bash', '-c', 'exec -a "bin/ship gate --report r" "$0" -c "$1"', sys.executable, inner],
            cwd=tree,
            env=env,
            text=True,
            capture_output=True,
            timeout=120,
            check=False,
        )
        result = json.loads(done.stdout)
        mine = [pids for t, pids in result['duplicates'].items() if Path(t).resolve() == tree.resolve()]
        self.assertEqual([sorted(pids) for pids in mine], [result['runs']], done.stderr)

    def test_the_text_lists_pid_worktree_and_age(self):
        self.table.write_text(
            f'{self.holder} 1 01:50:00 python3 bin/ship gate --report r\n900001 {self.holder} 30:00 node scripts/ship-gate.mjs\n'
        )
        self.lock.with_name(self.lock.name + '.holder').write_text(json.dumps({'pid': self.holder, 'checkout': '/w/122'}))
        out = subprocess.run([str(CENSUS)], env=self.env, text=True, capture_output=True, check=False).stdout
        self.assertIn('1 gate(s) running\n', out)
        self.assertRegex(out, rf'in gate\s+pid {self.holder}\s+1h50m')
        self.assertIn('node scripts/ship-gate.mjs', out)


if __name__ == '__main__':
    unittest.main()
