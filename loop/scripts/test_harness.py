"""The loop starts work through any harness (harness.py): ao, claude-project and none, and a harness that cannot be reached degrades the
run to propose-only with one line. No test reads or starts a real AO session: `ao` is never on PATH here, LOOP_AO names a stub or
nothing, and the start queue lives in a temporary SHIP_LEDGER_DIR."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import harness
import launch

HERE = Path(__file__).resolve().parent
SOURCES = {
    'hackathon': {'project': 'hackathon', 'checkout': '~/Workspace/hackathon', 'remote': 'https://github.com/o/hackathon', 'trackers': []},
    'software-factory': {'project': 'software-factory', 'trackers': []},
}
# Records each call in $AO_CALLS and answers `session ls --json` from $AO_SESSIONS, like the real CLI would.
STUB_AO = """#!/bin/sh
echo "$@" >> "$AO_CALLS"
if [ "$1 $2" = "session ls" ]; then cat "$AO_SESSIONS"; exit 0; fi
if [ "$1" = "spawn" ]; then echo "Spawned stub-1"; exit 0; fi
exit 1
"""
saved_env = None
folder = None


def setUpModule():
    global saved_env, folder
    saved_env = dict(os.environ)
    folder = tempfile.TemporaryDirectory()
    os.environ['SHIP_LEDGER_DIR'] = str(Path(folder.name, 'ledger'))
    os.environ['LOOP_AO'] = '/nonexistent/ao'
    os.environ['SDLC_CHECK'] = 'true'  # every ticket here passes `bin/sdlc check --gate start`; the gate's own tests say otherwise
    os.environ['PATH'] = os.pathsep.join(d for d in os.environ['PATH'].split(os.pathsep) if not Path(d, 'ao').exists())
    os.environ.pop('SF_HARNESS', None)


def tearDownModule():
    os.environ.clear()
    os.environ.update(saved_env)
    folder.cleanup()


def ticket(number, repo='hackathon'):
    return {
        'step': 'start',
        'template': 'assets/start.md',
        'ticket': {'source': 'github', 'repo': repo, 'number': number, 'title': f'T{number}', 'path': f'u/{number}'},
    }


def spec_with(use, launch_on=True):
    spec = launch.load_spec()
    return {**spec, 'autostart': {**spec['autostart'], 'launch': launch_on}, 'harness': {**spec.get('harness', {}), 'use': use}}


class Base(unittest.TestCase):
    def setUp(self):
        self.ledger = Path(tempfile.mkdtemp(dir=folder.name))
        patcher = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': str(self.ledger)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.queue = self.ledger / 'loop'

    def dispatch(self, tasks, proposal=()):
        launch.LOOP.mkdir(parents=True, exist_ok=True)
        path = launch.LOOP / 'dispatch.json'
        saved = path.read_text() if path.exists() else None
        path.write_text(json.dumps({'tasks': tasks, 'proposal': list(proposal)}))
        self.addCleanup(lambda: path.write_text(saved) if saved is not None else path.unlink())

    def stub_ao(self, sessions):
        bin_dir = Path(tempfile.mkdtemp(dir=folder.name))
        ao = bin_dir / 'ao'
        ao.write_text(STUB_AO)
        ao.chmod(ao.stat().st_mode | stat.S_IEXEC)
        (bin_dir / 'sessions.json').write_text(json.dumps({'data': sessions}))
        patcher = mock.patch.dict(
            os.environ, {'LOOP_AO': str(ao), 'AO_CALLS': str(bin_dir / 'calls'), 'AO_SESSIONS': str(bin_dir / 'sessions.json')}
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return bin_dir / 'calls'


class Which(Base):
    def test_the_environment_wins_then_this_macs_file_then_loop_yaml(self):
        spec = {'harness': {'use': 'claude-project'}}
        self.assertEqual(harness.which(spec, {'SHIP_LEDGER_DIR': str(self.ledger)}), ('claude-project', 'loop.yaml harness.use'))
        self.queue.mkdir(parents=True)
        (self.queue / 'harness').write_text('ao\n')
        self.assertEqual(harness.which(spec, {'SHIP_LEDGER_DIR': str(self.ledger)})[0], 'ao')
        self.assertEqual(harness.which(spec, {'SHIP_LEDGER_DIR': str(self.ledger), 'SF_HARNESS': 'none'}), ('none', 'SF_HARNESS'))
        self.assertEqual(harness.which({}, {'SHIP_LEDGER_DIR': str(self.ledger / 'absent')})[0], 'none')

    def test_an_unknown_harness_is_refused_by_name(self):
        with self.assertRaises(SystemExit) as refused:
            harness.which({}, {'SF_HARNESS': 'tmux'})
        self.assertIn('ao, claude-project, none', str(refused.exception))

    def test_the_repository_default_is_the_claude_project_coordinator(self):
        self.assertEqual(launch.load_spec()['harness']['use'], 'claude-project')


class AoHarness(Base):
    def test_the_owners_start_spawns_through_ao_and_reads_its_sessions_first(self):
        calls = self.stub_ao([{'id': 'h-1', 'projectId': 'hackathon', 'issueId': '7', 'displayName': 'x'}])
        self.dispatch([ticket(7), ticket(8)])
        adapter = harness.chosen(spec_with('ao'), capacity=lambda project: None, queue=lambda command: command)
        done = launch.launch(owner=True, sources=SOURCES, harness=adapter, spec=spec_with('ao'))
        self.assertEqual((done['harness'], done['launched'], done['already_running']), ('ao', ['hackathon#8'], ['hackathon#7']))
        lines = calls.read_text().splitlines()
        self.assertEqual(lines[0], 'session ls --json')
        self.assertTrue(lines[1].startswith('spawn --project hackathon --issue 8 --name hackathon#8: T8'), lines[1])
        self.assertFalse(self.queue.exists(), 'ao writes no start queue')


class ClaudeProjectHarness(Base):
    def test_a_start_is_a_request_in_the_queue_and_the_startable_list_is_written(self):
        self.dispatch([ticket(433), ticket(9, 'software-factory')], proposal=[{'repo': 'hackathon', 'number': 433, 'title': 'T433'}])
        done = launch.launch(owner=True, sources=SOURCES, spec=spec_with('claude-project'))
        self.assertEqual((done['harness'], done['launched']), ('claude-project', ['hackathon#433', 'software-factory#9']))
        startable = json.loads((self.queue / 'startable.json').read_text())
        self.assertEqual((startable['harness'], startable['startable'][0]['number']), ('claude-project', 433))
        requests = [json.loads(line) for line in (self.queue / 'start-requests.jsonl').read_text().splitlines()]
        first = requests[0]
        self.assertEqual(
            (first['key'], first['state'], first['by'], first['project']), ('hackathon#433', 'requested', 'owner', 'hackathon')
        )
        self.assertEqual(first['checkout'], str(Path('~/Workspace/hackathon').expanduser()))
        self.assertIn('"number": 433', first['prompt'])
        self.assertEqual(requests[1]['checkout'], str(launch.ROOT))

    def test_a_request_takes_room_until_the_coordinator_marks_it_done(self):
        self.dispatch([ticket(1), ticket(2)])
        launch.launch(owner=True, sources=SOURCES, spec=spec_with('claude-project'))
        again = launch.launch(owner=True, sources=SOURCES, spec=spec_with('claude-project'))
        self.assertEqual((again['launched'], again['already_running']), ([], ['hackathon#1', 'hackathon#2']), 'never requested twice')
        queue = harness.ClaudeProject()
        self.assertEqual((queue.running(), queue.taken()), ([], ['hackathon#1', 'hackathon#2']), 'requested: still proposed, but taken')
        queue.mark('hackathon#1', 'started')
        self.assertEqual((queue.running(), queue.taken()), (['hackathon#1'], ['hackathon#1', 'hackathon#2']))
        queue.mark('hackathon#1', 'done')
        self.assertEqual((queue.running(), queue.taken()), ([], ['hackathon#2']))
        with self.assertRaises(SystemExit):
            queue.mark('hackathon#99', 'done')
        third = launch.launch(owner=True, sources=SOURCES, spec=spec_with('claude-project'))
        self.assertEqual(third['launched'], ['hackathon#1'], 'a done request can be asked for again')

    def test_autostart_requests_only_what_the_room_leaves(self):
        self.dispatch([ticket(n) for n in range(1, 7)])
        done = launch.launch(sources=SOURCES, spec=spec_with('claude-project'))
        self.assertEqual(len(done['launched']), launch.max_running(spec_with('claude-project')['autostart']))

    def test_a_requested_ticket_stays_on_the_owners_list_until_the_coordinator_starts_it(self):
        self.dispatch([ticket(1)])
        launch.launch(owner=True, sources=SOURCES, spec=spec_with('claude-project'))
        # sweep.py reads `running`: the proposal keeps the ticket and the list does not call it running
        self.assertEqual(harness.chosen(spec_with('claude-project')).running(SOURCES), [])
        again = launch.launch(sources=SOURCES, spec=spec_with('claude-project'))
        self.assertEqual((again['launched'], again['already_running']), ([], ['hackathon#1']))

    def test_the_owners_start_and_a_dry_run_leave_the_last_startable_list_alone(self):
        self.dispatch([ticket(1)], proposal=[{'repo': 'hackathon', 'number': 1}])
        launch.launch(sources=SOURCES, spec=spec_with('claude-project', launch_on=False))
        before = (self.queue / 'startable.json').read_text()
        launch.LOOP.joinpath('dispatch.json').write_text(json.dumps({'tasks': [ticket(1)]}))  # run_loop --start writes tasks only
        launch.launch(owner=True, sources=SOURCES, spec=spec_with('claude-project'), dry_run=True)
        launch.launch(owner=True, sources=SOURCES, spec=spec_with('claude-project'))
        self.assertEqual((self.queue / 'startable.json').read_text(), before)

    def test_the_startable_list_is_written_even_while_autostart_is_off(self):
        self.dispatch([ticket(1)], proposal=[{'repo': 'hackathon', 'number': 1}])
        done = launch.launch(sources=SOURCES, spec=spec_with('claude-project', launch_on=False))
        self.assertTrue(done['off'])
        self.assertTrue((self.queue / 'startable.json').exists())
        self.assertFalse((self.queue / 'start-requests.jsonl').exists())

    def test_the_cli_marks_a_request(self):
        self.dispatch([ticket(5)])
        launch.launch(owner=True, sources=SOURCES, spec=spec_with('claude-project'))
        env = {**os.environ, 'SHIP_LEDGER_DIR': str(self.ledger)}
        marked = subprocess.run(
            [sys.executable, str(HERE / 'harness.py'), 'mark', 'hackathon#5', 'done'], text=True, capture_output=True, env=env
        )
        self.assertEqual(marked.returncode, 0, marked.stderr)
        pending = subprocess.run([sys.executable, str(HERE / 'harness.py'), 'pending'], text=True, capture_output=True, env=env)
        self.assertEqual(json.loads(pending.stdout), [])


class NoneHarness(Base):
    def test_none_only_proposes_and_says_nothing_is_wrong(self):
        self.dispatch([ticket(1)])
        done = launch.launch(owner=True, sources=SOURCES, spec=spec_with('none'))
        self.assertEqual((done['launched'], done['would_launch'], done['propose_only']), ([], ['hackathon#1'], True))
        self.assertNotIn('note', done)
        self.assertFalse(self.queue.exists())


class Unreachable(Base):
    def run_launch(self, env):
        return subprocess.run(
            [sys.executable, str(HERE / 'launch.py'), '--owner'],
            text=True,
            capture_output=True,
            env={**os.environ, 'SHIP_LEDGER_DIR': str(self.ledger), **env},
            cwd=HERE,
        )

    def test_an_ao_that_cannot_be_read_degrades_to_propose_only_with_one_line(self):
        self.dispatch([ticket(1)])
        done = self.run_launch({'SF_HARNESS': 'ao', 'LOOP_AO': '/nonexistent/ao'})
        self.assertEqual(done.returncode, 0, done.stderr)
        outcome = json.loads(done.stdout)
        self.assertEqual((outcome['launched'], outcome['propose_only'], outcome['would_launch']), ([], True, ['hackathon#1']))
        self.assertEqual(done.stderr.strip().splitlines(), [outcome['note']])
        self.assertIn('the ao harness could not be reached', outcome['note'])

    def test_a_start_queue_that_cannot_be_written_degrades_too(self):
        self.dispatch([ticket(1)])
        self.ledger.joinpath('loop').write_text('a file where the queue folder should be')
        done = self.run_launch({'SF_HARNESS': 'claude-project'})
        self.assertEqual(done.returncode, 0, done.stderr)
        outcome = json.loads(done.stdout)
        self.assertTrue(outcome['propose_only'])
        self.assertEqual(len(done.stderr.strip().splitlines()), 1)

    def test_an_ao_that_vanishes_before_the_spawn_stops_starting_and_keeps_what_started(self):
        self.dispatch([ticket(1), ticket(2)])
        answers = iter([SimpleNamespace(returncode=0, stdout='Spawned', stderr='')])

        def spawn(command):
            try:
                return next(answers)
            except StopIteration:
                raise FileNotFoundError('ao') from None

        adapter = harness.Ao(sessions=[], capacity=lambda project: None, spawn=spawn)
        with mock.patch('sys.stderr'):
            done = launch.launch(owner=True, sources=SOURCES, harness=adapter, spec=spec_with('ao'))
        self.assertEqual((done['launched'], done['would_launch'], done['propose_only']), (['hackathon#1'], ['hackathon#2'], True))

    def test_an_unknown_harness_name_proposes_only_and_never_stops_the_sweep(self):
        self.assertEqual(harness.chosen(spec_with('claude-project'), {'SF_HARNESS': 'bogus'}).running(SOURCES), [])
        self.dispatch([ticket(1)])
        done = self.run_launch({'SF_HARNESS': 'bogus'})
        self.assertEqual(done.returncode, 0, done.stderr)
        outcome = json.loads(done.stdout)
        self.assertEqual((outcome['launched'], outcome['propose_only']), ([], True))
        self.assertEqual(done.stderr.strip().splitlines(), [outcome['note']])
        self.assertIn("unknown harness 'bogus' from SF_HARNESS", outcome['note'])

    def test_the_merge_event_logs_the_degrade_once_and_still_records_the_merge(self):
        import on_github

        note = 'loop: the ao harness could not be reached (could not read the AO sessions); proposing only, nothing started'
        recorded = []

        def run(command, **kwargs):
            out = json.dumps({'launched': [], 'propose_only': True, 'note': note}) if str(command[1]).endswith('launch.py') else '{}'
            return SimpleNamespace(returncode=0, stdout=out, stderr=note + '\n')

        with (
            mock.patch.object(on_github, 'git', lambda *a: None),
            mock.patch.object(on_github, 'after_merge', lambda *a: {'settled': {}}),
            mock.patch.object(on_github.ledger, 'loop_ran', lambda *a: None),
            mock.patch.object(on_github.ledger, 'record_loop_ran', lambda *a, **k: recorded.append(a)),
            mock.patch.object(on_github.subprocess, 'run', run),
            mock.patch.object(on_github, 'LOOP', Path(tempfile.mkdtemp(dir=folder.name)) / 'loop'),
            mock.patch('sys.stderr') as err,
        ):
            done = on_github.handle('merge', 'o/r', 38)
        written = ''.join(call.args[0] for call in err.write.call_args_list)
        self.assertEqual(written.strip().splitlines(), [note])
        self.assertNotIn(note, json.dumps(done), 'the line is logged once, not again inside the outcome')
        self.assertEqual(recorded, [('o/r', 38)])
        self.assertNotIn('loop_failed', done)
        self.assertTrue(done['launched']['propose_only'])



class OutsideTheLoop(unittest.TestCase):
    """The merge, ship and machine scripts read the same harness, without PyYAML on macOS's /usr/bin/python3, and a worker's own
    session decides for the ship steps it runs."""

    def test_loop_yaml_is_read_without_pyyaml(self):
        use = launch.load_spec()['harness']['use']
        with mock.patch.dict(sys.modules, {'yaml': None}):
            self.assertEqual(harness.light_spec(), {'harness': {'use': use}})

    def test_a_worker_session_decides_for_the_ship_steps_else_the_harness_in_use(self):
        here = harness.here({'AO_SESSION_ID': 'acme-4', 'SF_HARNESS': 'none'})
        self.assertEqual((here.name, here.session), ('ao', 'acme-4'))
        self.assertEqual(harness.here({'SF_HARNESS': 'claude-project'}).name, 'claude-project')
        unknown = harness.current({'SF_HARNESS': 'tmux'})
        self.assertEqual((unknown.name, unknown.keeps_sessions), ('none', False))
        self.assertIn("unknown harness 'tmux'", unknown.unreachable)

    def test_a_harness_without_sessions_reviews_and_merges_nothing_and_lists_the_sdlc_repositories(self):
        adapter = harness.chosen(spec_with('claude-project'), {'SHIP_LEDGER_DIR': str(Path(folder.name, 'cp'))})
        self.assertEqual((adapter.review_state('u', 'a' * 40), adapter.listing(), adapter.reviewer), ('none', [], False))
        with self.assertRaises(harness.Unreachable):
            adapter.merge_pr(7, 'u', 'a' * 40)
        self.assertIn('ThangVuNguyenViet/software-factory', adapter.projects())


if __name__ == '__main__':
    unittest.main()
