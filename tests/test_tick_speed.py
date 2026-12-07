"""sf#774 (ADR 0036, 0037, docs/tick-speed-design.md): the fast tick starts on the minute, housekeeping and the page keeper run beside it
as their own processes, each worker's state comes from the worker list the tick already read, every tick is timed, and a loop that stays
slow files one fix issue."""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatcher import askpage, fixes, gate, host, workers  # noqa: E402
from dispatcher.ledger import WorkerRef  # noqa: E402
from tests.test_dispatch_tracer import REPO, Dispatch, issue, worker_block  # noqa: E402
from tests.test_pagekeeper import FAKE, Page  # noqa: E402

ROWS = json.loads((ROOT / 'tests' / 'fixtures' / 'orca-worker-rows.json').read_text())     # real worker-list --full rows and worker-show
PRIMARY = 'ctx_abc123def456'


def dispatch_bin():
    loader = importlib.machinery.SourceFileLoader('dispatch_bin_774', str(ROOT / 'bin' / 'dispatch'))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('dispatch_bin_774', loader))
    loader.exec_module(mod)
    return mod


def ref(dispatch):
    return WorkerRef(dispatch=dispatch, run=None, machine='local', role='build', step='build')


def shown(dispatch) -> workers.Status:
    """What workers.status makes of the recorded worker-show answers for this dispatch (following handedOnTo), with no Orca."""
    answers = {d: json.dumps(v) for d, v in ROWS['show'].items()}
    with mock.patch.object(workers, '_orca', lambda cmd, machine='local': answers[cmd[cmd.index('--dispatch') + 1]]):
        return workers.status(ref(dispatch))


class Schedule(unittest.TestCase):
    def test_a_tick_that_fits_starts_the_next_one_a_minute_after_it_started(self):
        self.assertEqual(host.next_start(1000.0, 1050.0), 1060.0)
        self.assertEqual(host.next_start(1000.0, 1060.0), 1060.0)

    def test_a_tick_that_ran_over_gets_15_seconds_of_rest(self):
        self.assertEqual(host.next_start(1000.0, 1075.0), 1090.0)
        self.assertEqual(host.next_start(1000.0, 1061.0), 1076.0)


class Loop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        for k, v in (('ORCA_TERMINAL_HANDLE', 'term_x'),):
            os.environ[k] = v
            self.addCleanup(os.environ.pop, k, None)
        orig = host.bind_runs
        host.bind_runs = lambda config: []
        self.addCleanup(setattr, host, 'bind_runs', orig)

    def test_housekeeping_is_spawned_beside_the_ticks_and_the_wait_is_until_the_next_start(self):
        now = [0.0]
        slept, spawned = [], []

        def tick(config, state):
            now[0] += 20                      # each tick takes 20 s

        def sleep(seconds):
            slept.append(seconds)
            now[0] += seconds

        host.loop(None, self.state, tick, rounds=3, housekeeping_argv=['hk'], clock=lambda: now[0], sleep=sleep,
                  spawn=lambda name, state, argv: spawned.append((name, argv)) or True)
        self.assertEqual(spawned, [('housekeeping', ['hk'])])       # once in three minutes: it runs every 10
        self.assertEqual(slept, [40.0, 40.0])                       # until the next minute, never 60 s after the work
        self.assertEqual(now[0], 140.0)

    def test_housekeeping_comes_again_after_ten_minutes(self):
        now = [0.0]
        spawned = []

        def tick(config, state):
            now[0] += 100

        host.loop(None, self.state, tick, rounds=12, housekeeping_argv=['hk'], clock=lambda: now[0], sleep=lambda s: None,
                  spawn=lambda name, state, argv: spawned.append(name) or True)
        self.assertEqual(spawned.count('housekeeping'), 2)

    def test_the_page_keeper_runs_every_30_seconds_also_while_a_tick_runs(self):
        three = threading.Event()
        spawned = []

        def spawn(name, state, argv):
            spawned.append(name)
            if spawned.count('page-keeper') >= 3:
                three.set()
            return True

        def tick(config, state):
            self.assertTrue(three.wait(10), 'the keeper did not run while the tick ran')

        host.loop(None, self.state, tick, rounds=1, keeper_argv=['keep'], keep_every=0.01, clock=time.time, sleep=lambda s: None,
                  spawn=spawn)
        self.assertGreaterEqual(spawned.count('page-keeper'), 3)


class SpawnOnce(unittest.TestCase):
    def test_a_second_spawn_waits_while_the_first_child_holds_the_lock(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            ready, go = state / 'ready', state / 'go'
            os.mkfifo(ready)
            os.mkfifo(go)
            child = ('import fcntl, os, sys\n'
                     f'f = open({str(state / "housekeeping.lock")!r}, "a")\n'
                     'fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n'
                     f'open({str(ready)!r}, "w").close()\n'
                     f'open({str(go)!r}).read()\n'
                     'print("pgid", os.getpgid(0))\n')
            argv = [sys.executable, '-c', child]
            self.assertTrue(host.spawn_once('housekeeping', state, argv))
            open(ready).read()                                      # the child holds the lock now
            self.assertFalse(host.spawn_once('housekeeping', state, argv))
            open(go, 'w').close()
            host.CHILDREN['housekeeping'].wait(10)
            self.assertIn(f'pgid {os.getpgid(0)}', (state / 'housekeeping.log').read_text())   # in the loop's group (ADR 0035 sweep)
            os.unlink(ready)
            os.unlink(go)
            self.assertTrue(host.spawn_once('housekeeping', state, [sys.executable, '-c', 'pass']))
            host.CHILDREN['housekeeping'].wait(10)


class StatusFromRows(unittest.TestCase):
    def test_a_row_gives_the_status_worker_show_gives(self):
        rows = gate.flat_rows(ROWS['rows'])
        for dispatch in ROWS['show']:
            with self.subTest(dispatch=dispatch):
                self.assertEqual(workers.status_from_rows(ref(dispatch), rows), shown(dispatch))

    def test_handed_on_is_followed_through_the_rows(self):
        rows = gate.flat_rows(ROWS['rows'])
        got = workers.status_from_rows(ref('ctx_26181e7169f2'), rows)        # handed on three times
        self.assertEqual(got, shown('ctx_46c0ea95b3ec'))
        self.assertEqual(got.workspace, shown('ctx_26181e7169f2').workspace)

    def test_a_missing_row_or_a_row_without_stage_says_nothing(self):
        rows = gate.flat_rows(ROWS['rows'])
        self.assertIsNone(workers.status_from_rows(ref('ctx_000000000000'), rows))
        self.assertIsNone(workers.status_from_rows(ref('ctx_62493da7a4bc'), None))
        concise = [{'dispatchId': 'ctx_62493da7a4bc', 'state': 'ready', 'liveness': 'live'}]       # worker-list without --full
        self.assertIsNone(workers.status_from_rows(ref('ctx_62493da7a4bc'), concise))


class TickReadsRows(Dispatch):
    def thread_at_build(self):
        block = worker_block((PRIMARY, 'build', 'build'))
        block['body'] = block['body'].replace('{"pr": "https://x/pull/9"}', '{}')
        self.seed(issue(step='build', labels=['approved:grill'], extra=[block]))
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {PRIMARY: {'dispatchId': PRIMARY, 'runId': 'run_0123456789ab', 'state': 'ready',
                                                                         'stage': 'input_accepted', 'liveness': 'live', 'terminal': 'term_1'}}}
        self.state_file.write_text(json.dumps(db))

    def ticks(self):
        lines = (self.home / 'state' / 'wakeups.jsonl').read_text().splitlines()
        return [r for r in map(json.loads, lines) if r['kind'] == 'tick']

    def test_no_worker_show_when_every_worker_is_in_the_rows(self):
        self.thread_at_build()
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls('orca', 'orchestration', 'worker-show'), [])

    def test_every_tick_line_has_its_parts_and_the_gap(self):
        self.thread_at_build()
        self.run_cli('tick')
        self.run_cli('tick')
        first, second = self.ticks()
        self.assertEqual(set(second.get('parts') or {}), {'clicks', 'issues', 'rows', 'fold', 'tasks', 'waiting'})
        self.assertGreater(second['seconds'], 0)
        self.assertAlmostEqual(second['gap'], second['started'] - first['started'], places=3)
        self.assertIsNone(first.get('gap'))

    def test_the_tick_writes_the_open_tasks_and_leaves_the_pages_to_the_keeper(self):
        self.thread_at_build()
        d = dispatch_bin()
        env = {'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file), 'GOD_STATE_DIR': str(self.root / 'godstate')}
        from dispatcher import steps
        kept = []
        with mock.patch.dict(os.environ, env), mock.patch.object(d.pagekeeper, 'keep', lambda *a, **k: kept.append(a) or []):
            d.tick(steps.load_config(str(self.config)), self.home)
        self.assertEqual(kept, [])
        self.assertEqual(json.loads(askpage.waiting_file(self.home).read_text()).get('open_tasks'), [f'{REPO}#7'])


class KeepPages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='kp', dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.flags = self.root / 'flags'
        self.flags.mkdir()
        bin_ = self.root / 'bin'
        bin_.mkdir()
        for name in ('ssh', 'node'):
            (bin_ / name).write_text(FAKE)
            (bin_ / name).chmod(0o755)
        env = {'PATH': f'{bin_}:{os.environ["PATH"]}', 'KEEPER_FLAGS': str(self.flags), 'DISPATCH_NODE': str(bin_ / 'node'),
               'GRILL_WITH_UI': str(self.root / 'grill-with-ui'), 'DISPATCH_TUNNEL_DIR': str(self.root / 'tunnels')}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    def page(self, session):
        p = Page(self.flags, session, up=False)
        self.addCleanup(p.close)
        return p

    def test_keep_pages_serves_the_dead_pages_of_open_tasks_from_the_files_the_tick_wrote(self):
        open_page, closed_page = self.page('/s/open'), self.page('/s/closed')
        items = [{'key': f'grill:o/r#{n}', 'task': f'o/r#{n}', 'title': 't', 'what': 'w', 'url': p.url, 'session': p.session,
                  'machine': 'local'} for n, p in ((2, open_page), (3, closed_page))]
        askpage.write_waiting(self.state, items, now=1.0, open_tasks=['o/r#2'])
        d = dispatch_bin()
        code = d.main(['--state', str(self.state), 'keep-pages'])
        self.assertEqual(code, 0)
        after = {i['key']: i for i in json.loads(askpage.waiting_file(self.state).read_text())['items']}
        self.assertTrue(after['grill:o/r#2'].get('reachable'))
        self.assertNotIn('reachable', after['grill:o/r#3'])         # its task is closed: not the keeper's
        self.assertEqual(json.loads(askpage.waiting_file(self.state).read_text()).get('open_tasks'), ['o/r#2'])


def tick_line(started, gap, parts=None):
    return {'at': started, 'kind': 'tick', 'started': started, 'gap': gap, 'seconds': 50.0,
            'parts': parts or {'issues': 5.0, 'tasks': 40.0, 'rows': 1.0}}


class SlowLoop(Dispatch):
    def write_ticks(self, rows):
        path = self.home / 'state' / 'wakeups.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows))

    def check(self, now):
        d = dispatch_bin()
        from dispatcher import steps
        env = {'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file), 'GOD_STATE_DIR': str(self.root / 'godstate')}
        with mock.patch.dict(os.environ, env):
            d.slow_loop_check(steps.load_config(str(self.config)), self.home, now=now)

    def filed(self):
        return self.calls('gh', 'issue', 'create')

    def test_gaps_over_90_s_for_15_minutes_file_one_fix_issue_naming_the_slowest_part(self):
        self.seed()
        now = 10_000.0
        self.write_ticks([tick_line(now - 1000 + k * 120, 120.0) for k in range(9)])       # 120 s apart since 1000 s ago
        self.check(now)
        self.check(now)
        created = self.filed()
        self.assertEqual(len(created), 1)
        body = created[0][created[0].index('--body') + 1]
        self.assertIn(f'{fixes.MARK}slow-tick:tasks -->', body)

    def test_one_tick_on_time_inside_the_window_files_nothing(self):
        self.seed()
        now = 10_000.0
        rows = [tick_line(now - 1000 + k * 120, 120.0) for k in range(9)]
        rows[5]['gap'] = 60.0
        self.write_ticks(rows)
        self.check(now)
        self.assertEqual(self.filed(), [])

    def test_a_slow_spell_shorter_than_15_minutes_files_nothing(self):
        self.seed()
        now = 10_000.0
        self.write_ticks([tick_line(now - 3000 + k * 60, 60.0) for k in range(40)] + [tick_line(now - 500 + k * 120, 120.0) for k in range(4)])
        self.check(now)
        self.assertEqual(self.filed(), [])


class Stats(unittest.TestCase):
    def test_stats_show_the_slowest_parts_and_the_gap(self):
        with tempfile.TemporaryDirectory() as d:
            now = time.time()
            rows = [tick_line(now - 300, 60.0, {'issues': 2.0, 'tasks': 10.0}), tick_line(now - 200, 100.0, {'issues': 4.0, 'tasks': 30.0}),
                    tick_line(now - 100, 70.0, {'issues': 3.0, 'tasks': 20.0})]
            (Path(d) / 'state').mkdir()
            (Path(d) / 'state' / 'wakeups.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
            got = gate.stats(Path(d), 3600, now)
        self.assertEqual(got.get('slowest_parts'), {'tasks': {'median': 20.0, 'worst': 30.0}, 'issues': {'median': 3.0, 'worst': 4.0}})
        self.assertEqual(got.get('gap'), {'median': 70.0, 'worst': 100.0})


class Phases(unittest.TestCase):
    def test_parts_add_up_and_slow_tasks_are_kept(self):
        now = [0.0]
        p = gate.Phases(clock=lambda: now[0])
        with p.part('issues'):
            now[0] += 3
        with p.part('tasks'):
            now[0] += 4
        with p.part('issues'):
            now[0] += 1
        p.task('o/r#1', 2.5)
        p.task('o/r#2', 1.9)
        self.assertEqual(p.row(), {'parts': {'issues': 4.0, 'tasks': 4.0}, 'slow_tasks': {'o/r#1': 2.5}, 'seconds': 8.0})


class OutcomesBesideTheTick(unittest.TestCase):
    """Critic Must-Fix on #858: housekeeping (outcome.run, seconds of gh calls) now runs beside the tick, which notes merges into the
    same outcomes.json."""

    def test_a_merge_the_tick_notes_while_housekeeping_judges_is_kept(self):
        from dispatcher import outcome
        with tempfile.TemporaryDirectory() as d:
            state, now = Path(d), time.time()
            outcome.note_merge(state, 'o/r#1', 'o/r', '10', ['a.py'], 'code', False, now=now - 2 * 86400)    # its 1-day check is due

            def gh(*args):          # while housekeeping judges o/r#1, the tick merges o/r#2
                if 'o/r#2' not in outcome.load(state):
                    outcome.note_merge(state, 'o/r#2', 'o/r', '11', ['b.py'], 'code', False, now=now)
                return '{}' if 'view' in args else '[]'
            outcome.run(state, {}, lambda *a: None, lambda *a: None, now=now, gh=gh)
            kept = outcome.load(state)
        self.assertEqual(sorted(kept), ['o/r#1', 'o/r#2'])
        self.assertIn('1d', kept['o/r#1']['checks'])


if __name__ == '__main__':
    unittest.main()
