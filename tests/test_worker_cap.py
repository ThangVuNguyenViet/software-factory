"""T-72 control 2: at most 4 running workers per repo, at most 3 on the Mac under 3 GB free; an extra start is queued, not refused, and
starts in order when a slot frees. Panes and memory are injected; the launch goes through a fake runpane."""

import json
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import proposals
import worker_cap
import workers

FAKE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    args = [a for a in sys.argv[1:] if a != '--json']
    with open(os.environ['FAKE_LOG'], 'a') as out:
        out.write(json.dumps(args) + '\\n')
    state = json.load(open(os.environ['FAKE_PANES']))
    if args[:2] == ['panes', 'list']:
        print(json.dumps({'ok': True, 'panes': state}))
    elif args[:2] == ['profiles', 'launch']:
        n = sum(1 for l in open(os.environ['FAKE_LOG']) if '"profiles", "launch"' in l)
        print(json.dumps({'ok': True, 'run': {'id': f'run-{n}', 'paneId': f'pane-{n}', 'sessionId': 's'}}))
    else:
        print(json.dumps({'ok': True}))
""")


def pane(repo, status='running', agent='active'):
    return {'id': os.urandom(3).hex(), 'repoName': repo, 'status': status, 'agentStatus': agent}


class Rules(unittest.TestCase):
    def test_running_is_a_live_tab_whose_agent_is_not_idle(self):
        panes = [pane('r'), pane('r', agent='idle'), pane('r', status='stopped'), pane('r')]
        self.assertEqual(len(worker_cap.running(panes)), 2)

    def test_a_fifth_worker_in_one_repo_has_no_room_a_fourth_does(self):
        four = [pane('a') for _ in range(4)]
        self.assertTrue(worker_cap.room('a', four[:3], 16.0))
        self.assertFalse(worker_cap.room('a', four, 16.0))
        self.assertTrue(worker_cap.room('b', four, 16.0), 'another repo has its own four')

    def test_the_repo_may_be_named_by_its_folder_path(self):
        self.assertFalse(worker_cap.room('/w/software-factory', [pane('software-factory') for _ in range(4)], 16.0))

    def test_under_3_gb_free_the_mac_runs_three_across_repos(self):
        panes = [pane('a'), pane('b'), pane('c')]
        self.assertFalse(worker_cap.room('d', panes, 2.9))
        self.assertTrue(worker_cap.room('d', panes, 3.0), '3 GB free lifts the Mac cap')
        self.assertTrue(worker_cap.room('d', panes[:2], 2.9))
        self.assertTrue(worker_cap.room('d', panes, None), 'an unreadable memory reading caps nothing')

    def test_the_caps_come_from_the_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'limits.json'
            path.write_text(json.dumps({'workers': {'per_repo': 1}}))
            cfg = worker_cap.limits(path)
        self.assertEqual((cfg['per_repo'], cfg['mac_when_low_memory']), (1, 3))
        self.assertEqual(worker_cap.limits()['per_repo'], 4)

    def test_free_memory_reads_vm_stat_free_plus_inactive_pages(self):
        out = 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:   65536.\nPages inactive:   65536.\nPages speculative:   0.\n'
        got = worker_cap.free_memory_gb(lambda *a, **k: mock.Mock(stdout=out))
        self.assertAlmostEqual(got, 2.0)


class Launch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'runpane'
        self.bin.write_text(FAKE)
        self.bin.chmod(0o755)
        self.panes = self.root / 'panes.json'
        self.panes.write_text('[]')
        self.log = self.root / 'log'
        env = mock.patch.dict(os.environ, {'FAKE_LOG': str(self.log), 'FAKE_PANES': str(self.panes), 'SF_WORKER_QUEUE': str(self.root / 'q.json'),
                                           'SF_APPROVALS_DIR': str(self.root / 'approvals')})  # fmt: skip
        env.start()
        self.addCleanup(env.stop)
        mem = mock.patch.object(worker_cap, 'free_memory_gb', lambda *a, **k: 16.0)
        mem.start()
        self.addCleanup(mem.stop)
        self.n = 0

    def start(self, repo='sf'):
        self.n += 1
        stream = f'o/r#{self.n}'
        ok = proposals.from_answer(stream, stream, 'yes', 'test', 'now', 'you', 'test')['id']
        return workers.launch(str(self.bin), 'sf-ticket', f'job {self.n}', approval=ok, workstream=stream, repo=repo)

    def launched(self):
        return [json.loads(line) for line in self.log.read_text().splitlines() if '"profiles", "launch"' in line]

    def set_panes(self, panes):
        self.panes.write_text(json.dumps(panes))

    def test_the_fifth_start_queues_and_starts_when_one_ends_in_order(self):
        results = []
        for _ in range(4):
            result, _ = self.start()
            results.append(result)
            self.set_panes([pane('sf') for _ in range(len(self.launched()))])
        self.assertEqual(len(self.launched()), 4)
        fifth, done = self.start()
        sixth, _ = self.start()
        self.assertEqual((fifth['queued'], fifth['position'], sixth['position']), (True, 1, 2))
        self.assertEqual(done.returncode, 0, 'queued, not refused')
        self.assertEqual(len(self.launched()), 4)
        self.assertEqual(workers.drain_queue(str(self.bin)), [], 'all four still run')
        self.set_panes([pane('sf'), pane('sf'), pane('sf'), pane('sf', agent='idle')])
        started = workers.drain_queue(str(self.bin))
        self.assertEqual(len(started), 1, 'one slot freed, one start')
        self.assertEqual([a[a.index('--prompt') + 1].split('\n')[0] for a in self.launched()][-1], 'job 5')
        self.assertEqual(len(worker_cap.Queue(worker_cap.state_path()).entries()), 1)
        self.set_panes([pane('sf') for _ in range(3)])
        workers.drain_queue(str(self.bin))
        self.assertEqual([a[a.index('--prompt') + 1].split('\n')[0] for a in self.launched()][-1], 'job 6')

    def test_a_new_start_never_jumps_the_queue(self):
        self.set_panes([pane('sf') for _ in range(4)])
        self.start()
        self.set_panes([pane('sf') for _ in range(3)])
        later, _ = self.start()
        self.assertTrue(later['queued'], 'a slot is free but an older start waits in this repo')
        self.assertEqual(len(self.launched()), 0)
        workers.drain_queue(str(self.bin))
        self.assertEqual(len(self.launched()), 1)

    def test_under_3_gb_free_the_mac_cap_queues_across_repos(self):
        self.set_panes([pane('a'), pane('b'), pane('c')])
        with mock.patch.object(worker_cap, 'free_memory_gb', lambda *a, **k: 2.0):
            result, _ = self.start('d')
        self.assertTrue(result['queued'])
        self.assertEqual(self.launched(), [])
        result, _ = self.start('d')  # memory is back
        self.assertTrue(result['queued'], 'the older start of this repo goes first')
        self.assertEqual(len(workers.drain_queue(str(self.bin))), 2)

    def test_an_unreadable_pane_never_stops_a_start(self):
        self.panes.write_text('not json')
        result, _ = self.start()
        self.assertNotIn('queued', result)
        self.assertEqual(len(self.launched()), 1)


if __name__ == '__main__':
    unittest.main()
