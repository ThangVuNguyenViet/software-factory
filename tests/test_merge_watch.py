"""bin/loop merge-watch: one REST poller hands every merge to the harness once and leaves a receipt.

GitHub is a fake that replays a recorded REST payload (tests/fixtures/merge-watch, software-factory PR 116 as GitHub returned it);
AO is a fake that records each `ao send`. The ledger and the merge reaction are the real code; only the reaction's GitHub and AO calls
are replaced."""

import hashlib
import importlib.machinery
import importlib.util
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

import after_merge
import harness
import ledger


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


watch = load('merge_watch', ROOT / 'libexec' / 'merge-watch')
button = load('merge_button_for_watch', ROOT / 'libexec' / 'merge-button')
FAKE_AO = 'fake-ao'
RECORDED = json.loads((ROOT / 'tests/fixtures/merge-watch/sf-116-merged.json').read_text())['closed']
REPO = 'ThangVuNguyenViet/software-factory'
PULL = RECORDED[0]
HEAD, MERGE = PULL['head']['sha'], PULL['merge_commit_sha']
MERGED_AT = watch.parse_time(PULL['merged_at'])
OPEN = [{'number': 120, 'head': {'ref': 'ao/sf-70/merge-watch', 'sha': 'c' * 40}}]
SESSIONS = [
    {
        'id': 'software-factory-43',
        'role': 'worker',
        'projectId': 'software-factory',
        'status': 'working',
        'branch': 'ao/ship-gate-fifo/root',
        'prs': [{'number': 116}],
    },
    {
        'id': 'software-factory-70',
        'role': 'worker',
        'projectId': 'software-factory',
        'status': 'working',
        'branch': 'ao/sf-70/root',
        'prs': [{'number': 120}],
    },
    {'id': 'software-factory-5', 'role': 'orchestrator', 'projectId': 'software-factory', 'status': 'idle'},
    {'id': 'hackathon-108', 'role': 'orchestrator', 'projectId': 'hackathon', 'status': 'idle'},
]


class FakeGitHub:
    """Answers the three list reads from fixed bodies, with ETags, and 304 when the caller sends the current one."""

    def __init__(self, closed=(), opened=(), runs=(), fail=()):
        self.bodies = {'closed': list(closed), 'open': list(opened), 'runs': {'workflow_runs': list(runs)}}
        self.fail, self.calls = set(fail), []

    def kind(self, path):
        return 'runs' if '/actions/runs' in path else 'open' if 'state=open' in path else 'closed'

    def __call__(self, path, etag=None):
        kind = self.kind(path)
        self.calls.append((kind, etag))
        if kind in self.fail:
            return 503, {}, 'unavailable'
        tag = f'"{kind}-{len(json.dumps(self.bodies[kind]))}"'
        headers = {'etag': tag, 'x-ratelimit-remaining': '4000', 'x-ratelimit-reset': '9999999999'}
        if etag == tag:
            return 304, headers, ''
        return 200, headers, json.dumps(self.bodies[kind])


class WithWatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': self.tmp.name, 'SDLC_CHECK': 'true', 'SF_HARNESS': 'ao'})
        env.start()
        self.addCleanup(env.stop)
        self.reactions, self.sent = [], []

        def seen(repo, pr, pull):
            self.reactions.append(pr)
            return {'closed': [], 'sessions': []}

        for target, name, value in (
            (after_merge, 'settle_seen', seen),
            (after_merge, 'reviewed_on_github', lambda repo, pr: None),
            # REPO is software-factory itself, so the reaction would run the real `bin/loop factory-setup --sync-rules` against AO (#136).
            (after_merge, 'sync_shared_rules', lambda repo: None),
            (harness.Ao, 'send', lambda adapter, session, message: self.record_send(session, message)),
            # Any other AO call goes through the merge button's `run`, which a test fakes; outside one it fails.
            (harness.Ao, 'call', lambda adapter, *args, timeout=60, stdin=None: button.run(FAKE_AO, *args, timeout=timeout)),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def record_send(self, session, message):
        self.sent.append((session, message))
        return {'session': session, 'ok': True}

    def tick(self, gh, at=None, since=MERGED_AT - 60):
        reader = watch.Reader(request=gh, clock=lambda: at or MERGED_AT + 4)
        return watch.tick(reader, {REPO: 'software-factory'}, since, clock=lambda: at or MERGED_AT + 4, every=SESSIONS)

    def receipts(self):
        return watch.read_lines(watch.receipts_path())


class ButtonThenPoller(WithWatch):
    """C) The owner merges with the local button; the poller then sees the same merge on GitHub.

    The button merges as PR #121 made it: on a signed local receipt for the head, with one pinned REST PUT (no rebase, no
    `ao pr merge`), and does its own bookkeeping (a PR comment, the linked issues, a line to the receipt's session) instead of
    after_merge's reaction. So the poller's patched reaction never runs: the button handled the merge, the poller only acknowledges."""

    def button_merge(self):
        root = Path(self.tmp.name)
        key, page = root / 'ship-page.key', root / 'review.html'
        key.write_text('k' * 64 + '\n')
        page.write_text('<h1>PR 116</h1>')
        env = mock.patch.dict(os.environ, {'SHIP_PAGE_KEY': str(key)})
        env.start()
        self.addCleanup(env.stop)
        ledger.record_reviewed(REPO, PULL['number'], HEAD, page=str(page))
        receipt = {
            'schema': ledger.RECEIPT_SCHEMA,
            'repo': REPO,
            'pr': PULL['number'],
            'head': HEAD,
            'base': 'c' * 40,
            'page': str(page),
            'pageSha256': hashlib.sha256(page.read_bytes()).hexdigest(),
            'gate': {'state': 'passed', 'position': None, 'commit': HEAD, 'steps': [{'step': 'tests', 'exitCode': 0, 'seconds': 3}]},
            'session': 'software-factory-35',
            'at': '2026-11-12T09:05:00Z',
        }
        receipt['sig'] = ledger.receipt_sig(ledger.page_key(), receipt)
        path = ledger.receipt_path(REPO, PULL['number'], HEAD)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt))
        pull = {
            'html_url': PULL['html_url'],
            'state': 'open',
            'merged': False,
            'draft': False,
            'head': {'ref': PULL['head']['ref'], 'sha': HEAD},
            'base': {'ref': 'main'},
            'mergeable': True,
            'mergeable_state': 'clean',
            'merge_commit_sha': None,
            'body': '',
        }
        pulls = f'repos/{REPO}/pulls/{PULL["number"]}'

        def answer(status, body):
            raw = f'HTTP/2.0 {status} X\nX-Ratelimit-Remaining: 4000\nX-Ratelimit-Reset: 9999999999\n\n{json.dumps(body)}'
            return subprocess.CompletedProcess((), 0, raw, '')

        def run(*command, cwd=None, timeout=900):
            # AO: no review on record and every `ao send` accepted. GitHub: the owner's `gh api -i`, REST only.
            self.assertNotIn('graphql', ' '.join(map(str, command)).lower())
            if command[0] == FAKE_AO:
                self.assertNotEqual(command[1:3], ('pr', 'merge'))
                listed = json.dumps({'reviews': []}) if command[1:3] == ('review', 'ls') else ''
                return subprocess.CompletedProcess(command, 0, listed, '')
            method, where = command[4], command[5]
            if (method, where) == ('GET', pulls):
                return answer(200, pull)
            if (method, where) == ('PUT', f'{pulls}/merge'):
                self.assertIn(f'sha={HEAD}', command)
                pull.update(merged=True, state='closed', merge_commit_sha=MERGE)
                return answer(200, {'merged': True, 'sha': MERGE})
            if method == 'POST' and where.endswith('/comments'):
                return answer(201, {'id': 1})
            if method == 'GET' and '/check-runs?' in where:
                return answer(200, {'check_runs': []})
            if method == 'GET' and where.endswith('/status'):
                return answer(200, {'state': 'pending', 'statuses': []})
            self.fail(f'unexpected call {command}')

        with mock.patch.object(button, 'run', run):
            return button.merge(REPO, PULL['number'], HEAD, tempfile.mkdtemp(dir=self.tmp.name))

    def test_a_button_merge_then_the_poller_gives_one_handling_and_one_receipt(self):
        clicked = self.button_merge()
        self.assertEqual(clicked['outcome']['verdict'], 'seen')
        self.assertEqual(clicked['mergeCommit'], MERGE)
        gh = FakeGitHub(closed=RECORDED, opened=OPEN)
        first, _, _ = self.tick(gh)
        again, _, _ = self.tick(gh, at=MERGED_AT + 19)
        self.assertEqual(self.reactions, [])  # handled once, by the button's own bookkeeping (#121); the poller only acknowledged
        self.assertEqual(len(first), 1)
        self.assertEqual(again, [])
        receipts = self.receipts()
        self.assertEqual(len(receipts), 1)
        receipt = receipts[0]
        self.assertEqual((receipt['pr'], receipt['sha'], receipt['handled_by']), (116, HEAD, 'merge-button'))
        self.assertTrue(receipt['settled']['already'])
        self.assertEqual(receipt['latency_s'], 4.0)
        self.assertEqual(receipt['merged_at'], '2026-11-12T09:05:39Z')
        self.assertEqual([d['session'] for d in receipt['delivered_to']], ['software-factory-43', 'software-factory-5'])
        self.assertEqual(len(ledger.acknowledgements(REPO, 116, HEAD)), 1)  # the poller only acknowledged
        # The button told the receipt's session; the poller told the worker and the orchestrator.
        self.assertEqual([s for s, _ in self.sent], ['software-factory-35', 'software-factory-43', 'software-factory-5'])
        self.assertIn('already handled by merge-button', self.sent[1][1])

    def test_the_poller_first_then_the_button_also_gives_one_handling(self):
        ledger.record_reviewed(REPO, PULL['number'], HEAD)
        gh = FakeGitHub(closed=RECORDED, opened=OPEN)
        self.tick(gh)
        self.assertEqual(self.receipts()[0]['handled_by'], 'merge-watch')
        self.assertTrue(ledger.claimed(REPO, 116, HEAD))
        self.assertFalse(ledger.claim(REPO, 116, HEAD, 'merge-button'))
        self.assertEqual(self.reactions, [116])


class Poller(WithWatch):
    def test_nothing_changed_costs_only_304s(self):
        gh = FakeGitHub(closed=RECORDED, opened=OPEN)
        self.tick(gh)
        gh.calls.clear()
        self.tick(gh, at=MERGED_AT + 19)
        self.assertEqual(len(gh.calls), 3)
        self.assertTrue(all(etag for _, etag in gh.calls))  # every read sent its ETag

    def test_merges_before_the_watcher_started_are_not_handled(self):
        receipts, _, _ = self.tick(FakeGitHub(closed=RECORDED), since=MERGED_AT + 1)
        self.assertEqual((receipts, self.reactions, self.sent), ([], [], []))

    def test_a_tick_is_15_seconds_while_a_pr_is_open(self):
        self.assertTrue(self.tick(FakeGitHub(closed=RECORDED, opened=OPEN))[2])
        self.assertFalse(self.tick(FakeGitHub(closed=RECORDED, opened=[]))[2])
        self.assertEqual(watch.BUSY_SECONDS, 15)

    def test_a_failing_repository_backs_off_and_the_others_go_on(self):
        reader = watch.Reader(request=FakeGitHub(fail={'closed'}), clock=lambda: 1000.0)
        watch.tick(reader, {REPO: 'software-factory'}, 0, clock=lambda: 1000.0, every=SESSIONS)
        first = reader.health[REPO]['retry_at']
        self.assertEqual(first, 1015.0)
        reader.health[REPO]['retry_at'] = 0
        watch.tick(reader, {REPO: 'software-factory'}, 0, clock=lambda: 1000.0, every=SESSIONS)
        self.assertEqual(reader.health[REPO]['retry_at'], 1030.0)  # doubled

    def test_merges_are_handled_when_actions_is_down(self):
        receipts, ci, _ = self.tick(FakeGitHub(closed=RECORDED, opened=OPEN, fail={'runs'}))
        self.assertEqual((len(receipts), ci), (1, []))

    def test_below_the_quota_floor_nothing_is_asked(self):
        gh = FakeGitHub(closed=RECORDED)
        reader = watch.Reader(request=gh, clock=lambda: 1000.0)
        reader.health['_rate'] = {'remaining': 120, 'reset': 2000}
        watch.tick(reader, {REPO: 'software-factory'}, 0, clock=lambda: 1000.0, every=SESSIONS)
        self.assertEqual(gh.calls, [])

    def test_a_finished_check_suite_on_a_watched_pr_sends_one_ci_line(self):
        runs = [
            {'id': 1, 'head_sha': 'c' * 40, 'status': 'completed', 'conclusion': 'success'},
            {'id': 2, 'head_sha': 'c' * 40, 'status': 'completed', 'conclusion': 'failure'},
        ]
        _, ci, _ = self.tick(FakeGitHub(opened=OPEN, runs=runs))
        self.assertEqual([(c['pr'], c['conclusion'], c['sent']['session']) for c in ci], [(120, 'failure', 'software-factory-70')])
        _, again, _ = self.tick(FakeGitHub(opened=OPEN, runs=runs), at=MERGED_AT + 19)
        self.assertEqual(again, [])

    def test_a_suite_still_running_sends_nothing(self):
        runs = [
            {'id': 1, 'head_sha': 'c' * 40, 'status': 'completed', 'conclusion': 'success'},
            {'id': 2, 'head_sha': 'c' * 40, 'status': 'in_progress'},
        ]
        self.assertEqual(self.tick(FakeGitHub(opened=OPEN, runs=runs))[1], [])

    def test_a_pr_without_a_live_worker_tells_only_the_orchestrator(self):
        reader = watch.Reader(request=FakeGitHub(closed=RECORDED), clock=lambda: MERGED_AT + 4)
        orchestrator_only = [s for s in SESSIONS if s['role'] == 'orchestrator']
        watch.tick(reader, {REPO: 'software-factory'}, 0, clock=lambda: MERGED_AT + 4, every=orchestrator_only)
        self.assertEqual([s for s, _ in self.sent], ['software-factory-5'])

    def test_the_projects_come_from_ao_with_ssh_or_https_origins(self):
        self.assertEqual(watch.slug_of('git@github.com:ThangVuNguyenViet/braise.git'), 'ThangVuNguyenViet/braise')
        self.assertEqual(watch.slug_of('https://github.com/Braise-Lab/paino.git'), 'Braise-Lab/paino')
        self.assertIsNone(watch.slug_of('/local/path'))


class OtherHarness(WithWatch):
    """The same poller under a harness that is not AO: the projects come from sdlc/sdlc.json, each line goes to the record its
    coordinator reads (claude-project) or that waits for the owner (none), and AO is never called."""

    def setUp(self):
        super().setUp()
        refuse = mock.patch.object(harness.Ao, 'call', lambda *a, **k: self.fail(f'an AO call under another harness: {a[1:]}'))
        refuse.start()
        self.addCleanup(refuse.stop)

    def use(self, name):
        env = mock.patch.dict(os.environ, {'SF_HARNESS': name})
        env.start()
        self.addCleanup(env.stop)

    def lines(self, name):
        return [json.loads(line) for line in (Path(self.tmp.name) / 'loop' / name).read_text().splitlines()]

    def test_a_claude_project_watches_the_sdlc_repositories_and_queues_each_line_for_its_coordinator(self):
        self.use('claude-project')
        self.assertIn(REPO, watch.projects())
        self.assertEqual(watch.sessions(), [])
        reader = watch.Reader(request=FakeGitHub(closed=RECORDED), clock=lambda: MERGED_AT + 4)
        receipts, _, _ = watch.tick(reader, {REPO: 'software-factory'}, MERGED_AT - 60, clock=lambda: MERGED_AT + 4)
        delivered = receipts[0]['delivered_to']
        self.assertEqual([(d['ok'], d['how']) for d in delivered], [(True, 'queued for the coordinator')])
        line = self.lines('messages.jsonl')[0]
        self.assertEqual((line['to']['pr'], line['to']['who'], line['by']), (116, 'worker+coordinator', 'merge-watch'))
        self.assertEqual(self.sent, [])

    def test_no_harness_records_the_ci_line_and_the_receipt_says_nobody_delivered_it(self):
        self.use('none')
        runs = [{'id': 1, 'head_sha': 'c' * 40, 'status': 'completed', 'conclusion': 'failure'}]
        reader = watch.Reader(request=FakeGitHub(opened=OPEN, runs=runs), clock=lambda: MERGED_AT + 4)
        _, ci, _ = watch.tick(reader, {REPO: 'software-factory'}, MERGED_AT - 60, clock=lambda: MERGED_AT + 4)
        self.assertEqual((ci[0]['sent']['ok'], Path(ci[0]['sent']['recorded']).name), (False, 'held.jsonl'))
        self.assertIn('ci: ', self.lines('held.jsonl')[0]['message'])


class Never(unittest.TestCase):
    def test_no_graphql_and_no_loop_run(self):
        source = (ROOT / 'libexec' / 'merge-watch').read_text()
        self.assertNotIn('graphql', source.lower().replace('never graphql', ''))
        for spawn in ("'spawn'", 'run_loop', 'on_github.py', 'launch.py'):
            self.assertNotIn(spawn, source)

    def test_the_plist_is_not_loaded_by_anything_in_the_repository(self):
        plist = (ROOT / 'launchd' / 'dev.dartdesk.merge-watch.plist').read_text()
        self.assertIn('/usr/bin/python3', plist)
        for path in [*(ROOT / 'bin').iterdir(), *(ROOT / 'libexec').iterdir(), *(ROOT / 'launchd').iterdir()]:
            if path.name != 'dev.dartdesk.merge-watch.plist' and path.is_file():
                self.assertNotIn('bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.dartdesk.merge-watch', path.read_text(errors='ignore'))

    def test_it_imports_on_the_macs_python_3_9(self):
        done = subprocess.run(
            ['/usr/bin/python3', str(ROOT / 'libexec' / 'merge-watch'), '--help'], check=False, capture_output=True, text=True
        )
        if done.returncode == 127 or not Path('/usr/bin/python3').exists():
            self.skipTest('no /usr/bin/python3')
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == '__main__':
    unittest.main()
