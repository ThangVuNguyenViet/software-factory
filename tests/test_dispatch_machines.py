"""#606: any number of worker machines. dispatcher.yaml ships one, the Mac (ADR 0046); the code still takes any number, so these tests
list three (local, brother-vm, my-pc); placement picks by headroom across all of them; a machine ssh cannot reach is skipped and said once an hour, never failing the tick; doctor lists each machine."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import machines, place, reach, steps  # noqa: E402


def cap(running, max_workers, allowed=True, reachable=True):
    return place.Capacity(allowed, running, max_workers, reachable=reachable)


def three():
    """The shipped yaml plus brother-vm and my-pc, as it was before ADR 0046."""
    text = (ROOT / 'dispatcher.yaml').read_text()
    local = next(l for l in text.splitlines() if l.startswith('  local:'))
    text = text.replace(local, '\n'.join([local, local.replace('  local:', '  brother-vm:'), local.replace('  local:', '  my-pc:')]))
    path = Path(tempfile.mkdtemp()) / 'dispatcher.yaml'
    path.write_text(text)
    return steps.load_config(path)


def task(**kw):
    return NS(**{'pinned': False, 'machine': None, **kw})


class ShippedYaml(unittest.TestCase):
    def test_the_mac_only_in_the_shipped_yaml(self):
        config = steps.load_config(ROOT / 'dispatcher.yaml')
        self.assertEqual(list(config.machines), ['local'])      # ADR 0046
        self.assertIsNone(config.machines['local'].max_workers, 'only the spawn gate limits a machine (owner, 6 Dec 2026)')
        self.assertTrue(config.machines['local'].wt_cap)

    def test_a_task_on_a_machine_that_left_the_yaml_moves_to_the_mac(self):
        self.assertEqual(place.place(task(machine='brother-vm'), {'local': cap(0, None)}), 'local')

    def test_any_ssh_host_name_is_a_machine_and_a_bad_name_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = (ROOT / 'dispatcher.yaml').read_text().replace('  local:', '  build-box-2:')
            path = Path(tmp) / 'd.yaml'
            path.write_text(text)
            self.assertIn('build-box-2', steps.load_config(path).machines)
            path.write_text(text.replace('  build-box-2:', '  "bad name;rm":'))
            with self.assertRaises(steps.ConfigError):
                steps.load_config(path)


class PlacementAcrossThree(unittest.TestCase):
    def test_most_headroom_wins_across_three(self):
        readings = {'local': cap(1, 3), 'brother-vm': cap(4, 6), 'my-pc': cap(0, 4)}     # 2, 2, 4
        self.assertEqual(place.place(task(), readings), 'my-pc')

    def test_a_tie_goes_to_the_mac_then_the_yaml_order(self):
        self.assertEqual(place.place(task(), {'local': cap(0, 3), 'brother-vm': cap(3, 6), 'my-pc': cap(1, 4)}), 'local')
        self.assertEqual(place.place(task(), {'local': cap(3, 3), 'brother-vm': cap(3, 6), 'my-pc': cap(0, 3)}), 'brother-vm')

    def test_sticky_label_names_any_machine(self):
        readings = {'local': cap(0, 3), 'brother-vm': cap(0, 6), 'my-pc': cap(3, 4)}
        self.assertEqual(place.place(task(machine='my-pc'), readings), 'my-pc')
        self.assertEqual(place.place(task(machine='my-pc'), {**readings, 'my-pc': cap(4, 4)}), place.HOLD)

    def test_an_unreachable_machine_is_skipped(self):
        readings = {'local': cap(2, 3), 'brother-vm': cap(5, 6), 'my-pc': cap(0, 4, reachable=False)}
        self.assertEqual(place.place(task(), readings), 'local')
        self.assertEqual(place.place(task(machine='my-pc'), readings), place.HOLD)      # a sticky task waits for its machine


class Unreachable(unittest.TestCase):
    def setUp(self):
        reach.forget()
        self.addCleanup(reach.forget)
        self.config = three()

    def ssh(self, down):
        def fake(cmd, **kw):
            return NS(returncode=255 if cmd[-2] in down else 0, stdout='', stderr='ssh: connect to host my-pc: timed out')
        return fake

    def test_read_marks_the_down_machine_and_asks_no_gate_of_it(self):
        asked = []
        with mock.patch.object(reach.subprocess, 'run', self.ssh({'my-pc'})), \
                mock.patch.object(place.spill, 'ask_gate', lambda gate, name: (asked.append(name) or True, f'ALLOW {name}')):
            got = place.read(self.config, [])
        self.assertFalse(got['my-pc'].reachable)
        self.assertFalse(got['my-pc'].open)
        self.assertTrue(got['brother-vm'].open)
        self.assertEqual(asked, ['local', 'brother-vm'])

    def test_said_once_an_hour(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sys, 'stderr') as err:
            self.assertTrue(reach.say_once('my-pc', 'timed out', Path(tmp), now=1000))
            self.assertFalse(reach.say_once('my-pc', 'timed out', Path(tmp), now=1000 + 3599))
            self.assertTrue(reach.say_once('my-pc', 'timed out', Path(tmp), now=1000 + 3601))
            self.assertEqual(err.write.call_count // 2, 2)


class Offline(unittest.TestCase):
    """owner, 5 Dec 2026: my-pc refused ssh and loop.log repeated drift lines for it every round."""
    def setUp(self):
        reach.forget()
        self.addCleanup(reach.forget)
        self.config = three()

    def test_a_refused_machine_is_one_offline_line_and_nothing_runs_against_it(self):
        from dispatcher import install, sync, wtcap
        ran = []

        def fake(cmd, **kw):
            ran.append(cmd)
            if cmd[0] == 'ssh' and 'my-pc' in cmd:
                return NS(returncode=255, stdout='', stderr='ssh: connect to host 192.168.1.11 port 22: Connection refused')
            return NS(returncode=0, stdout='', stderr='')
        with mock.patch('subprocess.run', fake), mock.patch.object(sys, 'stderr') as err:
            off = reach.offline(self.config)
            written = ''.join(c.args[0] for c in err.write.call_args_list)
            self.assertEqual(off, {'my-pc': 'ssh refused'})
            self.assertEqual(written.count('offline'), 1)
            self.assertIn('my-pc offline: ssh refused', written)
            ran.clear()
            sync.run(self.config, skip=off)
            install.run(self.config, skip=off)
            self.assertEqual(sync.drift(self.config, off), [])
            with tempfile.TemporaryDirectory() as tmp:
                wtcap.run(self.config, Path(tmp), skip=off)
        self.assertFalse([c for c in ran if any('my-pc' in str(a) for a in c)])

    def test_it_takes_work_again_once_it_answers(self):
        answers = iter([255, 0])
        fake = lambda cmd, **kw: NS(returncode=next(answers) if 'my-pc' in cmd else 0, stdout='', stderr='Connection refused')
        with mock.patch.object(reach.subprocess, 'run', fake), mock.patch.object(sys, 'stderr'):
            self.assertIn('my-pc', reach.offline(self.config))
            self.assertNotIn('my-pc', reach.offline(self.config))


class Doctor(unittest.TestCase):
    def run_doctor(self, rc, out):
        config = three()
        with mock.patch.object(machines.subprocess, 'run', lambda cmd, **kw: NS(returncode=rc, stdout=out, stderr='no route')):
            return machines.report(config)

    def test_lists_every_machine(self):
        ok, lines = self.run_doctor(0, '')
        self.assertTrue(ok)
        self.assertEqual([l.split(':')[0] for l in lines], ['machine local', 'machine brother-vm', 'machine my-pc'])

    def test_names_what_is_missing(self):
        ok, lines = self.run_doctor(0, 'missing tool: pnpm\nmissing repo: ~/Workspace/kfc\nmissing auth: gh\n')
        self.assertFalse(ok)
        self.assertIn('machine my-pc: reachable, missing tool: pnpm', lines)
        self.assertIn('machine my-pc: reachable, missing repo: ~/Workspace/kfc', lines)

    def test_unreachable_is_a_line_not_a_crash(self):
        ok, lines = self.run_doctor(255, '')
        self.assertFalse(ok)
        self.assertTrue(any(l.startswith('machine my-pc: unreachable') for l in lines))


if __name__ == '__main__':
    unittest.main()


class Starting(unittest.TestCase):
    """Owner, 6 Dec 2026: with no worker cap one tick could start many workers before RAM rose; a worker still starting counts."""
    def test_workers_still_starting_count_against_the_gate(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(place.starting_rows(d), [])
            for _ in range(3):
                place.note_start(d, 'local', now=1000)
            place.note_start(d, 'brother-vm', now=1000)
            self.assertEqual(len(place.starting_rows(d, now=1100)), 4)
            self.assertEqual(place.starting_rows(d, now=1000 + place.STARTING_SECONDS + 1), [])
        mac = 'ALLOW target=local mem_used=14.0GB (max 18GB) cpu_idle=50%'
        self.assertTrue(place.with_starting(True, mac, 2)[0])
        self.assertFalse(place.with_starting(True, mac, 3)[0])
        vm = 'ALLOW target=brother-vm mem_free=30% (min 10%) cpu_idle=80%'
        self.assertTrue(place.with_starting(True, vm, 4)[0])
        self.assertFalse(place.with_starting(True, vm, 5)[0])
        self.assertEqual(place.with_starting(False, 'HOLD x', 0), (False, 'HOLD x'))


class NoCap(unittest.TestCase):
    def test_no_max_workers_means_open_while_the_gate_allows_and_prefers_the_less_busy_machine(self):
        readings = {'local': cap(40, None), 'brother-vm': cap(3, None)}
        self.assertTrue(readings['local'].open)
        self.assertEqual(place.place(task(), readings), 'brother-vm')
        self.assertEqual(place.place(task(), {'local': cap(40, None, allowed=False)}), place.HOLD)
