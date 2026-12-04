"""libexec/spill.py (owner, 2026-12-04): a Mac job spills to the VM when the Mac's spawn gate holds it. Against a stub gate that
allows or holds each target by its environment, the way GOD's spawn-gate.sh prints and exits."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import spill

STUB = """#!/bin/sh
echo "$1" >> "$SPILL_CALLS"
case " $HOLD_TARGETS " in
  *" $1 "*) echo "HOLD target=$1 mem_used=19.0GB (max 18GB)"; exit 1 ;;
esac
echo "ALLOW target=$1 mem_used=12.0GB (max 18GB)"
"""


class Spill(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.gate = self.tmp / 'spawn-gate.sh'
        self.gate.write_text(STUB)
        self.calls_file = self.tmp / 'calls'
        self.calls_file.touch()
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ['SPILL_CALLS'] = str(self.calls_file)

    def hold(self, *targets):
        os.environ['HOLD_TARGETS'] = ' '.join(targets)

    def calls(self):
        return self.calls_file.read_text().split()

    def test_mac_with_room_runs_on_the_mac_and_never_asks_the_vm(self):
        self.hold()
        where, lines = spill.place(gate=str(self.gate))
        self.assertEqual(where, 'local')
        self.assertEqual(self.calls(), ['local'])
        self.assertTrue(lines[0].startswith('ALLOW target=local'))

    def test_mac_holds_and_the_vm_has_room_spills_to_the_vm(self):
        self.hold('local')
        where, lines = spill.place(gate=str(self.gate))
        self.assertEqual(where, 'brother-vm')
        self.assertEqual(self.calls(), ['local', 'brother-vm'])
        self.assertTrue(lines[0].startswith('HOLD target=local'))
        self.assertTrue(lines[1].startswith('ALLOW target=brother-vm'))

    def test_both_hold_waits(self):
        self.hold('local', 'brother-vm')
        where, _ = spill.place(gate=str(self.gate))
        self.assertEqual(where, 'hold')

    def test_a_pinned_job_never_spills(self):
        self.hold('local')
        where, _ = spill.place(pin=True, gate=str(self.gate))
        self.assertEqual(where, 'hold')
        self.assertEqual(self.calls(), ['local'])

    def test_a_vm_job_asks_only_the_vm(self):
        self.hold('brother-vm')
        where, _ = spill.place(target='brother-vm', gate=str(self.gate))
        self.assertEqual(where, 'hold')
        self.assertEqual(self.calls(), ['brother-vm'])

    def test_a_missing_gate_holds(self):
        where, _ = spill.place(gate=str(self.tmp / 'nowhere.sh'))
        self.assertEqual(where, 'hold')

    def test_cli_prints_the_placement_and_exits_by_it(self):
        self.hold('local')
        done = subprocess.run(
            [sys.executable, str(ROOT / 'libexec' / 'spill.py'), '--gate', str(self.gate), '--json'],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)['placement'], 'brother-vm')
        self.hold('local', 'brother-vm')
        done = subprocess.run(
            [sys.executable, str(ROOT / 'libexec' / 'spill.py'), '--gate', str(self.gate)], capture_output=True, text=True, check=False
        )
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout.splitlines()[0], 'hold')


if __name__ == '__main__':
    unittest.main()
