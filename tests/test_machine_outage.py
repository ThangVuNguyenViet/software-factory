"""sf#731 (ADR 0034, docs/machine-orca-outage-design.md): a machine whose Orca does not answer is waited out, never filed.

6 Dec 2026, 19:53 to 20:06: brother-vm's Orca stopped answering; each tick called worker-show there for every task, noted a resume and
then filed a fix issue: 8 issues (#720 to #731) in 13 minutes. Driven through bin/dispatch with the fake gh and Orca of
test_dispatch_tracer, plus the filing record (dispatcher/fixes.py) and placement (dispatcher/place.py) at their own seams, and the
checked model tests/models/machine-outage/Proposed.tla replayed through the tick."""

import json
import os
import subprocess
import sys
from dataclasses import replace
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import fixes, ledger, place, reach, route, steps, workers  # noqa: E402
from test_dispatch_tracer import Dispatch, issue  # noqa: E402
from test_lifecycle_model import STATECHART, tools  # noqa: E402

RUN = 'run_0123456789ab'
DOWN = 'remote_runtime_unavailable: Could not connect to the remote Orca runtime.'      # the 6 Dec 2026 message
MODEL = ROOT / 'tests' / 'models' / 'machine-outage'


class World(Dispatch):
    """Tasks whose workers run on a machine, and Orca answering or not (helpers only)."""

    def task(self, number, machine):
        ctx = f'ctx_aaaaaaaa{number:04d}'
        ref = {'dispatch': ctx, 'run': RUN, 'machine': machine, 'role': 'grill', 'step': 'grill', 'sent': ['grill']}
        block = {'body': ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': [ref], 'artifacts': {}}) + '\n```',
                 'url': f'https://x/issues/{number}#issuecomment-{number}1'}
        return issue(number=number, step='grill', title=f'Task {number}', extra=[block]), ctx

    def world(self, *machines, fail=None):
        made = [self.task(7 + i, m) for i, m in enumerate(machines)]
        self.seed(*[i for i, _ in made])
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {ctx: {'dispatchId': ctx, 'runId': RUN, 'liveness': 'live', 'state': 'ready',
                                                                     'stage': 'input_accepted', 'terminal': 'term_x'} for _, ctx in made}}
        if fail:
            db['orca']['fail'] = {'worker-show': [fail] * 40}
        self.state_file.write_text(json.dumps(db))

    def answer(self):
        db = self.db()
        db['orca'].pop('fail', None)
        self.state_file.write_text(json.dumps(db))

    def shows(self, machine):
        return [c for c in self.calls('orca', 'orchestration', 'worker-show') if machine in c]

    def notes(self):
        return [c['body'] for i in self.db()['issues'] for c in i['comments'] if 'resumed-' in c['body']]

    def waits(self, done, number):
        return [a for a in self.actions(done) if a.get('task', '').endswith(f'#{number}') and a['action'] == 'wait']

    def outage_lines(self):
        try:
            items = json.loads((self.home / 'waiting.json').read_text())['items']
        except (OSError, ValueError):
            return []
        return [i for i in items if i['key'].startswith('outage:')]

    def down_since(self, minutes_ago, machine='brother-vm'):
        mark = self.home / 'unreachable' / f'{machine}.since'
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(str(time.time() - minutes_ago * 60))



class Outage(World):
    # Test plan 1: the regression from the 6 Dec log
    def test_two_tasks_on_a_down_machine_wait_over_two_ticks_with_one_call_to_it_per_tick_and_nothing_filed(self):
        self.world('brother-vm', 'brother-vm', fail=DOWN)
        for n in range(2):
            before = len(self.shows('brother-vm'))
            done = self.run_cli('tick')
            self.assertEqual(len(self.shows('brother-vm')) - before, 1, f'tick {n + 1}: {done.stderr[-2000:]}')
            self.assertTrue(self.waits(done, 7) and self.waits(done, 8), done.stdout)
        self.assertEqual(self.calls('gh', 'issue', 'create'), [])
        self.assertEqual(self.notes(), [])

    # Test plan 2: the other outage messages
    def test_a_timeout_or_a_closed_connection_is_an_outage_too(self):
        for message in ('runtime_timeout: The remote Orca runtime did not answer in time.',
                        'Remote Orca runtime closed the connection.'):
            with self.subTest(message=message):
                self.world('brother-vm', fail=message)
                done = self.run_cli('tick')
                self.assertEqual(self.calls('gh', 'issue', 'create'), [], done.stderr[-2000:])
                self.assertEqual(self.notes(), [])
                self.assertTrue(self.waits(done, 7), done.stdout)

    # Test plan 3: the Mac's own Orca failing is a real failure
    def test_a_local_orca_error_takes_the_fix_path(self):
        self.world('local', fail=DOWN)
        done = self.run_cli('tick')
        self.assertIn('"fix-resume"', done.stderr + done.stdout)
        self.assertEqual(len(self.notes()), 1)

    # Test plan 4: the owner hears after 30 minutes, and the line clears itself
    def test_after_thirty_minutes_down_one_waiting_line_that_goes_when_the_machine_answers(self):
        self.world('brother-vm', 'brother-vm', fail=DOWN)
        self.down_since(29)
        self.run_cli('tick')
        self.assertEqual(self.outage_lines(), [])
        self.down_since(31)
        done = self.run_cli('tick')
        lines = self.outage_lines()
        self.assertEqual(len(lines), 1, done.stderr[-2000:])
        self.assertIn('brother-vm', lines[0]['title'])
        self.assertIn('2 tasks wait', lines[0]['what'])
        self.answer()
        self.run_cli('tick')
        self.assertEqual(self.outage_lines(), [])
        self.assertFalse((self.home / 'unreachable' / 'brother-vm.since').exists())


class NewWorkWhileDown(World):
    """8 Dec 2026: brother-vm's Orca stopped answering and every tick raised MachineDown from the intake's look at the open design
    sessions (worker-show --environment brother-vm), before any task was ticked; `dispatch route --to new` raised the same. The look
    happens outside the per-task wait of sf#731, so the down machine must be a fact there too, never an exception."""

    def seeded(self, answer):
        self.world('brother-vm', 'local')        # #7: an open design session on brother-vm; #8 on the Mac
        db = self.db()
        db['orca']['down'] = {'brother-vm': DOWN}
        db['issues'].append(issue(number=20, title='Scout misses the shop logo', body='From: retro:x#1\nThe scout skips the logo.'))
        db['classifier_answer'] = answer
        self.state_file.write_text(json.dumps(db))

    def test_a_new_issue_is_routed_and_the_tick_finishes_with_a_design_session_on_a_down_machine(self):
        self.seeded('{"to": "new", "why": "its own design"}')
        done = self.run_cli('tick')
        self.assertNotIn('MachineDown', done.stderr, done.stderr[-2000:])
        self.assertTrue(self.waits(done, 7), done.stdout)                       # its task waits
        self.assertTrue([a for a in self.actions(done) if a.get('task', '').endswith('#8')], done.stdout)     # the Mac's task ticks
        self.assertEqual([r['to'] for r in route.load(self.home)], ['new'])     # the new issue is routed
        facts = route.load(self.home)[0]['facts']
        self.assertEqual([(f['issue'], f['machine_down']) for f in facts if f['machine'] == 'brother-vm'], [(7, True)])
        self.assertEqual(self.calls('gh', 'issue', 'create'), [])

    def test_intake_never_sends_an_idea_into_a_session_on_a_down_machine(self):
        self.seeded('{"to": 7, "why": "the scout is part of it"}')
        done = self.run_cli('tick')
        self.assertNotIn('MachineDown', done.stderr, done.stderr[-2000:])
        self.assertFalse(next(i for i in self.db()['issues'] if i['number'] == 20).get('closed'), done.stdout)

    def test_route_new_and_sessions_answer_with_the_machine_down(self):
        self.seeded('{"to": "new", "why": "x"}')
        done = self.run_cli('route', 'test', '--repo', 'acme/app', '--to', 'new', '--why', 'test', '--from', 'GOD chat')
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertTrue(json.loads(done.stdout)['ok'])
        done = self.run_cli('sessions', '--open', '--repo', 'acme/app')
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertEqual([d['machine_down'] for d in json.loads(done.stdout)['design'] if d['issue'] == 7], [True])

    def test_route_into_a_session_on_a_down_machine_says_so(self):
        self.seeded('{"to": "new", "why": "x"}')
        done = self.run_cli('route', 'test', '--repo', 'acme/app', '--to', '7', '--why', 'test', '--from', 'GOD chat')
        self.assertEqual(done.returncode, 1, done.stderr[-2000:])
        self.assertIn('brother-vm', json.loads(done.stdout)['error'])
        self.assertEqual([c for i in self.db()['issues'] if i['number'] == 7 for c in i['comments'] if 'test' in c['body']], [])


class Placement(unittest.TestCase):
    """Test plan 5: placement skips a machine Orca marked down, not only one ssh cannot reach."""

    def setUp(self):
        reach.forget()
        self.addCleanup(reach.forget)
        config = steps.load_config(ROOT / 'dispatcher.yaml')       # the Mac only since ADR 0046; brother-vm is added back here
        self.config = replace(config, machines={**config.machines, 'brother-vm': config.machines['local']})

    def test_a_machine_whose_orca_is_down_is_not_open(self):
        ssh = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(reach.subprocess, 'run', lambda cmd, **kw: ssh.append(cmd) or NS(returncode=0, stdout='', stderr='')), \
                mock.patch.object(place.spill, 'ask_gate', lambda gate, name: (True, f'ALLOW {name}')), mock.patch.object(sys, 'stderr'):
            reach.mark_down('brother-vm', DOWN, Path(tmp))
            got = place.read(self.config, [], Path(tmp))
        self.assertFalse(got['brother-vm'].open)
        self.assertTrue(got['local'].open)

    def test_a_machine_ssh_cannot_reach_keeps_its_waiting_line(self):
        # critic of #779: with ssh down too, a tick whose probe ran first makes no Orca call there, and the line must stay
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sys, 'stderr'), \
                mock.patch.object(reach.subprocess, 'run', lambda cmd, **kw: NS(returncode=255, stdout='', stderr='timed out')):
            mark = Path(tmp) / 'unreachable' / 'brother-vm.since'
            mark.parent.mkdir(parents=True)
            mark.write_text(str(time.time() - 40 * 60))
            reach.probe('brother-vm')
            got = reach.outages(Path(tmp), tasks={'brother-vm': 2})
        self.assertEqual([(o['machine'], o['tasks']) for o in got], [('brother-vm', 2)])

    def test_orca_marks_the_machine_down_from_an_environment_call_only(self):
        fail = lambda cmd, **kw: NS(returncode=1, stdout='', stderr=DOWN)
        with mock.patch.object(workers.subprocess, 'run', fail), mock.patch.object(sys, 'stderr'):
            with self.assertRaises(workers.MachineDown) as got:
                workers.status(ledger.WorkerRef('ctx_1', RUN, 'brother-vm', 'grill', 'grill'))
            self.assertEqual(got.exception.machine, 'brother-vm')
            with self.assertRaises(workers.OrcaError) as local:
                workers.status(ledger.WorkerRef('ctx_2', RUN, 'local', 'grill', 'grill'))
            self.assertNotIsInstance(local.exception, workers.MachineDown)
        self.assertTrue(reach.down('brother-vm'))
        self.assertFalse(reach.down('local'))


class Filing(unittest.TestCase):
    """Test plan 6: one failure files at most one fix issue a day, from the dispatcher's own record, whatever GitHub's search shows."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.created = []

    def gh(self, *args):
        if args[:2] == ('issue', 'create'):
            self.created.append(args)
            return f'https://github.com/x/issues/{900 + len(self.created)}\n'
        return '[]' if args[:2] == ('issue', 'list') else ''      # a lagging search: the new issue is not listed yet

    def file(self, at):
        failure = fixes.tick_error('OrcaError: worker-show failed')
        with mock.patch.object(ledger, 'gh', self.gh), mock.patch.object(ledger, 'ensure_label', lambda *a: None), \
                mock.patch.object(fixes.time, 'time', lambda: at):
            return fixes.file('o/sf', failure, 'log', 'o/sf#1', state=self.state)

    def test_the_same_failure_twice_with_a_lagging_search_files_once(self):
        self.assertEqual(self.file(1000.0), (901, 'filed'))
        self.assertEqual(self.file(1007.0), (901, 'known'))
        self.assertEqual(len(self.created), 1)

    def test_the_same_failure_a_day_later_files_again(self):
        self.file(1000.0)
        self.assertEqual(self.file(1000.0 + 25 * 3600), (902, 'filed'))


def checked(name):
    cache = checked.__dict__.setdefault('runs', {})
    if name not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the machine-outage model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix=f'machine-outage-{name}-')) / 'chart'
        env = dict(os.environ, TLA2TOOLS=str(jar), JAVA=java)
        view = MODEL / ('view.mjs' if name == 'Proposed' else 'today-view.mjs')
        done = subprocess.run([str(STATECHART), str(MODEL / f'{name}.tla'), '--config', str(MODEL / f'{name}.cfg'), '--view', str(view),
                               '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        cache[name] = (done.returncode, out, done.stdout + done.stderr)
    return cache[name]


class Model(unittest.TestCase):
    """Test plan 7: TLC on the model, each action's code, and every path of Proposed replayed through the tick."""

    def test_the_rules_hold_proposed_and_today_breaks_outage_never_files(self):
        code, _, printed = checked('Proposed')
        self.assertEqual(code, 0, printed)
        held = printed.split('## Rules that hold')[1]
        for rule in ('OutageNeverFiles', 'OwnerHearsAfterNotice', 'LineOnlyWhileDown'):
            self.assertIn(rule, held)
        _, _, printed = checked('Today')
        self.assertIn('## OutageNeverFiles breaks', printed)

    def test_every_function_that_marks_a_machine_down_or_up_is_in_the_model(self):
        _, out, printed = checked('Proposed')
        done = subprocess.run([str(STATECHART), 'handlers', str(out / 'model.json'), '--root', str(ROOT), '--writes',
                               r'reach\.(mark_down|back_up|outages)\(', 'bin/dispatch', 'dispatcher/workers.py', 'dispatcher/reach.py'],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class Replay(World):
    """Each path of Proposed's paths.json ends in a state (machine up or down, minutes down in 15-minute ticks, the line shown); the
    tick, given that world, ends with the same line and files nothing."""

    def test_every_path_ends_where_the_model_does(self):
        code, out, printed = checked('Proposed')
        self.assertEqual(code, 0, printed)
        paths = json.loads((out / 'paths.json').read_text())
        self.assertTrue(paths)
        for k, path in enumerate(paths):
            end = path['steps'][-1]['state']
            with self.subTest(path=[s['action'] for s in path['steps']]):
                self.home = self.root / f'god-{k}'      # a fresh dispatcher state per path: no gate cache skips the task
                self.world('brother-vm', fail=DOWN if end['vm'] == 'down' else None)
                if end['vm'] == 'down':
                    self.down_since(end['minutes'] * 15 + 0.1)
                done = self.run_cli('tick')
                self.assertEqual(bool(self.outage_lines()), end['line'], done.stderr[-1500:])
                self.assertEqual(self.calls('gh', 'issue', 'create'), [])


if __name__ == '__main__':
    unittest.main()
