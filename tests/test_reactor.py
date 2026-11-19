"""loop/scripts/reactor.py: Orchestrator's event stream and the 5-minute sweep feed one inbox; each fact is handled once.
The stream is a fake SSE body, GitHub a fake reader; handlers are recorded, nothing runs for real."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.request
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
        # The conflicting PR is handed to bin/ship pr-rebase.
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

    def test_a_webhook_delivery_becomes_the_same_fact_the_sweep_would_find(self):
        repo = {'full_name': 'o/r'}
        merged = {'action': 'closed', 'repository': repo, 'pull_request': {'number': 7, 'merged': True, 'state': 'closed'}}
        pushed = {'action': 'synchronize', 'repository': repo, 'pull_request': {'number': 8, 'state': 'open', 'head': {'sha': 'b' * 40}}}
        closed = {'action': 'closed', 'repository': repo, 'pull_request': {'number': 9, 'merged': False, 'state': 'closed'}}
        ticket = {'action': 'closed', 'repository': repo, 'issue': {'number': 5, 'state': 'closed', 'updated_at': 't1'}}
        on_pr = {'action': 'closed', 'repository': repo, 'issue': {'number': 6, 'pull_request': {}, 'updated_at': 't1'}}
        facts = [
            f
            for event, payload in (
                ('pull_request', merged),
                ('pull_request', pushed),
                ('pull_request', closed),
                ('issues', ticket),
                ('issues', on_pr),
            )
            for f in reactor.facts_from_webhook(event, payload)
        ]
        self.assertEqual(
            [(kind, key) for kind, key, _ in facts],
            [('merged', 'merged:o/r#7'), ('head', f'head:o/r#8@{"b" * 40}'), ('ticket', 'ticket:o/r#5@t1')],
        )

    def test_an_issue_filed_as_an_idea_or_a_bug_starts_one_idea_run(self):
        repo = {'full_name': 'o/r'}

        def issue(action, number, labels, added=None, state='open'):
            names = [{'name': name} for name in labels]
            payload = {
                'action': action,
                'repository': repo,
                'issue': {'number': number, 'state': state, 'updated_at': 't', 'labels': names},
            }
            return {**payload, 'label': {'name': added}} if added else payload

        payloads = (
            issue('opened', 1, ['idea']),
            issue('labeled', 2, ['bug', 'ready-for-agent'], added='bug'),
            issue('labeled', 2, ['bug'], added='bug'),  # a second event for the same issue: the same fact
            issue('labeled', 5, ['bug', 'in-review'], added='in-review'),  # another label on an old bug starts nothing
            issue('opened', 3, ['enhancement']),
            issue('closed', 4, ['bug'], state='closed'),
        )
        ideas = [(key, facts) for p in payloads for kind, key, facts in reactor.facts_from_webhook('issues', p) if kind == 'idea']
        self.assertEqual(
            ideas,
            [
                ('idea:o/r#1', {'repo': 'o/r', 'issue': 1}),
                ('idea:o/r#2', {'repo': 'o/r', 'issue': 2}),
                ('idea:o/r#2', {'repo': 'o/r', 'issue': 2}),
            ],
        )
        for key, facts in ideas:
            reactor.enqueue('idea', key, **facts)
        self.assertEqual([item['key'] for item in reactor.read_lines(reactor.inbox_path())], ['idea:o/r#1', 'idea:o/r#2'])

        # The fact runs `durable-run idea`, which attaches a later event to the issue's one run.
        with mock.patch.object(reactor.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout='abc123\n', stderr='')) as run:
            self.assertEqual(reactor.default_actions()['idea']({'repo': 'o/r', 'issue': 2}), {'idea_run': 'abc123'})
        argv = run.call_args.args[0]
        self.assertTrue(argv[0].endswith('libexec/durable-run'))
        self.assertEqual(argv[1:], ['idea', 'o/r#2', '--no-wait'])

    def test_a_forwarded_delivery_is_handled_once_even_when_the_sweep_sees_it_too(self):
        server = reactor.serve_webhooks(port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        body = json.dumps(
            {'action': 'closed', 'repository': {'full_name': 'o/r'}, 'pull_request': {'number': 7, 'merged': True, 'state': 'closed'}}
        ).encode()
        request = urllib.request.Request(
            f'http://127.0.0.1:{server.server_address[1]}/',
            data=body,
            headers={'X-GitHub-Event': 'pull_request', 'Content-Type': 'application/json'},
        )
        self.assertEqual(urllib.request.urlopen(request, timeout=5).status, 204)
        self.assertTrue(reactor.WAKE.is_set())
        self.assertFalse(reactor.enqueue('merged', 'merged:o/r#7', repo='o/r', pr=7))
        reactor.drain(self.actions())
        self.assertEqual(self.calls, [('merged', 7, None)])

    def test_a_new_head_runs_the_local_push_checks(self):
        reactor.enqueue('head', 'head:o/r#8@' + 'c' * 40, repo='o/r', pr=8, sha='c' * 40)
        ran = []

        def fake_run(args, **kwargs):
            ran.append(args)
            out = json.dumps({'gate': 'started'}) if 'local-ci' in str(args[1]) else ''
            return subprocess.CompletedProcess(args, 0, out, '')

        with mock.patch.object(reactor.subprocess, 'run', side_effect=fake_run):
            handled = reactor.drain(reactor.default_actions())
        self.assertEqual(handled[0][1]['local_ci'], 'started')
        local = next(args for args in ran if str(args[1]).endswith('local-ci'))
        self.assertEqual(local[2:], ['on-push', '--repo', 'o/r', '--pr', '8', '--sha', 'c' * 40])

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
