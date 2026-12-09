"""sf#827, ADR 0038 (owner, grill #665 Q3 A): "a disk hold runs the cleanup on that machine at once, then prunes the pnpm store and
deletes build output in idle worktrees, and asks the gate again in the same tick". place.read is the real capacity read the tick uses;
the spawn gate is a fake that answers in turn, and wt-cap is a fake (DISPATCH_WT_CAP) that logs how it was called."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import place, reach, wtcap  # noqa: E402

DISK = 'HOLD target=local disk_free=3GB (min 6GB)'
ALLOW = 'ALLOW target=local mem_used=9.0GB (max 18GB) cpu_idle=60% (min 10%)'
RAM = 'HOLD target=local mem_used=19.0GB (max 18GB) cpu_idle=60% (min 10%)'


class DiskHold(unittest.TestCase):
    def setUp(self):
        reach.forget()
        wtcap.forget()
        self.addCleanup(reach.forget)
        self.addCleanup(wtcap.forget)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / 'state'
        self.calls = Path(self.tmp.name) / 'wt-cap.calls'
        fake = Path(self.tmp.name) / 'wt-cap'
        fake.write_text(f'#!/bin/sh\necho "$@" >> "{self.calls}"\n')
        fake.chmod(0o755)
        env = mock.patch.dict(os.environ, {'DISPATCH_WT_CAP': str(fake)})
        env.start()
        self.addCleanup(env.stop)
        self.config = NS(machines={'local': NS(max_workers=None, gate=None, wt_cap=['~/Workspace/a', '~/Workspace/b'])})

    def gate(self, *answers):
        """A spawn gate that answers each read in turn, the last answer for ever after; the lines it gave are in self.asked."""
        self.asked, left = [], list(answers)

        def ask(gate, name):
            line = left.pop(0) if len(left) > 1 else left[0]
            self.asked.append(line)
            return line.startswith('ALLOW'), line
        return mock.patch.object(place.spill, 'ask_gate', ask)

    def wt_cap_runs(self):
        """[(repo, disk_hold)] for each wt-cap run, in order."""
        lines = self.calls.read_text().splitlines() if self.calls.exists() else []
        return [(l.split()[l.split().index('--repo') + 1].rsplit('/', 1)[-1], '--disk-hold' in l.split()) for l in lines]

    def wt_cap_args(self):
        return [l.split() for l in self.calls.read_text().splitlines()] if self.calls.exists() else []

    def read(self):
        with mock.patch.object(sys, 'stderr'):
            return place.read(self.config, [], self.state)['local']

    def test_a_disk_hold_that_the_cleanup_frees_starts_in_the_same_tick(self):
        with self.gate(DISK, ALLOW):
            got = self.read()
        self.assertTrue(got.open, got.line)
        self.assertEqual(self.wt_cap_runs(), [('a', False), ('b', False)])
        self.assertEqual(self.asked, [DISK, ALLOW])

    def test_still_held_after_the_cleanup_prunes_and_deletes_build_output_then_asks_again(self):
        with self.gate(DISK, DISK, ALLOW):
            got = self.read()
        self.assertTrue(got.open, got.line)
        self.assertEqual(self.wt_cap_runs(), [('a', False), ('b', False), ('a', True), ('b', True)])
        self.assertEqual(self.asked, [DISK, DISK, ALLOW])

    def test_a_machine_still_full_is_cleaned_once_per_tick_never_in_a_loop(self):
        with self.gate(DISK):
            first, second = self.read(), self.read()     # the tick reads capacity once per task it starts
            self.assertFalse(first.open)
            self.assertFalse(second.open)
            self.assertIn('disk_free', second.line)
            self.assertEqual(len(self.wt_cap_runs()), 4)
            self.assertEqual(len(self.asked), 4)        # first read: hold, after cleanup, after prune; second read: one ask
            reach.forget()
            wtcap.forget()                               # a tick 10 minutes later (bin/dispatch tick) cleans again
            later = __import__('time').time() + wtcap.DISK_HOLD_EVERY + 1
            with mock.patch.object(wtcap.time, 'time', lambda: later):
                self.read()
        self.assertEqual(len(self.wt_cap_runs()), 8)

    def test_a_disk_still_full_is_cleaned_again_only_after_10_minutes(self):
        # owner, ask 34a0e50f42 on #827 (8 Dec 2026): "Wait 10 minutes between cleanups"
        import time
        start = time.time()
        with self.gate(DISK), mock.patch.object(wtcap.time, 'time', lambda: now[0]):
            now = [start]
            self.read()
            self.assertEqual(len(self.wt_cap_runs()), 4)
            for minutes in (1, 5, 9.9):                  # the next ticks, each a fresh round
                reach.forget()
                wtcap.forget()
                now[0] = start + minutes * 60
                self.assertFalse(self.read().open)
            self.assertEqual(len(self.wt_cap_runs()), 4)
            reach.forget()
            wtcap.forget()
            now[0] = start + 10 * 60 + 1
            self.read()
        self.assertEqual(len(self.wt_cap_runs()), 8)

    def test_a_ram_or_cpu_hold_runs_no_cleanup(self):
        with self.gate(RAM):
            got = self.read()
        self.assertFalse(got.open)
        self.assertEqual(self.wt_cap_runs(), [])
        self.assertEqual(self.asked, [RAM])

    def test_the_cleanup_is_written_to_the_wt_cap_log(self):
        with self.gate(DISK, ALLOW):
            self.read()
        log = self.state / 'wt-cap.log'
        self.assertTrue(log.exists())
        self.assertIn('local ~/Workspace/a exit=0', log.read_text())


    def test_the_second_run_is_the_disk_step_only_and_prunes_pnpm_once_per_machine(self):
        # critic on PR #861: the repeat normal pass costs a GitHub call per worktree; pnpm's store is one per machine
        with self.gate(DISK, DISK, ALLOW):
            self.read()
        second = self.wt_cap_args()[2:]
        self.assertTrue(all('--disk-hold-only' in a for a in second))
        self.assertEqual(['--no-prune' in a for a in second], [False, True])

    def test_a_dry_run_tick_cleans_with_dry_run(self):
        with self.gate(DISK, DISK, ALLOW), mock.patch.object(place.dryrun, 'active', lambda: True):
            self.read()
        self.assertTrue(all('--dry-run' in a for a in self.wt_cap_args()))


if __name__ == '__main__':
    unittest.main()
