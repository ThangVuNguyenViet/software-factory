"""The loop starts work through Pane (harness.py): one adapter that calls only `runpane`. Every test uses a fake runpane that records
its calls and answers from files, so no real Pane run is read or started; the held record lives in a temporary SHIP_LEDGER_DIR."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import harness
import launch

SOURCES = {
    'hackathon': {'project': 'hackathon', 'checkout': '~/Workspace/hackathon', 'trackers': []},
    'software-factory': {'project': 'software-factory', 'trackers': []},
}
# Records each call in $RP_CALLS; `profiles runs --json` prints $RP_RUNS; `profiles launch` prints a run, or machine_busy when
# $RP_BUSY exists; `panes list --json` prints $RP_PANES.
FAKE = """#!/bin/sh
echo "$@" >> "$RP_CALLS"
case "$1 $2" in
  "profiles runs") cat "$RP_RUNS"; exit 0;;
  "profiles launch") if [ -e "$RP_BUSY" ]; then echo "machine_busy" >&2; exit 1; fi; echo '{"ok":true,"run":{"id":"run-1","paneId":"pane-1","sessionId":"sess-new"}}'; exit 0;;
  "panes list") cat "$RP_PANES"; exit 0;;
esac
exit 0
"""


def ticket(number, repo='hackathon', approved=True):
    """A start task; approved=True records your approval of it first (pane/proposals.py), as the owner's `start <n>` does."""
    task = {
        'step': 'start',
        'template': 'assets/start.md',
        'ticket': {'source': 'github', 'repo': repo, 'number': number, 'title': f'T{number}', 'path': f'u/{number}'},
    }
    if approved:
        task['approval'] = harness.proposals.from_answer(f'{repo}#{number}', f'T{number}', f'start {number}', 'test', 'now', 'you', 'test')[
            'id'
        ]
    return task


class WithFakePane(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.calls, self.runs, self.panes = root / 'calls', root / 'runs.json', root / 'panes.json'
        self.runs.write_text(json.dumps({'ok': True, 'runs': []}))
        self.panes.write_text(json.dumps({'ok': True, 'panes': []}))
        self.binary = root / 'runpane'
        self.binary.write_text(FAKE)
        self.binary.chmod(self.binary.stat().st_mode | stat.S_IXUSR)
        env = mock.patch.dict(
            os.environ,
            {'SF_APPROVALS_DIR': str(root / 'approvals'), 'RP_CALLS': str(self.calls), 'RP_RUNS': str(self.runs), 'RP_PANES': str(self.panes), 'RP_BUSY': str(root / 'busy'),
             'SF_RUNPANE': str(self.binary), 'SHIP_LEDGER_DIR': str(root / 'ledger'), 'SDLC_CHECK': 'true', 'PANE_SESSION_ID': 'pane-9'},
        )  # fmt: skip
        env.start()
        self.addCleanup(env.stop)
        os.environ['SF_APPROVALS_DIR'] = str(root / 'approvals')
        for key in ('PANE_SESSION_DIR', 'PANE_ORCHESTRATION_SESSION_ID'):  # the tab running the tests may be in a Session
            os.environ.pop(key, None)
        self.pane = harness.Pane(folder=root / 'ledger' / 'loop')

    def said(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def set_runs(self, *runs):
        self.runs.write_text(json.dumps({'ok': True, 'runs': list(runs)}))


class PaneStarts(WithFakePane):
    def test_a_ticket_starts_as_a_profile_run_in_its_checkout(self):
        started, detail = self.pane.start(ticket(5), 'T5', 'do it', SOURCES, owner=True)
        self.assertTrue(started, detail)
        call = self.calls.read_text().split('sessions associate')[0]
        self.assertTrue(call.startswith('profiles launch sf-ticket --prompt Ticket: hackathon#5'), call)
        self.assertIn('--repo ' + str(Path('~/Workspace/hackathon').expanduser()), call)
        self.assertTrue(call.strip().endswith('--yes --json'))

    def test_a_started_run_joins_its_session_with_no_caller_session(self):
        started, _ = self.pane.start(ticket(5), 'T5', 'do it', SOURCES, owner=True)
        self.assertTrue(started)
        launch_call, joined = self.calls.read_text().split('sessions associate')
        self.assertNotIn('--session', launch_call, 'no caller Session: Pane makes a new one for the launch')
        self.assertEqual(joined.strip(), '--session sess-new --pane pane-1 --json')

    def test_a_started_run_joins_the_callers_session(self):
        with mock.patch.dict(os.environ, {'PANE_SESSION_DIR': '/x/sessions/__orchestration_session_abc__'}):
            pane = harness.Pane(folder=self.pane.folder)
        pane.start(ticket(5), 'T5', 'do it', SOURCES, owner=True)
        launch_call, joined = self.calls.read_text().split('sessions associate')
        self.assertIn('--session __orchestration_session_abc__ --yes --json', launch_call)
        self.assertEqual(joined.strip(), '--session sess-new --pane pane-1 --json')

    def test_the_profile_is_loop_yamls_setting(self):
        spec = {'harness': {'pane': {'profile': 'sf-matt-pocock'}}}
        adapter = harness.chosen(spec)
        self.assertEqual(adapter.profile, 'sf-matt-pocock')

    def test_machine_busy_is_a_wait_not_a_failure(self):
        Path(self.tmp.name, 'busy').write_text('')
        started, detail = self.pane.start(ticket(5), 'T5', 'do it', SOURCES, owner=True)
        self.assertFalse(started)
        self.assertTrue(detail.startswith('waiting:'), detail)

    def test_a_missing_runpane_is_unreachable(self):
        with self.assertRaises(harness.Unreachable):
            harness.Pane(binary='/nonexistent/runpane').start(ticket(5), 'T5', 'p', SOURCES, owner=True)

    def test_start_launches_a_run_through_launch_py(self):
        dispatch = {'tasks': [ticket(5)]}
        with mock.patch.object(launch, 'LOOP', Path(self.tmp.name) / 'loop'):
            (launch.LOOP).mkdir()
            (launch.LOOP / 'dispatch.json').write_text(json.dumps(dispatch))
            outcome = launch.launch(owner=True, harness=self.pane, sources=SOURCES, spec={}, gate=lambda t: [])
        self.assertEqual(outcome['launched'], ['hackathon#5'])
        self.assertTrue('profiles launch sf-ticket' in self.calls.read_text())

    def test_a_ticket_a_run_already_holds_is_not_started_again(self):
        self.set_runs({'id': 'r', 'state': 'running', 'prompt': 'Ticket: hackathon#5\n\nbody', 'paneId': 'p1'})
        self.assertEqual(self.pane.running(SOURCES), ['hackathon#5'])
        dispatch = {'tasks': [ticket(5)]}
        with mock.patch.object(launch, 'LOOP', Path(self.tmp.name) / 'loop'):
            (launch.LOOP).mkdir()
            (launch.LOOP / 'dispatch.json').write_text(json.dumps(dispatch))
            outcome = launch.launch(owner=True, harness=self.pane, sources=SOURCES, spec={}, gate=lambda t: [])
        self.assertEqual((outcome['launched'], outcome['already_running']), ([], ['hackathon#5']))


class NoStartWithoutApproval(WithFakePane):
    """Owner, 2026-11-26: the harness refuses a start with no recorded approval, before Pane is asked."""

    def test_a_task_without_an_approval_id_is_refused_and_pane_is_never_asked(self):
        started, detail = self.pane.start(ticket(5, approved=False), 'T5', 'do it', SOURCES, owner=False)
        self.assertFalse(started)
        self.assertIn('not approved: no approval id', detail)
        self.assertEqual(self.said(), [])

    def test_an_approval_of_another_ticket_is_refused(self):
        task = ticket(5, approved=False)
        task['approval'] = ticket(6)['approval']
        started, detail = self.pane.start(task, 'T5', 'do it', SOURCES, owner=False)
        self.assertFalse(started)
        self.assertIn('does not name it', detail)

    def test_the_owners_start_records_its_approval_and_starts(self):
        with mock.patch.object(launch, 'LOOP', Path(self.tmp.name) / 'loop'):
            launch.LOOP.mkdir()
            (launch.LOOP / 'dispatch.json').write_text(json.dumps({'tasks': [ticket(5, approved=False)]}))
            outcome = launch.launch(owner=True, harness=self.pane, sources=SOURCES, spec={}, gate=lambda t: [])
        self.assertEqual(outcome['launched'], ['hackathon#5'])
        (record,) = [
            json.loads(p.read_text())
            for p in (Path(self.tmp.name) / 'approvals').glob('*.json')
            if 'hackathon#5' in p.read_text() and 'start <n>' in p.read_text()
        ]
        self.assertEqual((record['verdicts'], record['by'], record['via']), ({'hackathon#5': 'start'}, 'you', 'start <n>'))


class PaneReads(WithFakePane):
    def test_only_live_runs_count_and_a_lane_is_named(self):
        self.set_runs(
            {'id': 'a', 'state': 'running', 'prompt': 'Ticket: o/r#1\nx'},
            {'id': 'b', 'state': 'ended', 'prompt': 'Ticket: o/r#2\nx'},
            {'id': 'c', 'state': 'asking', 'prompt': 'Lane: kfc\nx'},
            {'id': 'd', 'state': 'failed', 'prompt': 'Ticket: o/r#3\nx'},
        )
        self.assertEqual(self.pane.running(SOURCES), ['o/r#1', 'propose:kfc'])

    def test_unreadable_pane_is_none_or_unreachable_when_strict(self):
        pane = harness.Pane(binary='/nonexistent/runpane')
        self.assertIsNone(pane.running(SOURCES))
        with self.assertRaises(harness.Unreachable):
            pane.running(SOURCES, strict=True)

    def test_launch_proposes_only_when_pane_cannot_be_read(self):
        pane = harness.Pane(binary='/nonexistent/runpane')
        with mock.patch.object(launch, 'LOOP', Path(self.tmp.name) / 'loop'):
            (launch.LOOP).mkdir()
            (launch.LOOP / 'dispatch.json').write_text(json.dumps({'tasks': [ticket(5)]}))
            outcome = launch.launch(owner=True, harness=pane, sources=SOURCES, spec={}, gate=lambda t: [])
        self.assertTrue(outcome['propose_only'])
        self.assertEqual(outcome['launched'], [])


class PaneTells(WithFakePane):
    def test_a_message_goes_to_the_named_pane(self):
        (line,) = self.pane.tell('merged', {'session': 'pane-3', 'pr': 7}, who='session')
        self.assertTrue(line['ok'])
        self.assertEqual(self.said(), ['agents send --pane pane-3 --text merged --yes'])

    def test_a_message_finds_the_run_by_its_branch(self):
        self.set_runs({'id': 'a', 'state': 'running', 'prompt': 'work on sf/ticket-5', 'paneId': 'pane-5'})
        (line,) = self.pane.close_out('o/r', 7, 'sf/ticket-5', 'merged')['sessions']
        self.assertEqual(line['id'], 'pane-5')

    def test_with_nobody_to_tell_it_is_recorded_not_dropped(self):
        (line,) = self.pane.tell('merged', {'pr': 7, 'branch': 'nowhere'})
        self.assertFalse(line['ok'])
        held = Path(line['recorded'])
        self.assertEqual(json.loads(held.read_text().splitlines()[0])['message'], 'merged')

    def test_the_page_opens_beside_the_agent_only_inside_a_pane(self):
        self.assertTrue(self.pane.post_page('/tmp/p.html', 'note'))
        self.assertEqual(self.said(), ['panels open --file /tmp/p.html --yes'])
        with mock.patch.dict(os.environ, {'PANE_SESSION_ID': ''}):
            self.assertIsNone(harness.Pane().post_page('/tmp/p.html', 'note'))

    def test_a_worktree_is_pane_managed_when_a_pane_holds_it(self):
        self.panes.write_text(json.dumps({'ok': True, 'panes': [{'worktreePath': self.tmp.name}]}))
        self.assertIn('Pane manages', harness.managed_by(self.tmp.name))
        self.assertIsNone(harness.managed_by('/nowhere/else'))

    def test_the_rest_is_not_pane_s_to_do(self):
        self.assertEqual((self.pane.review_state('u', 'a' * 40), self.pane.listing(), self.pane.reviewer), ('none', [], False))
        with self.assertRaises(harness.Unreachable):
            self.pane.merge_pr(1, 'u', 'a' * 40)


if __name__ == '__main__':
    unittest.main()
