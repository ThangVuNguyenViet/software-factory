"""loop/scripts/reactor.py: Orchestrator's event stream and the 5-minute sweep feed one inbox; each fact is handled once.
The stream is a fake SSE body, GitHub a fake reader; handlers are recorded, nothing runs for real."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import reactor

URL = 'https://github.com/o/r/pull/7'


def sse(*events):
    lines = []
    for seq, kind, payload in events:
        data = {'seq': seq, 'type': kind, 'projectId': 'software-factory', 'payload': payload}
        lines += [f'id: {seq}', f'event: {kind}', 'data: ' + json.dumps(data), '']
    return io.BytesIO(('\n'.join(lines) + '\n').encode())


class Reactor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.calls = []

    def actions(self, fail=()):
        def record(kind):
            def act(item):
                self.calls.append((kind, item.get('pr'), item.get('sha')))
                return {'error': 'boom'} if kind in fail else {'ok': True}

            return act

        return {k: record(k) for k in ('merged', 'head', 'review', 'conflicting', 'session_ended', 'ticket')}

    def follow(self, *events):
        opened = []

        def open_url(url, timeout):
            opened.append(url)
            return sse(*events)

        reactor.follow(open_url=open_url)
        return opened

    def test_a_merge_seen_on_the_stream_is_handled_once(self):
        self.follow(
            (10, 'pr_updated', {'url': URL, 'state': 'open', 'review': 'none', 'mergeability': 'mergeable'}),
            (11, 'pr_updated', {'url': URL, 'state': 'merged', 'review': 'none', 'mergeability': 'mergeable'}),
            (12, 'pr_updated', {'url': URL, 'state': 'merged', 'review': 'none', 'mergeability': 'mergeable'}),
        )
        reactor.drain(self.actions())
        reactor.drain(self.actions())
        self.assertEqual([c for c in self.calls if c[0] == 'merged'], [('merged', 7, None)])

    def test_a_restart_replays_from_the_stored_cursor(self):
        first = self.follow((20, 'session_updated', {'id': 's1', 'isTerminated': False}))
        self.assertTrue(first[0].endswith('after=latest'))
        again = self.follow((21, 'session_updated', {'id': 's1', 'isTerminated': True}))
        self.assertTrue(again[0].endswith('after=20'))
        reactor.drain(self.actions())
        self.assertEqual(self.calls, [('session_ended', None, None)])

    def test_a_session_outside_the_loops_projects_takes_no_room(self):
        event = {'seq': 1, 'type': 'session_updated', 'projectId': None, 'payload': {'id': 'standalone-24', 'isTerminated': True}}
        self.assertEqual(list(reactor.facts_from_event(event, {})), [])

    def test_a_new_head_and_a_review_change_ask_for_the_review_status(self):
        self.follow(
            (30, 'pr_check_recorded', {'pr': URL, 'commit': 'a' * 40, 'status': 'in_progress'}),
            (31, 'pr_check_recorded', {'pr': URL, 'commit': 'a' * 40, 'status': 'completed'}),
            (32, 'review_run_updated', {'prUrl': URL}),
        )
        reactor.drain(self.actions())
        self.assertEqual([c[0] for c in self.calls], ['head', 'review'])

    def test_conflicting_is_a_state_of_its_own(self):
        self.follow((40, 'pr_updated', {'url': URL, 'state': 'open', 'review': 'none', 'mergeability': 'conflicting', 'session': 's9'}))
        with mock.patch.object(reactor, 'pr_rebase', return_value='started') as rebase:
            reactor.drain(reactor.default_actions())
        listed = [json.loads(line) for line in (reactor.state_dir() / 'attention.jsonl').read_text().splitlines()]
        self.assertEqual((listed[0]['state'], listed[0]['pr']), ('conflicting', 7))
        # The conflicting PR is handed to bin/pr-rebase.
        rebase.assert_called_once_with('one', '--repo', 'o/r', '--pr', '7')

    def test_a_failed_handler_stays_in_the_inbox_and_is_tried_again(self):
        self.follow((50, 'pr_updated', {'url': URL, 'state': 'merged', 'review': 'none', 'mergeability': 'mergeable'}))
        reactor.drain(self.actions(fail=('merged',)))
        reactor.drain(self.actions())
        self.assertEqual([c[0] for c in self.calls], ['merged', 'merged'])
        reactor.drain(self.actions())
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(reactor.read_lines(reactor.inbox_path()), [])

    def test_the_sweep_finds_a_merge_the_stream_and_runner_missed(self):
        def gh(command, **kwargs):
            if any('/issues?' in part for part in command):
                return subprocess.CompletedProcess(command, 0, '[]', '')
            if 'state=closed' in command[2]:
                return subprocess.CompletedProcess(command, 0, '[7]', '')
            return subprocess.CompletedProcess(command, 0, '[8]', '')

        pull = {'headRefOid': 'b' * 40, 'mergeStateStatus': 'DIRTY'}
        with mock.patch.object(reactor.subprocess, 'run', gh), mock.patch.object(reactor.ghcache, 'pull_state_or_raise', return_value=pull):
            found = reactor.sweep(repos=['o/r'])
            again = reactor.sweep(repos=['o/r'])
        self.assertEqual(found, [('merged', 'o/r', 7), ('head', 'o/r', 8), ('conflicting', 'o/r', 8)])
        self.assertEqual(again, [])  # the same facts are not queued twice
        reactor.drain(self.actions())
        self.assertEqual([c[0] for c in self.calls], ['merged', 'head', 'conflicting'])

    def test_a_ticket_change_runs_the_loop_without_actions_or_the_runner(self):
        # ticket-loop.yml's `issues: [labeled, unlabeled, closed, reopened]` trigger, replaced: the sweep reads changed issues itself.
        asked = []

        def gh(command, **kwargs):
            asked.append(command)
            if any('/issues?' in part for part in command):
                return subprocess.CompletedProcess(command, 0, '[[41, "closed", "2026-11-13T07:00:00Z"]]', '')
            return subprocess.CompletedProcess(command, 0, '[]', '')

        with mock.patch.object(reactor.subprocess, 'run', gh):
            found = reactor.sweep(repos=['o/r'])
            again = reactor.sweep(repos=['o/r'])
        self.assertEqual(found, [('ticket', 'o/r', 41)])
        self.assertEqual(again, [])
        issues = next(c for c in asked if any('/issues?' in part for part in c))
        self.assertEqual(issues[1:4], ['api', '-X', 'GET'])  # REST, read only
        reactor.drain(self.actions())
        self.assertEqual(self.calls, [('ticket', None, None)])
        self.assertIn('ticket', reactor.default_actions())

    def test_the_sweep_skips_a_repository_below_the_quota_floor(self):
        rate = reactor.ghcache._root() / 'o__r.rate.json'
        rate.parent.mkdir(parents=True)
        rate.write_text(json.dumps({'remaining': 5, 'reset': 9_999_999_999}))
        with mock.patch.object(reactor.subprocess, 'run') as gh:
            self.assertEqual(reactor.sweep(repos=['o/r']), [])
        gh.assert_not_called()

    def test_the_reactor_has_no_merge_push_or_revert(self):
        source = (ROOT / 'loop' / 'scripts' / 'reactor.py').read_text()
        for word in ("'merge', '--", 'git push', 'revert -', "'pr', 'merge'"):
            self.assertNotIn(word, source)


@unittest.skipUnless(Path('/usr/bin/python3').exists(), 'no /usr/bin/python3')
class RunsOnTheMacsPython(unittest.TestCase):
    def test_it_imports_on_python_3_9(self):
        done = subprocess.run(
            ['/usr/bin/python3', '-c', 'import reactor, ghcache'],
            cwd=ROOT / 'loop' / 'scripts',
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr[-400:])


if __name__ == '__main__':
    unittest.main()
