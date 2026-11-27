"""The queue keeper (loop/scripts/keeper.py, owner 2026-11-26): every workable open ticket is queued or running, in code.
Fakes stand in for gh, runpane and the Mac's memory; nothing here reaches the network or starts a worker."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import eligibility
import harness
import keeper

THIS_SESSION = '__orchestration_session_52e69bfb-d8d6-488e-8241-13c22af598f3__'
BARON = '__orchestration_session_464027ee-a1e5-40f0-92f2-97bc84f4c7c0__'
CAREHUB = '__orchestration_session_79e4d422-03f9-41a1-a645-7ffa2ec2108f__'
SOURCES = {
    'baron': {'remote': 'https://github.com/o/baron', 'trackers': [], 'keeper': {'session': BARON}},
    'hackathon': {'remote': 'https://github.com/o/hackathon', 'trackers': [], 'keeper': {'session': CAREHUB}},
}


def issue(number, labels=('ready-for-agent',), body='', created='2026-11-01T00:00:00Z', blocking=0, blocked_by=0):
    return {
        'number': number, 'title': f'Ticket {number}', 'body': body, 'html_url': f'https://github.com/o/x/issues/{number}',
        'labels': [{'name': n} for n in labels], 'created_at': created, 'updated_at': created, 'assignees': [],
        'issue_dependencies_summary': {'blocking': blocking, 'blocked_by': blocked_by},
    }  # fmt: skip


class FakeWorld:
    def __init__(self, issues=None, closed=(), pulls=(), panes=(), runs=(), free=16.0, refuse=()):
        self.by_slug = issues or {}
        self.closed = set(closed)
        self._pulls = list(pulls)
        self._panes, self._runs = list(panes), list(runs)
        self.free = free
        self.refuse = set(refuse)
        self.started, self.posted = [], []

    def issues(self, slug):
        return self.by_slug.get(slug, [])

    def dependency_blockers(self, slug, number):
        return [(slug, 1)]

    def is_open(self, slug, number):
        return (slug, number) not in self.closed

    def pulls(self, sources):
        return self._pulls

    def panes(self):
        return self._panes

    def runs(self):
        return self._runs

    def free_gb(self):
        return self.free

    def gate(self, ticket):
        return ['no Base line'] if ticket['number'] in self.refuse else []

    def start(self, ticket, session, profile, sources):
        self.started.append((ticket['repo'], ticket['number'], session))
        return True, 'run-1'

    def post(self, title, context, links):
        self.posted.append((title, context))
        return True


def run(world, sources=SOURCES, state=None, now=1000.0, config=None, dry_run=False):
    state = {} if state is None else state
    return keeper.run_once(sources, config, world, state, now=now, dry_run=dry_run, env={})


class LabelFilter(unittest.TestCase):
    def test_only_open_ready_for_agent_without_a_hold_label_is_workable(self):
        self.assertEqual(eligibility.workable(['ready-for-agent', 'wayfinder:task']), (True, 'workable'))
        self.assertEqual(eligibility.workable(['ready-for-agent'], open_state=False), (False, 'closed'))
        self.assertFalse(eligibility.workable(['bug'])[0])
        for held in ('needs-info', 'needs-triage', 'needs-human', 'ready-for-human', 'parked', 'wayfinder:map', 'wayfinder:grilling',
                     'wayfinder:research', 'wayfinder:prototype'):  # fmt: skip
            ok, why = eligibility.workable(['ready-for-agent', held])
            self.assertFalse(ok, held)
            self.assertIn(held, why)

    def test_a_held_issue_is_listed_but_never_started(self):
        world = FakeWorld({'o/baron': [issue(1, ('ready-for-agent', 'parked')), issue(2)]})
        report, _ = run(world)
        self.assertEqual(world.started, [('baron', 2, BARON)])
        self.assertEqual(report['repos']['baron']['queue'][0]['state'], 'held')


class Blockers(unittest.TestCase):
    def test_body_blockers_reads_a_line_and_a_section(self):
        self.assertEqual(keeper.body_blockers('Blocked by: o/other#249', 'o/r'), [('o/other', 249)])
        self.assertEqual(
            keeper.body_blockers('## Blocked by\n\n- #240 (the page)\n- #241\n\n## Next\n#9', 'o/r'), [('o/r', 240), ('o/r', 241)]
        )
        self.assertEqual(keeper.body_blockers('No blockers here, see #5.', 'o/r'), [])

    def test_an_open_blocker_holds_a_ticket_and_a_closed_one_does_not(self):
        world = FakeWorld({'o/baron': [issue(3, body='Blocked by #7'), issue(4, body='Blocked by #8')]}, closed={('o/baron', 8)})
        report, _ = run(world)
        rows = {r['number']: r for r in report['repos']['baron']['queue']}
        self.assertEqual(rows[3]['why'], 'blocked by #7')
        self.assertEqual(world.started, [('baron', 4, BARON)])

    def test_githubs_dependencies_count_too(self):
        world = FakeWorld({'o/baron': [issue(5, blocked_by=1)]})
        report, _ = run(world)
        self.assertEqual(report['repos']['baron']['queue'][0]['why'], 'blocked by #1')
        self.assertEqual(world.started, [])


class OpenPullAndRunning(unittest.TestCase):
    def test_a_ticket_with_an_open_pr_is_skipped(self):
        pulls = [{'number': 94, 'state': 'OPEN', 'repo': 'baron', 'title': 'x', 'body': 'Closes #9', 'headRefName': 'b'}]
        world = FakeWorld({'o/baron': [issue(9), issue(10)]}, pulls=pulls)
        report, _ = run(world)
        rows = {r['number']: r for r in report['repos']['baron']['queue']}
        self.assertEqual((rows[9]['why'], rows[9]['prs']), ('open PR #94', [94]))
        self.assertEqual(world.started, [('baron', 10, BARON)])

    def test_a_ticket_a_worker_pane_or_run_holds_is_running(self):
        panes = [{'paneId': 'p1', 'name': 'ticket-11', 'repoName': 'baron', 'status': 'running'}]
        runs = [{'id': 'r1', 'paneId': 'p2', 'state': 'running', 'prompt': 'Ticket: o/baron#12 build it'}]
        world = FakeWorld({'o/baron': [issue(11), issue(12), issue(13)]}, panes=panes, runs=runs)
        report, _ = run(world)
        states = {r['number']: r['state'] for r in report['repos']['baron']['queue']}
        self.assertEqual(states, {11: 'running', 12: 'running', 13: 'running'})
        self.assertEqual(world.started, [('baron', 13, BARON)])
        self.assertEqual(report['running'], 3)


class Cap(unittest.TestCase):
    def test_starts_until_the_cap_most_unblocking_then_oldest_across_repos(self):
        world = FakeWorld({
            'o/baron': [issue(1, created='2026-11-03T00:00:00Z'), issue(2, created='2026-11-01T00:00:00Z'), issue(3, blocking=2, created='2026-11-09T00:00:00Z')],
            'o/hackathon': [issue(7), issue(8)],
        })  # fmt: skip
        report, _ = run(world)
        self.assertEqual([s[:2] for s in world.started], [('baron', 3), ('hackathon', 7), ('baron', 2), ('hackathon', 8)])
        self.assertEqual(report['cap'], 4)
        self.assertEqual([r['state'] for r in report['repos']['baron']['queue'] if r['number'] == 1], ['queued'])

    def test_running_workers_count_against_the_cap(self):
        panes = [{'paneId': f'p{n}', 'name': f'ticket-{n}', 'repoName': 'hackathon', 'status': 'running'} for n in (50, 51, 52)]
        world = FakeWorld({'o/baron': [issue(1), issue(2)]}, panes=panes)
        run(world)
        self.assertEqual(len(world.started), 1)

    def test_the_low_memory_cap_is_a_pure_function_of_free_memory(self):
        self.assertEqual([keeper.cap_for(gb) for gb in (16, 3.0, 2.9, 2.0, 1.2, 0.5, None)], [4, 4, 2, 2, 1, 0, 4])
        world = FakeWorld({'o/baron': [issue(1), issue(2), issue(3)]}, free=1.5)
        report, _ = run(world)
        self.assertEqual((report['cap'], len(world.started)), (1, 1))

    def test_free_memory_is_read_from_vm_stat(self):
        out = 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:  65536.\nPages inactive:  65536.\nPages wired down: 9.\n'
        found = keeper.free_memory_gb(run=lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ''))
        self.assertAlmostEqual(found, 2.0)


class Breach(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)

    def once(self, world, now, sources=SOURCES):
        return keeper.once(world=world, sources=sources, config=dict(keeper.DEFAULTS), out=self.out, now=now, env={})

    def test_posted_once_deduplicated_and_the_pass_exits_non_zero(self):
        refused = FakeWorld({'o/baron': [issue(1)]}, refuse={1})
        _, first = self.once(refused, now=0)
        self.assertEqual((first, refused.posted), (0, []), 'the first 10 minutes are a grace period')
        _, code = self.once(refused, now=11 * 60)
        self.assertEqual(code, 1)
        self.assertEqual(len(refused.posted), 1)
        title, context = refused.posted[0]
        self.assertIn('baron', title)
        self.assertIn('#1', context)
        self.assertIn('no Base line', context)
        _, again = self.once(refused, now=30 * 60)
        self.assertEqual((again, len(refused.posted)), (1, 1), 'an unchanged breach exits 1 and posts no second card')

    def test_an_open_pr_without_its_page_or_card_fails_the_pass(self):
        # pane/open_prs.py (owner, 2026-11-26): the keeper runs the open-PR check for every enforced repo and exits 1 on a breach.
        calls = []

        def run(repo, sources, dry_run):
            calls.append((repo, dry_run))
            return {'ok': repo != 'o/baron', 'breaches': [{'number': 7}] if repo == 'o/baron' else []}

        check = (lambda sources: ['o/baron', 'o/hackathon'], run)
        report, code = keeper.once(world=FakeWorld({}), sources=SOURCES, config=dict(keeper.DEFAULTS), out=self.out, now=0, env={},
                                   open_pr_check=check)  # fmt: skip
        self.assertEqual(code, 1)
        self.assertEqual(report['open_pr_breaches'], {'o/baron': [7]})
        self.assertEqual(calls, [('o/baron', False), ('o/hackathon', False)])

    def test_a_pass_checks_each_profiles_steps_against_their_budgets_once_and_a_failure_blocks_nothing(self):
        # T-73: agent.report wakes a pass, and each pass runs step_measures.check once per profile; a failing check is reported, not raised.
        calls = []

        def check(profile):
            calls.append(profile)
            if profile == 'sf-matt-pocock':
                raise RuntimeError('sessions.db is locked')
            return [{'run': 'r', 'step': 'build', 'posted': True}]

        report, code = keeper.once(world=FakeWorld({}), sources=SOURCES, config=dict(keeper.DEFAULTS), out=self.out, now=0, env={},
                                   budget_check=check)  # fmt: skip
        self.assertEqual(calls, ['sf-matt-ticket', 'sf-matt-pocock'])
        self.assertEqual(code, 0)
        self.assertEqual(report['over_budget']['sf-matt-ticket'][0]['step'], 'build')
        self.assertIn('locked', report['over_budget']['sf-matt-pocock']['error'])

    def test_each_step_end_event_runs_one_pass_and_so_one_check_per_profile(self):
        # agent.report (a profile agent step ends) wakes watch(); each wake runs one pass, which runs the budget check once per profile.
        queue = [{'kind': 'agent.report', 'epoch': 'e', 'gen': 1}, {'kind': 'agent.report', 'epoch': 'e', 'gen': 2}]
        calls = []

        def one_pass(**kw):
            return keeper.once(sources=SOURCES, out=self.out, now=0, env={}, budget_check=lambda profile: calls.append(profile) or [], **kw)

        with mock.patch('unblocker.once'):
            keeper.watch(world=FakeWorld({}), until=2, out=self.out, next_event=lambda cursor, **kw: queue.pop(0), once=one_pass)
        self.assertEqual(calls, ['sf-matt-ticket', 'sf-matt-pocock'] * 2)

    def test_a_new_reason_posts_again_and_a_cleared_repo_resets(self):
        world = FakeWorld({'o/baron': [issue(1)]}, refuse={1})
        self.once(world, now=0)
        self.once(world, now=11 * 60)
        world.refuse = set()
        world.start = lambda *a: (False, 'machine_busy')
        self.once(world, now=12 * 60)
        self.assertEqual(len(world.posted), 2)
        self.assertIn('machine_busy', world.posted[1][1])
        world.by_slug = {}
        _, code = self.once(world, now=13 * 60)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads((self.out / 'state.json').read_text())['since'], {})

    def test_a_full_cap_is_no_breach(self):
        panes = [{'paneId': f'p{n}', 'name': f'ticket-{n}', 'repoName': 'hackathon', 'status': 'running'} for n in range(60, 64)]
        world = FakeWorld({'o/baron': [issue(1)]}, panes=panes)
        self.once(world, now=0)
        _, code = self.once(world, now=60 * 60)
        self.assertEqual((code, world.posted, world.started), (0, [], []))

    def test_the_queue_shows_the_repos_merge_train_progress(self):
        # sf#413: the keeper reads the train's progress.json, so a train running for 27 minutes is visible on its page and JSON.
        import os
        from unittest import mock

        state = self.out / 'local-ci'
        with mock.patch.dict(os.environ, {'LOCAL_CI_DIR': str(state), 'LOCAL_CI_SESSION': ''}):
            sys.path.insert(0, str(ROOT / 'libexec'))
            import train_progress

            train_progress.Progress('o/baron').testing('train', 9, 21, 'tests', prs=[3, 8])
            self.once(FakeWorld({'o/baron': [issue(1)]}), now=0)
        data = json.loads((self.out / 'baron.json').read_text())
        self.assertEqual((data['train']['stage'], data['train']['line']), ('testing', 'testing train 9/21 tests (#3 #8)'))
        self.assertIn('testing train 9/21 tests (#3 #8)', (self.out / 'baron.html').read_text())
        self.assertIsNone(json.loads((self.out / 'hackathon.json').read_text())['train'])

    def test_the_queue_is_written_as_json_and_html(self):
        world = FakeWorld({'o/baron': [issue(1), issue(2, ('ready-for-agent', 'needs-info'))]})
        self.once(world, now=0)
        data = json.loads((self.out / 'baron.json').read_text())
        self.assertEqual([(r['number'], r['state']) for r in data['queue']], [(1, 'running'), (2, 'held')])
        page = (self.out / 'baron.html').read_text()
        self.assertTrue(page.startswith('<!doctype html>'))
        self.assertIn('labelled needs-info', page)


class Routing(unittest.TestCase):
    def test_each_worker_joins_its_repos_session(self):
        world = FakeWorld({'o/baron': [issue(1)], 'o/hackathon': [issue(2)]})
        run(world)
        self.assertEqual(sorted(world.started), [('baron', 1, BARON), ('hackathon', 2, CAREHUB)])

    def test_never_this_session_and_none_without_one(self):
        sources = {
            'software-factory': {'remote': 'https://github.com/o/sf', 'trackers': [], 'keeper': {'session': THIS_SESSION}},
            'nestle-vn': {'remote': 'https://github.com/o/n', 'trackers': [], 'keeper': {'session': None}},
        }
        world = FakeWorld({'o/sf': [issue(1)], 'o/n': [issue(2)]})
        report, _ = run(world, sources=sources)
        self.assertEqual(world.started, [])
        self.assertIn('no Session', report['repos']['software-factory']['why_not'])
        self.assertIn('no Session', report['repos']['nestle-vn']['why_not'])

    def test_the_harness_launches_into_the_session_it_is_given_not_the_callers(self):
        pane = harness.Pane(binary='runpane', env={'PANE_SESSION_DIR': f'/x/{THIS_SESSION}'}, joins=BARON)
        command = pane.command('Ticket: baron#1', '/tmp')
        self.assertEqual(command[command.index('--session') + 1], BARON)

    def test_the_real_sources_route_each_repo_to_its_own_session(self):
        sources = json.loads((ROOT / 'loop' / 'ticket-sources.json').read_text())
        config = dict(keeper.DEFAULTS)
        self.assertEqual(keeper.session_for('baron', sources['baron'], config, env={}), BARON)
        self.assertEqual(keeper.session_for('hackathon', sources['hackathon'], config, env={}), CAREHUB)
        self.assertEqual(
            keeper.session_for('nestle-vn', sources['nestle-vn'], config, env={}),
            '__orchestration_session_dac43fd2-f120-485a-ba34-ac77d525be41__',
        )
        self.assertIn('keeper', sources['software-factory'])
        for repo, source in sources.items():
            self.assertNotEqual(keeper.session_for(repo, source, config, env={}), THIS_SESSION)

    def test_dry_run_starts_nothing(self):
        world = FakeWorld({'o/baron': [issue(1)]})
        report, _ = run(world, dry_run=True)
        self.assertEqual(world.started, [])
        self.assertIn('dry', report['repos']['baron']['why_not'])


class Watch(unittest.TestCase):
    """The keeper waits through pane/events.py (#402), the one shared watch and cursor helper."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.handled = keeper.JournalPosition(Path(self.tmp.name) / 'c.json')

    def test_until_event_returns_an_event_of_the_default_kinds(self):
        asked = []

        def wait(binary, cursor, kinds, timeout):
            asked.append((binary, kinds, timeout))
            return {'gen': 6, 'epoch': 'e', 'kind': 'pr.merged'}

        event = keeper.next_event(self.handled, runpane='rp', wait=wait)
        self.assertEqual(event['kind'], 'pr.merged')
        self.assertEqual(asked[0], ('rp', ['pr.merged', 'agent.report', 'agent.blocked', 'panel.exited', 'pane.gone'], 600.0))

    def test_the_heartbeat_and_a_reset_return_none(self):
        for kind in ('_timeout', '_reset'):
            self.assertIsNone(keeper.next_event(self.handled, timeout_s=1, wait=lambda *a, kind=kind, **k: {'kind': kind}, sleep=self.fail))

    def test_a_failed_watch_waits_out_the_heartbeat_instead_of_spinning(self):
        waited = []
        failed = lambda *a, **k: {'kind': '_error', 'why': 'daemon down'}
        self.assertIsNone(keeper.next_event(self.handled, timeout_s=600, wait=failed, sleep=waited.append))
        self.assertEqual(waited, [600])

    def test_the_cursor_handles_each_event_once_across_restarts(self):
        event = {'gen': 6, 'epoch': 'e', 'kind': 'pr.merged'}
        self.assertFalse(self.handled.seen(event))
        self.handled.mark(event)
        again = keeper.JournalPosition(Path(self.tmp.name) / 'c.json')
        self.assertTrue(again.seen(event))
        self.assertEqual((again.epoch, again.gen), ('e', 6))
        self.assertFalse(again.seen({'gen': 7, 'epoch': 'e'}))

    def test_the_real_wait_reads_the_journal_with_since_and_epoch_never_a_named_cursor(self):
        self.handled.epoch, self.handled.gen = 'e', 41
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, '{"gen":42,"epoch":"e","kind":"pane.gone"}\n', '')

        original = subprocess.run
        subprocess.run = run
        try:
            event = keeper.next_event(self.handled, runpane='rp')
        finally:
            subprocess.run = original
        self.assertEqual(event['gen'], 42)
        self.assertIn('--since', calls[0])
        self.assertEqual(calls[0][calls[0].index('--since') + 1], '41')
        self.assertNotIn('--as', calls[0])


if __name__ == '__main__':
    unittest.main()
