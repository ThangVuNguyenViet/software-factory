"""sf#801, ADR 0035 item 8: the owner hears nothing in normal runs; `dispatch doctor` shows each machine's load, swap and what its sweep
ended, and one waiting-list line comes only when a kind of process the sweep keeps ending comes back after a fix.

Each machine's sweep (dispatcher/reap.py, sf#790) writes <state>/proc-reap.log; the logs here are written by that sweep, with a fake
proc-reap that prints the rows a real one would. A remote machine is reached through a fake `ssh` on PATH that runs the command here,
with HOME in the test's folder, so the probe the Mac sends over ssh is the one that runs."""
import json
import os
import re
import stat
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import machines, reap, steps  # noqa: E402

HEALTH = re.compile(r'^machine (\S+): load [\d.]+ [\d.]+ [\d.]+ on \d+ cores, (swap \d+ of \d+ MB \(\d+%\)|no swap), (.*)$')


def rows_script(folder: Path, rows) -> str:
    """A proc-reap that prints `rows` as JSON lines, the way the real one reports what it ended."""
    f = folder / 'proc-reap-fake'
    f.write_text('#!/bin/sh\ncat >/dev/null\n' + ''.join(f"echo '{json.dumps(r)}'\n" for r in rows))
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return str(f)


GRILL = {'kind': 'grill', 'pid': 11, 'mode': 'serve', 'session': '/home/u/.grill-with-ui/sessions/c/1', 'age_hours': 30.2,
         'why': 'session finished', 'did': 'ended'}
DIFF = {'kind': 'worktree', 'pid': 12, 'worktree': 'software-factory/software-factory-700-build',
        'command': 'node /home/u/Workspace/software-factory/plugins/diff-stream/index.mjs --watch', 'age_hours': 2.0, 'did': 'ended'}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.state = self.tmp / 'state'
        self.state.mkdir()
        full = steps.load_config(ROOT / 'dispatcher.yaml')
        self.config = replace(full, machines={'local': full.machines['local']})
        self.env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)

    def sweep(self, rows, state=None):
        os.environ['DISPATCH_PROC_REAP'] = rows_script(self.tmp, rows)
        reap.sweep(self.config, state or self.state, tasks=[])

    def health(self, lines, name='local'):
        found = [HEALTH.match(l) for l in lines]
        found = [m for m in found if m and m.group(1) == name]
        self.assertEqual(len(found), 1, lines)
        return found[0].group(3)


class DoctorShowsTheMachine(Base):
    def test_this_machine_shows_its_load_swap_and_what_its_sweep_ended(self):
        self.sweep([GRILL, {**GRILL, 'pid': 13}, DIFF])
        self.sweep([])
        _, lines = machines.report(self.config, state=self.state)
        self.assertEqual(self.health(lines),
                         'sweep 0 min ago, 2 runs in 24 h ended 3: grill-with-ui server 2, node diff-stream/index.mjs 1')

    def test_a_machine_whose_sweep_never_ran_says_so(self):
        _, lines = machines.report(self.config, state=self.state)
        self.assertEqual(self.health(lines), 'no sweep has run (no proc-reap.log)')


FAKE_SSH = r"""#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
while a and a[0].startswith('-'):
    a = a[2:] if a[0] == '-o' else a[1:]
host, cmd = a[0], ' '.join(a[1:])
os.environ['HOME'] = os.environ['REMOTE_HOME']
os.execvp('sh', ['sh', '-c', cmd])
"""


class DoctorShowsEveryMachine(Base):
    """The probe runs on the other machine over ssh: its own load, swap and log."""

    def setUp(self):
        super().setUp()
        bin_dir = self.tmp / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'ssh').write_text(FAKE_SSH)
        (bin_dir / 'ssh').chmod(0o755)
        os.environ['PATH'] = f'{bin_dir}:{os.environ["PATH"]}'
        self.remote = self.tmp / 'remote-home'
        (self.remote / '.orca/bots/god').mkdir(parents=True)
        os.environ['REMOTE_HOME'] = str(self.remote)
        full = steps.load_config(ROOT / 'dispatcher.yaml')
        self.config = replace(full, machines={'local': full.machines['local'], 'brother-vm': full.machines['brother-vm']})

    def test_another_machine_shows_its_own_load_swap_and_sweep(self):
        self.sweep([DIFF], state=self.remote / '.orca/bots/god')
        _, lines = machines.report(self.config, state=self.state)
        self.assertEqual(self.health(lines, 'brother-vm'), 'sweep 0 min ago, 1 runs in 24 h ended 1: node diff-stream/index.mjs 1')
        self.assertEqual(self.health(lines, 'local'), 'no sweep has run (no proc-reap.log)')


class OneLineWhenAFixedLeakComesBack(Base):
    """dispatcher.yaml's sweep.fixed names a kind of process a change stopped leaking; when the sweep ends one of that kind again that
    started after the fix, the owner gets one waiting-list line, once."""

    def configured(self, hours_ago):
        import datetime
        at = datetime.datetime.fromtimestamp(time.time() - hours_ago * 3600).astimezone().isoformat(timespec='seconds')
        text = (ROOT / 'dispatcher.yaml').read_text().replace('sweep:\n', f"sweep:\n  fixed: [{{kind: diff-stream, ref: 'sf#790', at: '{at}'}}]\n", 1)
        path = self.tmp / 'd.yaml'
        path.write_text(text)
        full = steps.load_config(path)
        return replace(full, machines={'local': full.machines['local']})

    def leak_lines(self):
        from dispatcher import askpage
        return [i for i in askpage.waiting(self.state)['items'] if 'diff-stream' in i['what']]

    def test_a_leak_that_started_after_its_fix_is_one_line_once(self):
        config = self.configured(hours_ago=3)        # the diff-stream process the sweep ended started 2 h ago
        self.sweep([GRILL, DIFF])
        machines.watch(config, self.state)
        self.sweep([{**DIFF, 'pid': 14}])
        machines.watch(config, self.state)
        lines = self.leak_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('sf#790', lines[0]['what'])
        self.assertEqual(len(machines.watch(config, self.state)), 0)

    def test_a_process_that_started_before_the_fix_is_not_a_leak_again(self):
        config = self.configured(hours_ago=1)
        self.sweep([DIFF])
        machines.watch(config, self.state)
        self.assertEqual(self.leak_lines(), [])

    def test_normal_sweeps_with_no_fix_named_say_nothing(self):
        self.sweep([GRILL, DIFF])
        machines.watch(self.config, self.state)
        from dispatcher import askpage
        self.assertEqual(askpage.waiting(self.state)['items'], [])


if __name__ == '__main__':
    unittest.main()
