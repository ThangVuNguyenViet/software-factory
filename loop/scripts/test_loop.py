import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import harness
import loop


OWN = {'here': {'trackers': ['docs/wayfinder']}}
# Stands in for GitHub's REST API: `gh api -i <path>` on PATH answers from the file in STUB_GH_ISSUES, so no test reaches the network,
# and fails without one. A GraphQL call, or any `gh` command other than `api`, fails the test: the loop reads GitHub through REST only.
STUB_GH = '''#!/usr/bin/env python3
import json, os, re, sys
path = os.environ.get('STUB_GH_ISSUES')
if not path:
    sys.exit('error connecting to api.github.com')
args = sys.argv[1:]
if args[:1] != ['api'] or 'graphql' in args:
    sys.exit('stub gh: the loop must use REST only, got: ' + ' '.join(args))
data = json.load(open(path))
url = next(a for a in args[1:] if not a.startswith('-') and not a.startswith('If-None-Match'))
route, _, query = url.partition('?')
params = dict(p.split('=', 1) for p in query.split('&') if '=' in p)
if re.fullmatch(r'repos/[^/]+/[^/]+/issues', route) and params.get('state') == 'open':
    body = [i for i in data['open'] if params.get('labels') in [l['name'] for l in i['labels']]]
elif re.fullmatch(r'repos/[^/]+/[^/]+/issues', route):
    body = data['titles']
elif re.fullmatch(r'repos/[^/]+/[^/]+/pulls', route):
    body = data.get('pulls', [])
elif route.endswith('/dependencies/blocked_by'):
    number = int(route.split('/')[-3])
    body = next(i for i in data['open'] if i['number'] == number)['_blocked_by']
elif re.fullmatch(r'repos/[^/]+/[^/]+/issues/\\d+', route):
    body = data['parents'][route.split('/')[-1]]
else:
    sys.exit('stub gh: unexpected path ' + url)
print('HTTP/2.0 200 OK\\nX-Ratelimit-Remaining: 4000\\nX-Ratelimit-Reset: 9999999999\\n')
print(json.dumps(body))
'''
stub = None


def setUpModule():
    global stub
    os.environ['LOOP_DRY'] = '1'  # an event in a test never closes an issue or removes a worktree
    os.environ['SKILL_RUN'] = '/nonexistent/skill-run'  # an event in a test never asks the decision model
    os.environ['LOOP_AO'] = '/nonexistent/ao'  # an event in a test never reads or starts an AO session
    os.environ['SDLC_CHECK'] = 'true'  # every ticket here passes `bin/sdlc check --gate start`
    stub = tempfile.TemporaryDirectory()
    gh = Path(stub.name, 'gh')
    gh.write_text(STUB_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    os.environ['PATH'] = f"{stub.name}:{os.environ['PATH']}"
    os.environ['SHIP_LEDGER_DIR'] = str(Path(stub.name, 'ledger'))  # ghcache's answers stay in the test's folder
    with_issues([])


def tearDownModule():
    stub.cleanup()


def with_issues(issues, titles=()):
    """GitHub as the test needs it: these open issues, these issue titles and states (for legacy files), an open PR closing each
    blocker that has a branch, and the parents the issues name."""
    import shutil
    shutil.rmtree(Path(stub.name, 'ledger'), ignore_errors=True)  # a fresh GitHub: no cached answer from an earlier test
    pulls, parents = [], {}
    for found in issues:
        for blocker in found['_blocked_by']:
            if blocker.get('_branch'):
                pulls.append({'number': 900 + blocker['number'], 'state': 'open', 'title': 'x', 'body': f"Closes #{blocker['number']}",
                              'head': {'ref': blocker['_branch']}, 'merged_at': None})
        if found.get('_parent'):
            parents[str(1000 + found['number'])] = {'number': 1000 + found['number'], 'title': found['_parent']}
    titles = [{'number': 2000 + n, 'title': t['title'], 'state': t['state'].lower()} for n, t in enumerate(titles)]
    path = Path(stub.name, 'issues.json')
    path.write_text(json.dumps({'open': issues, 'titles': titles, 'pulls': pulls, 'parents': parents}))
    os.environ['STUB_GH_ISSUES'] = str(path)


def issue(number, labels=('ready-for-agent',), assignees=0, blocked_by=(), parent=None):
    """One open issue as GitHub's REST API returns it."""
    blockers = [{'number': n, 'state': state.lower(), '_branch': branch} for n, state, branch in blocked_by]
    return {
        'number': number, 'title': f'Issue {number}', 'html_url': f'https://github.com/o/r/issues/{number}', 'updated_at': '2026-01-01T00:00:00Z',
        'assignees': [{'login': 'x'}] * assignees, 'labels': [{'name': name} for name in labels], 'body': '',
        'parent_issue_url': f'https://api.github.com/repos/o/r/issues/{1000 + number}' if parent else None, '_parent': parent,
        'issue_dependencies_summary': {'blocked_by': sum(1 for b in blockers if b['state'] == 'open'), 'total_blocked_by': len(blockers)},
        '_blocked_by': blockers,
    }


def make(root, effort, number, status, blocked='', title='T'):
    folder = Path(root, 'docs/wayfinder', effort, 'issues')
    folder.mkdir(parents=True, exist_ok=True)
    Path(folder, f'{number}-t.md').write_text(f'# {title}\n\nStatus: {status}\nType: task\nBlocked by: {blocked}\n')


class Sweep(unittest.TestCase):
    def run_sweep(self, build, active=0):
        with tempfile.TemporaryDirectory() as root:
            build(root)
            return loop.sweep(loop.tickets(Path(root), OWN), active)

    def test_resolved_blocker_clears_and_open_one_holds(self):
        def build(root):
            make(root, 'a', 1, 'resolved')
            make(root, 'a', 2, 'ready-for-agent', '1')
            make(root, 'a', 3, 'ready-for-agent', '4')
            make(root, 'a', 4, 'needs-info')
        found = self.run_sweep(build)
        self.assertEqual([t['number'] for t in found['queue']], [2])
        self.assertEqual([t['number'] for t in found['waiting']], [3])

    def test_built_blocker_lets_the_next_ticket_stack_on_its_branch(self):
        def build(root):
            make(root, 'a', 1, 'in-review (built on branch agent/x; acceptance open)')
            make(root, 'a', 2, 'ready-for-agent', '1')
        found = self.run_sweep(build)
        self.assertEqual([(t['number'], t['stack_on']) for t in found['queue']], [(2, 'agent/x')])

    def test_agents_at_work_use_up_the_room(self):
        def build(root):
            make(root, 'a', 4, 'ready-for-agent')
        found = self.run_sweep(build, active=loop.MAX_ACTIVE)
        self.assertEqual(found['queue'], [])
        self.assertEqual(found['held_for_room'], 1)

    def test_unknown_blocker_holds(self):
        found = self.run_sweep(lambda root: make(root, 'a', 2, 'ready-for-agent', '99'))
        self.assertEqual(found['queue'], [])

    def test_a_ticket_in_another_repository_is_queued_once_its_blocker_resolves(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as factory:
            make(factory, 'software-factory', 466, 'resolved')
            make(factory, 'software-factory', 469, 'ready-for-agent', '466')
            make(factory, 'software-factory', 470, 'ready-for-agent', '469')
            sources = {**OWN, 'software-factory': {'checkout': factory, 'trackers': ['docs/wayfinder']}}
            found = loop.sweep(loop.tickets(Path(root), sources), 0)
        self.assertEqual([(t['repo'], t['number']) for t in found['queue']], [('software-factory', 469)])
        self.assertEqual([t['number'] for t in found['waiting']], [470])
        self.assertTrue(Path(found['queue'][0]['path']).is_absolute())

    def test_the_same_number_in_two_repositories_is_judged_inside_its_own_effort(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as factory:
            make(root, 'here', 7, 'resolved')
            make(factory, 'software-factory', 7, 'needs-info')
            make(factory, 'software-factory', 8, 'ready-for-agent', '7')
            sources = {**OWN, 'software-factory': {'checkout': factory, 'trackers': ['docs/wayfinder']}}
            found = loop.sweep(loop.tickets(Path(root), sources), 0)
        self.assertEqual([t['number'] for t in found['waiting']], [8])

    def test_a_source_not_on_this_machine_lists_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            make(root, 'here', 1, 'ready-for-agent')
            sources = {**OWN, 'software-factory': {'checkout': str(Path(root, 'absent')), 'trackers': ['docs/wayfinder']}}
            self.assertEqual([t['repo'] for t in loop.tickets(Path(root), sources)], ['here'])

    def test_ao_sessions_of_the_loop_use_up_the_room_and_others_do_not(self):
        sources = {'here': {'project': 'here-p', 'trackers': []}, 'software-factory': {'trackers': []}}
        sessions = [{'id': 'a', 'projectId': 'here-p', 'issueId': '1', 'displayName': 'x'},
                    {'id': 'b', 'projectId': 'software-factory', 'issueId': '7', 'displayName': 'y'},
                    {'id': 'c', 'projectId': 'here-p', 'displayName': 'propose kfc'},
                    {'id': 'd', 'projectId': 'here-p', 'displayName': 'something else'},
                    {'id': 'e', 'projectId': 'elsewhere', 'issueId': '1', 'displayName': 'z'},
                    {'id': 'f', 'projectId': 'here-p', 'displayName': 'here ticket file 12: A file'}]
        every = [{'source': 'file', 'repo': 'here', 'number': 12}]
        self.assertEqual(harness.running_sessions(sessions, sources, every), ['here#1', 'software-factory#7', 'propose:kfc', 'here#12'])
        self.assertEqual(harness.running_sessions(None, sources), [])

    def test_the_room_left_by_running_sessions_holds_tickets_back(self):
        def build(root):
            make(root, 'a', 4, 'ready-for-agent')
        found = self.run_sweep(build, active=loop.MAX_ACTIVE)
        self.assertEqual((found['queue'], found['held_for_room']), ([], 1))

    def test_an_ao_that_cannot_be_read_stops_a_start_but_not_a_proposal(self):
        saved = os.environ.get('LOOP_AO')
        os.environ['LOOP_AO'] = '/nonexistent/ao'
        try:
            self.assertIsNone(harness.ao_sessions())
            with self.assertRaises(SystemExit):
                harness.ao_sessions(strict=True)
        finally:
            os.environ.pop('LOOP_AO') if saved is None else os.environ.__setitem__('LOOP_AO', saved)

    def test_review_list_names_pages_and_waiting_tickets(self):
        text = loop.review_list([{'effort': 'a', 'number': 5, 'title': 'Q', 'status': 'needs-info'}], [{'summary': 'S', 'report': 'r', 'pr': 9, 'commit': 'abc'}])
        self.assertIn('**Ship?** S (PR 9, abc)', text)
        self.assertIn('a #5: Q (needs-info)', text)

    def test_the_ship_scripts_notes_are_listed_as_pr_links_in_place_of_comments(self):
        note = {'repo': 'o/r', 'pr': 7, 'kind': 'ready-gate', 'head': 'b' * 40, 'text': 'Not ready to merge yet:\nno `ship/reviewed`.'}
        text = loop.review_list([], [], notes=[note])
        self.assertIn('### From the ship scripts', text)
        self.assertIn('- [o/r#7](https://github.com/o/r/pull/7) (ready-gate, `bbbbbbbbb`): Not ready to merge yet: no `ship/reviewed`.', text)
        self.assertNotIn('From the ship scripts', loop.review_list([], []))

    def test_review_list_leads_with_bluf_and_the_owners_request_and_passes_the_status_check(self):
        text = loop.review_list([{'effort': 'a', 'number': 5, 'title': 'Q', 'status': 'needs-info'}], [{'summary': 'S', 'report': 'r', 'pr': 9, 'commit': 'abc'}])
        lines = text.splitlines()
        self.assertEqual(lines[0], 'BLUF: 1 review page to ship, 1 ticket waiting on you, 0 tickets ready to start.')
        self.assertTrue(lines[1].startswith('R: owner: press Merge on each review page'))


def startable(number, repo='here', **extra):
    return {'repo': repo, 'base': '/b', 'effort': 'e', 'number': number, 'path': f'docs/wayfinder/e/issues/{number}-t.md', 'title': 'T', 'why': 'Nothing blocks it', 'stack_on': None, **extra}


class Proposal(unittest.TestCase):
    def split(self, tickets, pulls=(), ticket_days=1, effort_days=1):
        def days(base, path):
            return effort_days if path.name == 'e' else ticket_days
        return loop.proposal(tickets, list(pulls), days)

    def test_a_recent_ticket_is_proposed_with_its_signals(self):
        fresh, stale = self.split([startable(5)], [{'number': 9, 'state': 'OPEN', 'title': 'x', 'body': 'Ticket: 5', 'headRefName': 'b'}])
        self.assertEqual(stale, [])
        self.assertEqual(fresh[0]['open_pulls'], [9])
        self.assertIn('File changed 1 days ago, effort 1 days ago, open PR 9', loop.signal_text(fresh[0]))

    def test_an_old_file_an_idle_effort_or_a_merged_pr_moves_it_to_the_stale_list(self):
        self.assertEqual(self.split([startable(5)], ticket_days=15)[0], [])
        self.assertEqual(self.split([startable(5)], effort_days=15)[0], [])
        merged = [{'number': 9, 'state': 'MERGED', 'title': 'x', 'body': 'Ticket: 5', 'headRefName': 'b'}]
        fresh, stale = self.split([startable(5)], merged)
        self.assertEqual(fresh, [])
        self.assertIn('merged PR 9 names it', stale[0]['stale_because'])

    def test_a_bare_number_in_a_pr_does_not_name_a_ticket(self):
        pull = {'number': 5, 'state': 'MERGED', 'title': 'fix 5 things', 'body': 'see #5', 'headRefName': 'b'}
        self.assertEqual(self.split([startable(5)], [pull])[1], [])

    def test_an_unread_pr_list_says_unknown_and_is_not_stale(self):
        fresh, _ = loop.proposal([startable(5)], None, lambda base, path: 1)
        self.assertIn('PRs unknown', loop.signal_text(fresh[0]))

    def test_the_review_list_says_the_loop_starts_them_and_lists_running_and_parked(self):
        fresh, stale = self.split([startable(5)])
        text = loop.review_list([], [], fresh, stale, [{'number': 9, 'repo': 'here', 'effort': 'e', 'title': 'Per-key counts'}], ['here#7'], 4)
        self.assertIn('The loop starts these by itself', text)
        self.assertIn('**here ticket file 5**, e: T', text)
        self.assertIn('- here#7', text.split('## Running now')[1])
        self.assertIn('**9** here, e: Per-key counts', text.split('## Parked')[1])


    def test_ready_to_start_names_each_ticket_by_its_link_with_what_it_lacks_before_start(self):
        # Owner, 2026-11-15: every ticket mentioned is its GitHub link, and the start items are checked on the ticket (sdlc.json gate_start).
        issue = {**startable(5), 'source': 'github', 'repo': 'here', 'path': 'https://github.com/o/r/issues/5'}
        calls = []

        def run(command, **_):
            calls.append(command[-4:])
            return subprocess.CompletedProcess(command, 1, 'o/r#5 may not start yet:\n- research not saved: add a `Research:` line\n', '')

        gaps = loop.start_gaps([issue, startable(6)], run=run)
        self.assertEqual(calls, [['--repo', 'o/r', '--ticket', '5']], 'a legacy file is not asked')
        text = loop.review_list([], [], [{**issue, 'open_pulls': [], 'pulls_known': True, 'ticket_days': 1}], gaps=gaps)
        self.assertIn('**[here#5](https://github.com/o/r/issues/5)**', text)
        self.assertIn('Before `start`: research not saved: add a `Research:` line.', text)
        unreadable = loop.start_gaps([issue], run=lambda command, **_: subprocess.CompletedProcess(command, 2, '', 'no network'))
        self.assertEqual(unreadable, {})

    def test_ready_to_start_shows_the_brief_lines_a_ticket_leaves_out(self):
        # sf#205: before `start <n>` the owner sees what of the use case no open ticket covers; it never blocks the start.
        issue = {**startable(5), 'source': 'github', 'repo': 'here', 'path': 'https://github.com/o/r/issues/5'}
        said = ('o/r#5: every start item is on the ticket\n'
                'Left out of SALES-1: 2 lines no open ticket covers and the owner has not parked\n  · SALES-1.L01: ranks\n  · SALES-1.L02: CR\n')
        gaps = loop.start_gaps([issue], run=lambda command, **_: subprocess.CompletedProcess(command, 0, said, ''))
        self.assertEqual(gaps, {loop.label(issue): ['Left out of SALES-1: 2 lines']})
        text = loop.review_list([], [], [{**issue, 'open_pulls': [], 'pulls_known': True, 'ticket_days': 1}], gaps=gaps)
        self.assertIn('Left out of SALES-1: 2 lines no open ticket covers.', text)
        self.assertNotIn('Before `start`', text)

class Autostart(unittest.TestCase):
    AGENT = {'start': {'template': 'assets/start.md'}, 'propose': {'template': 'assets/propose.md'}}
    LANES = {'kfc': r'(?i)\bkfc\b', 'carehub': '(?i)carehub', 'factory': '^software-factory'}

    def ticket(self, number, repo='hackathon', effort='e', title='T'):
        return {'repo': repo, 'effort': effort, 'number': number, 'title': title}

    def tasks(self, proposed, running=(), room=4):
        return loop.autostart_tasks(proposed, list(running), {'max_running': room, 'lanes': self.LANES}, self.AGENT)

    def test_tickets_start_one_lane_at_a_time_within_the_room(self):
        proposed = [self.ticket(1, title='CareHub a'), self.ticket(2, title='CareHub b'), self.ticket(3, effort='kfc-x'), self.ticket(4, 'software-factory')]
        started = [t['ticket']['number'] for t in self.tasks(proposed, room=3)]
        self.assertEqual(started, [1, 3, 4])

    def test_a_ticket_with_a_live_ao_session_leaves_the_proposal(self):
        proposed = [self.ticket(1, title='CareHub a'), self.ticket(2, title='CareHub b')]
        self.assertEqual([t['number'] for t in loop.not_running(proposed, ['hackathon#1', 'propose:kfc'])], [2])

    def test_running_work_uses_up_the_room_and_is_not_started_twice(self):
        proposed = [self.ticket(1, title='CareHub a'), self.ticket(2, title='CareHub b')]
        self.assertEqual([t['ticket']['number'] for t in self.tasks(proposed, ['hackathon#1', 'x#9'], room=3)], [2])
        self.assertEqual(self.tasks(proposed, ['a#1', 'b#2', 'c#3', 'd#4']), [])

    def test_a_lane_with_nothing_to_start_and_nothing_running_gets_one_propose_task(self):
        tasks = self.tasks([self.ticket(1, title='CareHub a')], ['propose:factory'])
        self.assertEqual([(t['step'], t.get('lane')) for t in tasks], [('start', None), ('propose', 'kfc')])
        self.assertEqual(tasks[1]['project'], 'software-factory')
        lanes = {'kfc': {'match': r'(?i)\bkfc\b', 'project': 'hackathon'}}
        tasks = loop.autostart_tasks([], [], {'max_running': 4, 'lanes': lanes}, self.AGENT)
        self.assertEqual([(t['lane'], t['project']) for t in tasks], [('kfc', 'hackathon')])

    def test_park_patterns_hold_tickets_back(self):
        keep, held = loop.parked([self.ticket(1, title='KFC per-key counts'), self.ticket(2, title='KFC what-if')], [r'(?i)per-key'])
        self.assertEqual(([t['number'] for t in keep], [t['number'] for t in held]), ([2], [1]))

    def test_the_shipped_spec_parks_out_of_scope_work_and_names_the_lanes(self):
        spec = loop.load_spec()['autostart']
        keep, held = loop.parked([self.ticket(396, title="CareHub: a per-visitor model-cost limit on public channels"),
                                  self.ticket(397, title='CareHub: a head-to-head of Hermes Agent against our bot'),
                                  self.ticket(417, title="CareHub: Deploy becomes Chatbot, in Seller Center's layout")], spec['park'])
        self.assertEqual([t['number'] for t in keep], [397, 417])
        self.assertEqual(loop.lane_of(self.ticket(433, effort='kfc-headless-recommendation'), spec['lanes']), 'kfc')
        self.assertEqual(loop.lane_of(self.ticket(32, 'nestle-vn'), spec['lanes']), 'nestle')
        self.assertEqual(loop.lane_project(spec['lanes'], 'nestle'), 'nestle-vn')
        self.assertIs(spec['launch'], False, 'owner, 2026-11-15: two owner gates; the loop proposes and the owner starts')
        self.assertLessEqual(loop.max_running(spec), 4)
        self.assertNotIn('worker', spec, 'workers are AO sessions, not a headless command')


class AtMostFour(unittest.TestCase):
    """Owner, 2026-11-12: autostart, never more than 4 of the loop's sessions at once, whatever the config or environment says."""

    def test_the_cap_holds_against_config_and_environment(self):
        self.assertEqual(loop.max_running({'max_running': 4}), 4)
        self.assertEqual(loop.max_running({'max_running': 2}), 2)
        self.assertEqual(loop.max_running({'max_running': 12}), 4)
        with mock.patch.dict(os.environ, {'LOOP_MAX_ACTIVE': '9'}):
            self.assertEqual(loop.max_running({'max_running': 2}), 4)
        with mock.patch.dict(os.environ, {'LOOP_MAX_ACTIVE': '1'}):
            self.assertEqual(loop.max_running({'max_running': 4}), 1)

    def test_launch_starts_only_what_room_under_four_leaves(self):
        import launch

        tasks = [{'step': 'start', 'ticket': {'repo': 'hackathon', 'number': n}} for n in range(10)]
        picked = launch.todo({'tasks': tasks}, ['hackathon#90', 'hackathon#91', 'hackathon#92'], {'max_running': 12}, owner=False)
        self.assertEqual(len(picked), 1)
        self.assertEqual(launch.todo({'tasks': tasks}, [f'hackathon#{n}' for n in range(90, 94)], {'max_running': 4}, owner=False), [])


class Housekeep(unittest.TestCase):
    def test_housekeep_never_removes_a_worktree_or_counts_a_fresh_branch_as_merged(self):
        # hackathon's copy removed loop/hackathon/621, a clean worktree of live AO session hackathon-121 cut from origin/main with no
        # commits of its own, because `git branch --merged origin/main` lists such a branch (2026-11-12). Worktrees here are AO's.
        source = (Path(__file__).parent / 'housekeep.py').read_text()
        for pattern in (r"'worktree',\s*'remove'", r'worktree remove', r'--merged', r'rmtree'):
            self.assertIsNone(re.search(pattern, source), f'housekeep.py must not remove worktrees ({pattern}): AO removes a session\'s worktree '
                              'when it ends the session. If removal ever comes back, a branch with no commits of its own is never merged, and '
                              'a live AO session\'s, young, dirty, unpushed or in-use worktree stays (hackathon PR, housekeep two-step).')

    def test_git_calls_a_fresh_branch_merged_which_is_why_housekeep_must_not_use_it(self):
        with tempfile.TemporaryDirectory() as root:
            env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
            def git(*args):
                return subprocess.run(['git', '-C', root, *args], text=True, capture_output=True, check=True, env=env).stdout
            git('init', '-q', '-b', 'main')
            git('commit', '-q', '--allow-empty', '-m', 'first')
            git('branch', 'loop/hackathon/621')
            self.assertIn('loop/hackathon/621', git('branch', '--merged', 'main'), 'git lists a branch with no commits of its own as merged')
            self.assertEqual(git('rev-list', '--count', 'main..loop/hackathon/621').strip(), '0')

    def test_an_own_issue_a_merged_pr_closes_by_name_is_closed(self):
        import housekeep
        every = [{'source': 'github', 'own': True, 'number': 5}, {'source': 'github', 'own': True, 'number': 6},
                 {'source': 'github', 'own': False, 'number': 7}, {'source': 'file', 'number': 8}]
        pulls = [{'number': 40, 'state': 'MERGED', 'title': 'x', 'body': 'Closes #5'}, {'number': 41, 'state': 'OPEN', 'title': 'Fixes #6', 'body': ''},
                 {'number': 42, 'state': 'MERGED', 'title': 'Ticket: 6 and #60', 'body': 'Fixes #7 and #8'}]
        self.assertEqual(housekeep.issues_to_close(every, pulls), [{'number': 5, 'pr': 40, 'repo': None}])
        pulls += [{'number': 43, 'state': 'MERGED', 'title': 'y', 'body': 'Ticket: 9'}, {'number': 44, 'state': 'MERGED', 'title': 'z', 'body': 'Ticket: 10'},
                  {'number': 45, 'state': 'OPEN', 'title': 'Ticket: 10 part 2', 'body': ''}]
        every += [{'source': 'github', 'own': True, 'number': 9}, {'source': 'github', 'own': True, 'number': 10}]
        self.assertEqual([i['number'] for i in housekeep.issues_to_close(every, pulls)], [5, 9])

    def test_a_pr_that_only_mentions_a_ticket_in_prose_never_closes_it(self):
        import housekeep
        every = [{'source': 'github', 'own': True, 'number': 553}, {'source': 'github', 'own': True, 'number': 549}]
        pulls = [{'number': 818, 'state': 'MERGED', 'title': 'Releases as images',
                  'body': 'Closes #817\n- Production stays on systemd until the cutover (ticket 553).\nAfter ticket 549 merges.'}]
        self.assertEqual(housekeep.issues_to_close(every, pulls), [])
        pulls.append({'number': 900, 'state': 'MERGED', 'title': 'Cutover', 'body': 'Done.\n\nTicket: 553'})
        self.assertEqual([i['number'] for i in housekeep.issues_to_close(every, pulls)], [553])

    def test_another_repositorys_pr_never_closes_an_issue_here(self):
        import housekeep
        every = [{'source': 'github', 'own': True, 'repo': 'hackathon', 'number': 35}]
        pulls = [{'number': 38, 'state': 'MERGED', 'title': 'x', 'body': 'Closes #35', 'repo': 'software-factory'}]
        self.assertEqual(housekeep.issues_to_close(every, pulls), [])
        pulls.append({'number': 500, 'state': 'MERGED', 'title': 'y', 'body': 'Closes #35', 'repo': 'hackathon'})
        self.assertEqual(housekeep.issues_to_close(every, pulls), [{'number': 35, 'pr': 500, 'repo': 'hackathon'}])
        elsewhere = [{'source': 'github', 'own': False, 'repo': 'hackathon', 'number': 35}]
        self.assertEqual(housekeep.issues_to_close(elsewhere, pulls[:1]), [], "an untagged or other repository's PR never closes it")
        self.assertEqual(housekeep.issues_to_close(elsewhere, pulls), [{'number': 35, 'pr': 500, 'repo': 'hackathon'}])

    def test_a_ticket_finds_its_pr_in_its_own_repository_or_by_its_repository_name(self):
        ticket = {'source': 'github', 'own': False, 'repo': 'software-factory', 'number': 35}
        self.assertTrue(loop.mentions({'title': 'x', 'body': 'Closes #35.', 'repo': 'software-factory'}, ticket))
        self.assertTrue(loop.mentions({'title': 'x', 'body': 'Ticket: 35', 'repo': 'software-factory'}, ticket))
        self.assertTrue(loop.mentions({'title': 'x', 'body': 'Ticket: ThangVuNguyenViet/software-factory#35', 'repo': 'hackathon'}, ticket))
        self.assertFalse(loop.mentions({'title': 'x', 'body': 'Closes #35', 'repo': 'hackathon'}, ticket))
        self.assertFalse(loop.mentions({'title': 'x', 'body': 'Closes #35'}, ticket))
        own = {'source': 'github', 'own': True, 'repo': 'hackathon', 'number': 35}
        self.assertTrue(loop.mentions({'title': 'x', 'body': 'Fixes #35'}, own))

    def test_a_link_under_not_done_is_a_gap_not_a_ticket_the_pr_carries(self):
        # sf#284: the gaps stage makes a PR link an open ticket it does not carry under Not done; that link never names the ticket.
        ticket = {'source': 'github', 'own': True, 'repo': 'software-factory', 'number': 257}
        url = 'https://github.com/ThangVuNguyenViet/software-factory/issues/257'
        for body in (f'Closes #282\n\n## Not done\n\n- the pilot: {url}\n', 'Closes #282\n\n## Still missing\n\n- replies, software-factory#257\n',
                     'Closes #282\n\n**Not done here**\n- replies, Ticket: 257\n'):
            with self.subTest(body=body):
                self.assertFalse(loop.mentions({'title': 'x', 'body': body, 'repo': 'software-factory'}, ticket))
        outside = f'Ticket: 257\n\n## Not done\n\n- the pilot: {url}/258\n\n## Tests\n\n- ok\n'
        self.assertTrue(loop.mentions({'title': 'x', 'body': outside, 'repo': 'software-factory'}, ticket), 'a name outside the gaps still counts')

    def test_a_legacy_file_a_merged_pr_names_is_settled(self):
        import housekeep
        every = [{'source': 'file', 'number': 312, 'status': 'needs-triage', 'title': 'A job plans', 'path': 'docs/wayfinder/e/issues/312-a-job-plans.md'},
                 {'source': 'file', 'number': 320, 'status': 'in-progress', 'title': 'Gap', 'path': 'docs/wayfinder/e/issues/320-gap.md'},
                 {'source': 'file', 'number': 321, 'status': 'resolved', 'title': 'Old', 'path': 'docs/wayfinder/e/issues/321-old.md'}]
        pulls = [{'number': 50, 'state': 'MERGED', 'title': 'x', 'body': 'Ticket: docs/wayfinder/e/issues/312-a-job-plans.md', 'headRefName': 'a'},
                 {'number': 51, 'state': 'MERGED', 'title': 'x', 'body': '', 'headRefName': 'agent/320-gap'},
                 {'number': 52, 'state': 'OPEN', 'title': '320-gap part 2', 'body': '', 'headRefName': 'b'},
                 {'number': 53, 'state': 'MERGED', 'title': '321-old', 'body': '', 'headRefName': 'c'}]
        self.assertEqual([t['number'] for t in housekeep.files_to_settle(every, pulls)], [312])

    def test_another_repositorys_legacy_file_is_settled_only_by_its_own_prs(self):
        import housekeep
        every = [{'source': 'file', 'repo': 'hackathon', 'number': 312, 'status': 'needs-triage', 'title': 'A job plans',
                  'path': '/w/hackathon/docs/wayfinder/e/issues/312-a-job-plans.md'}]
        here = [{'number': 50, 'state': 'MERGED', 'title': '312-a-job-plans', 'body': '', 'headRefName': 'a'}]
        self.assertEqual(housekeep.files_to_settle(every, here), [])
        there = [{**here[0], 'repo': 'hackathon'}]
        self.assertEqual([(t['repo'], t['number']) for t in housekeep.files_to_settle(every, there)], [('hackathon', 312)])


class Pages(unittest.TestCase):
    def page(self, root, name, pr, merged=False):
        folder = Path(root, 'plans/reports', name)
        folder.mkdir(parents=True)
        Path(folder, 'request.json').write_text(json.dumps({'pr': pr, 'summary': name, 'commit': 'abc'}))
        if merged:
            Path(folder, 'merged.json').write_text('{}')

    def test_a_page_merged_on_github_or_by_the_button_is_not_pending(self):
        with tempfile.TemporaryDirectory() as root:
            self.page(root, 'ship-1', 1)
            self.page(root, 'ship-2', 2, merged=True)
            self.page(root, 'ship-3', 3)
            pending = loop.pending_pages(Path(root), everywhere=False, pulls=[{'number': 3, 'state': 'MERGED'}])
            self.assertEqual([p['pr'] for p in pending], [1])


class Launch(unittest.TestCase):
    SOURCES = {'hackathon': {'project': 'hackathon', 'remote': 'https://github.com/o/hackathon', 'trackers': []},
               'software-factory': {'project': 'software-factory', 'trackers': []}}

    def dispatch(self, tasks):
        import launch
        launch.LOOP.mkdir(parents=True, exist_ok=True)
        path = launch.LOOP / 'dispatch.json'
        saved = path.read_text() if path.exists() else None
        path.write_text(json.dumps({'tasks': tasks}))
        self.addCleanup(lambda: path.write_text(saved) if saved is not None else path.unlink())

    def ticket(self, number, repo='hackathon', source='github'):
        return {'step': 'start', 'template': 'assets/start.md',
                'ticket': {'source': source, 'repo': repo, 'number': number, 'title': f'T{number}', 'path': f'u/{number}'}}

    def test_the_owners_start_spawns_an_ao_session_for_the_issue_in_its_project(self):
        import launch
        self.dispatch([self.ticket(433), self.ticket(9, 'software-factory')])
        calls = []
        done = launch.launch(owner=True, sources=self.SOURCES, harness=harness.Ao(sessions=[], capacity=lambda p: None,
                             spawn=lambda c: calls.append(c) or SimpleNamespace(returncode=0, stdout='Spawned hackathon-9', stderr='')))
        self.assertEqual(done['launched'], ['hackathon#433', 'software-factory#9'])
        first = calls[0]
        self.assertEqual(first[1:6], ['spawn', '--project', 'hackathon', '--issue', '433'])
        self.assertEqual(first[first.index('--name') + 1], 'hackathon#433: T433')
        self.assertIn('"number": 433', first[first.index('--prompt') + 1])
        self.assertEqual(calls[1][1:6], ['spawn', '--project', 'software-factory', '--issue', '9'])

    def test_a_spawn_the_capacity_guard_refuses_is_not_started(self):
        import launch
        self.dispatch([self.ticket(433), self.ticket(9, 'software-factory')])
        asked, calls = [], []
        refuse = lambda project: asked.append(project) or ('capacity: spawn refused: swap is 95% used' if project == 'hackathon' else None)  # noqa: E731
        done = launch.launch(owner=True, sources=self.SOURCES, harness=harness.Ao(sessions=[], capacity=refuse,
                             spawn=lambda c: calls.append(c) or SimpleNamespace(returncode=0, stdout='Spawned', stderr='')))
        self.assertEqual(asked, ['hackathon', 'software-factory'], 'asked once per spawn, for its project')
        self.assertEqual(done['launched'], ['software-factory#9'])
        self.assertIn('swap is 95% used', done['failed']['hackathon#433'])
        self.assertEqual([c[3] for c in calls], ['software-factory'])

    def test_every_start_goes_through_the_macs_start_queue(self):
        import launch
        command = ['ao', 'spawn', '--project', 'hackathon', '--issue', '433', '--prompt', 'go']
        queued = launch.through_queue(command)
        self.assertEqual(queued[1:6], [str(launch.ROOT / 'bin/machine'), 'capacity', 'wait', '--project', 'hackathon'])
        self.assertEqual(queued[queued.index('--') + 1:], command)
        self.dispatch([self.ticket(433)])
        full = SimpleNamespace(returncode=3, stdout='', stderr='capacity: gave up after 600 s in the start queue: swap is 95% used')
        done = launch.launch(owner=True, sources=self.SOURCES, harness=harness.Ao(sessions=[], spawn=lambda c: full))
        self.assertIn('no room on the Mac', done['failed']['hackathon#433'])

    def test_a_ticket_with_a_live_ao_session_is_skipped(self):
        import launch
        self.dispatch([self.ticket(433), self.ticket(434)])
        calls = []
        live = [{'id': 'hackathon-7', 'projectId': 'hackathon', 'issueId': '433', 'displayName': 'x'}]
        done = launch.launch(owner=True, sources=self.SOURCES, harness=harness.Ao(sessions=live, capacity=lambda p: None,
                             spawn=lambda c: calls.append(c) or SimpleNamespace(returncode=0, stdout='', stderr='')))
        self.assertEqual((done['launched'], done['already_running']), (['hackathon#434'], ['hackathon#433']))
        self.assertEqual(len(calls), 1)

    def test_the_loop_starts_nothing_by_itself_while_launch_is_off(self):
        import launch
        self.dispatch([self.ticket(433)])
        off = {**loop.load_spec(), 'autostart': {**loop.load_spec()['autostart'], 'launch': False}}
        with mock.patch.object(launch, 'load_spec', return_value=off):
            done = launch.launch(sources=self.SOURCES, harness=harness.Ao(sessions=[], spawn=lambda c: self.fail('spawned without start <n>')))
        self.assertEqual((done['launched'], done['off'], done['would_launch']), ([], True, ['hackathon#433']))

    def test_the_loop_starts_only_within_the_room_when_launch_is_on(self):
        import launch
        tasks = [self.ticket(n) for n in (1, 2, 3)] + [{'step': 'eligibility', 'template': 'assets/eligibility.md', 'pending': {}}]
        live = [{'projectId': 'hackathon', 'issueId': '9', 'displayName': 'x'}]
        picked = launch.todo({'tasks': tasks}, harness.running_sessions(live, self.SOURCES), {'max_running': 2}, owner=False)
        self.assertEqual([launch.key(t) for t in picked], ['hackathon#1', 'eligibility'])
        self.assertEqual(len(launch.todo({'tasks': tasks}, [], {}, owner=True)), 4)

    def test_a_legacy_file_and_a_lane_start_without_an_issue_and_are_read_back_by_name(self):
        import launch
        file = self.ticket(12, source='file')
        command = harness.Ao().command(file, launch.session_name(file), self.SOURCES)
        self.assertNotIn('--issue', command)
        name = command[command.index('--name') + 1]
        self.assertEqual(name, 'hackathon ticket file 12: T12')
        lane = {'step': 'propose', 'template': 'assets/propose.md', 'lane': 'kfc', 'project': 'hackathon'}
        command = harness.Ao(agent='pi').command(lane, launch.session_name(lane), self.SOURCES)
        self.assertEqual(command[1:4] + command[command.index('--name'):command.index('--name') + 4], ['spawn', '--project', 'hackathon', '--name', 'propose kfc', '--agent', 'pi'])
        every = [{'source': 'file', 'repo': 'hackathon', 'number': 12}]
        back = harness.running_sessions([{'projectId': 'hackathon', 'displayName': name}, {'projectId': 'hackathon', 'displayName': 'propose kfc'}], self.SOURCES, every)
        self.assertEqual(back, ['hackathon#12', 'propose:kfc'])

    def test_a_failed_spawn_is_reported_and_the_rest_still_start(self):
        import launch
        self.dispatch([self.ticket(1), self.ticket(2)])
        answers = iter([SimpleNamespace(returncode=1, stdout='', stderr='project not found'), SimpleNamespace(returncode=0, stdout='', stderr='')])
        done = launch.launch(owner=True, sources=self.SOURCES, harness=harness.Ao(sessions=[], capacity=lambda p: None, spawn=lambda c: next(answers)))
        self.assertEqual((done['launched'], list(done['failed'])), (['hackathon#2'], ['hackathon#1']))

    def test_a_merge_posts_nothing_on_github_and_proposes_in_needs_review(self):
        # Owner, 2026-11-14: what can start is proposed in the agent chat (needs-review.md), never as a comment on the merged PR.
        import on_github
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return SimpleNamespace(returncode=0, stdout='{}', stderr='')

        with (
            mock.patch.object(on_github, 'git', lambda *a: None),
            mock.patch.object(on_github, 'after_merge', lambda *a: {'settled': {}}),
            mock.patch.object(on_github.ledger, 'loop_ran', lambda *a: None),
            mock.patch.object(on_github.ledger, 'record_loop_ran', lambda *a, **k: calls.append(['ledger', *a])),
            mock.patch.object(on_github.subprocess, 'run', run),
            mock.patch.object(on_github, 'LOOP', Path(tempfile.mkdtemp()) / 'loop'),
        ):
            done = on_github.handle('merge', 'o/r', 38)
        self.assertFalse([c for c in calls if c[0] == 'gh'], 'no gh call at all')
        self.assertFalse(hasattr(on_github, 'merge_comment'))
        self.assertIn(['ledger', 'o/r', 38], calls, 'the merge is still recorded once')
        self.assertTrue(any(str(c[1]).endswith('run_loop.py') for c in calls if c[0] != 'ledger'), 'the loop still runs')
        self.assertNotIn('commented', done)

    def test_an_issue_and_a_ticket_file_with_one_number_read_apart(self):
        both = [{'source': 'github', 'repo': 'hackathon', 'number': 1, 'title': 'Issue'}, {'source': 'file', 'repo': 'hackathon', 'number': 1, 'title': 'File'}]
        self.assertEqual([loop.label(t) for t in both], ['hackathon#1', 'hackathon ticket file 1'])

    def test_a_merge_ci_ticket_or_ended_worker_runs_the_loop(self):
        import on_github
        self.assertEqual(on_github.EVENTS, {'merge': 'merge', 'ci': 'ci', 'ticket': 'merge', 'done': 'thread-done'})
        spec = loop.load_spec()
        self.assertTrue(set(on_github.EVENTS.values()) <= set(spec['events']))

    def test_a_worker_prompt_carries_the_routine_steps(self):
        import launch
        text = launch.prompt({'step': 'start', 'template': 'assets/start.md', 'ticket': {'repo': 'h', 'number': 1}})
        self.assertIn('Routine steps you take yourself', text)

    def test_a_ui_ticket_starts_with_the_ui_research_procedure(self):
        import launch
        ui = launch.prompt({'step': 'start', 'template': 'assets/start.md', 'ticket': {'repo': 'h', 'number': 2, 'title': 'CareHub landing page', 'body': ''}})
        self.assertTrue(ui.startswith('This ticket builds UI. Start with the ui-research procedure'))
        self.assertIn('procedures/ui-research', ui)
        api = launch.prompt({'step': 'start', 'template': 'assets/start.md', 'ticket': {'repo': 'h', 'number': 3, 'title': 'Retry the webhook', 'body': 'queue'}})
        self.assertNotIn('ui-research', api)

    def test_a_worker_prompt_names_its_ticket_never_waits_and_never_merges(self):
        import launch
        text = launch.prompt({'step': 'start', 'template': 'assets/start.md', 'ticket': {'repo': 'h', 'number': 433}})
        self.assertIn('"number": 433', text)
        self.assertIn('unattended', text)
        self.assertIn('starts the one code review of the head', text)
        self.assertIn('Never merge', text)
        self.assertNotIn('{queue}', text)
        text = launch.prompt({'step': 'propose', 'template': 'assets/propose.md', 'lane': 'kfc', 'project': 'hackathon'})
        self.assertIn('Lane: kfc', text)
        self.assertIn('without waiting', text)

    def test_no_template_assumes_a_claude_project(self):
        for path in sorted(loop.SKILL.glob('assets/*.md')) + [loop.SKILL / 'loop.yaml', loop.SKILL / 'runner.md']:
            text = path.read_text()
            for gone in ('/mnt/project-files', 'claude.ai/artifact', 'Project thread', '.claude/skills/ticket-loop', 'claude -p'):
                self.assertNotIn(gone, text, f'{path.name} still names {gone}')


class Start(unittest.TestCase):
    AGENT = {'start': {'template': 'assets/start.md'}}

    def ticket(self, number, status='ready-for-agent', repo='here', effort='e'):
        return {'repo': repo, 'effort': effort, 'number': number, 'path': f'{repo}/{number}.md', 'title': 'T', 'status': status, 'note': status, 'type': 'task', 'blockers': []}

    def test_only_the_named_ticket_gets_a_start_task(self):
        tasks = loop.start_tasks(['5'], [self.ticket(5), self.ticket(6)], self.AGENT)
        self.assertEqual([t['ticket']['number'] for t in tasks], [5])

    def test_a_ticket_that_cannot_start_is_refused(self):
        with self.assertRaises(SystemExit):
            loop.start_tasks(['5'], [self.ticket(5, 'needs-triage')], self.AGENT)

    def test_a_number_two_repositories_share_must_name_its_repository(self):
        every = [self.ticket(5), self.ticket(5, repo='software-factory', effort='f')]
        with self.assertRaises(SystemExit):
            loop.start_tasks(['5'], every, self.AGENT)
        self.assertEqual(loop.start_tasks(['software-factory#5'], every, self.AGENT)[0]['ticket']['repo'], 'software-factory')


class Issues(unittest.TestCase):
    def frontier(self, *issues, active=0):
        with_issues(list(issues))
        with tempfile.TemporaryDirectory() as root:
            return loop.sweep(loop.every_ticket(Path(root), OWN), active)

    def test_an_open_unassigned_ready_issue_with_no_open_blockers_can_start(self):
        ticket = self.frontier(issue(5, labels=('ready-for-agent', 'wayfinder:research'), parent='The map'))['startable'][0]
        self.assertEqual((ticket['source'], ticket['number'], ticket['type'], ticket['effort']), ('github', 5, 'research', 'The map'))

    def test_an_assigned_issue_is_claimed(self):
        self.assertEqual(self.frontier(issue(5, assignees=1))['startable'], [])

    def test_labels_that_hold_a_ticket_back_win_over_ready_for_agent(self):
        for label in ('parked', 'needs-info', 'ready-for-human'):
            self.assertEqual(self.frontier(issue(5, labels=('ready-for-agent', label)))['startable'], [], label)

    def test_an_open_blocker_holds_and_a_closed_one_clears(self):
        found = self.frontier(issue(5, blocked_by=[(1, 'OPEN', None)]), issue(6, blocked_by=[(1, 'CLOSED', None)]))
        self.assertEqual([t['number'] for t in found['startable']], [6])
        self.assertEqual([(t['number'], t['blocked_by']) for t in found['waiting']], [(5, [1])])

    def test_an_open_blocker_with_an_open_pr_lets_the_ticket_stack_on_its_branch(self):
        found = self.frontier(issue(5, blocked_by=[(1, 'OPEN', 'claude/x')]))
        self.assertEqual([(t['number'], t['stack_on']) for t in found['startable']], [(5, 'claude/x')])

    def test_one_built_blocker_does_not_clear_another_that_is_not(self):
        self.assertEqual(self.frontier(issue(5, blocked_by=[(1, 'OPEN', 'claude/x'), (2, 'OPEN', None)]))['startable'], [])

    def test_an_issue_and_an_unrelated_file_with_one_number_stay_apart(self):
        with tempfile.TemporaryDirectory() as root:
            make(root, 'a', 5, 'resolved')
            make(root, 'a', 6, 'ready-for-agent', '5')
            with_issues([issue(5, blocked_by=[(9, 'OPEN', None)])])
            found = loop.sweep(loop.every_ticket(Path(root), OWN), 0)
        self.assertEqual([(t['source'], t['number']) for t in found['startable']], [('file', 6)])
        self.assertEqual([(t['source'], t['number']) for t in found['waiting']], [('github', 5)])

    def test_closing_the_issue_that_carries_a_file_settles_it_and_clears_what_it_blocked(self):
        with tempfile.TemporaryDirectory() as root:
            make(root, 'a', 1, 'ready-for-agent')
            make(root, 'a', 2, 'ready-for-agent', '1')
            with_issues([], [{'title': 'Work (ticket 1)', 'state': 'CLOSED'}])
            before = Path(root, 'docs/wayfinder/a/issues/1-t.md').read_text()
            found = loop.sweep(loop.every_ticket(Path(root), OWN), 0)
            self.assertEqual(Path(root, 'docs/wayfinder/a/issues/1-t.md').read_text(), before)
        self.assertEqual([t['number'] for t in found['startable']], [2])

    def test_an_open_issue_that_carries_a_file_keeps_the_file_from_starting_and_blockers_held(self):
        with tempfile.TemporaryDirectory() as root:
            make(root, 'a', 1, 'ready-for-agent')
            make(root, 'a', 2, 'ready-for-agent', '1')
            with_issues([], [{'title': 'Work (ticket 1)', 'state': 'OPEN'}])
            found = loop.sweep(loop.every_ticket(Path(root), OWN), 0)
        self.assertEqual(found['startable'], [])
        self.assertEqual([t['number'] for t in found['waiting']], [2])

    def test_every_source_on_github_is_read_and_one_elsewhere_is_not(self):
        sources = {'here': {'trackers': []}, 'factory': {'remote': 'https://github.com/acme/factory', 'trackers': []}, 'local': {'remote': '/tmp/none', 'trackers': []}}
        with_issues([issue(5)])
        with tempfile.TemporaryDirectory() as root:
            found = loop.every_ticket(Path(root), sources)
        self.assertEqual([(t['repo'], t['own']) for t in found], [('here', True), ('factory', False)])

    def test_an_issue_reaches_the_proposal_and_a_pr_closing_it_is_counted(self):
        with_issues([issue(5)])
        with tempfile.TemporaryDirectory() as root:
            startable = loop.sweep(loop.every_ticket(Path(root), OWN), 0)['startable']
        fresh, stale = loop.proposal(startable, [{'number': 9, 'state': 'OPEN', 'title': 't', 'body': 'Closes #5', 'headRefName': 'x'}, {'number': 8, 'state': 'OPEN', 'title': 'about 15 and 500', 'body': '', 'headRefName': 'y'}])
        ticket = (fresh + stale)[0]
        self.assertEqual(ticket['open_pulls'], [9])
        self.assertIn('Issue updated', loop.signal_text(ticket))

    def test_an_issue_and_a_file_with_one_number_start_the_issue(self):
        with tempfile.TemporaryDirectory() as root:
            make(root, 'a', 5, 'ready-for-agent')
            with_issues([issue(5)])
            tasks = loop.start_tasks(['5'], loop.every_ticket(Path(root), OWN), {'start': {'template': 'x'}})
        self.assertEqual(tasks[0]['ticket']['source'], 'github')

    def test_an_issue_waiting_on_the_owner_reaches_the_owners_list(self):
        with_issues([issue(5, labels=('needs-info',), parent='The map')])
        with tempfile.TemporaryDirectory() as root:
            self.assertIn('The map #5: Issue 5 (needs-info)', loop.review_list(loop.every_ticket(Path(root), OWN), []))

    def test_the_loop_reads_github_through_rest_only(self):
        # 2026-11-12: the GraphQL quota ran out and stopped every loop run. The stand-in gh refuses GraphQL and any `gh pr`/`gh issue`
        # read (those go through GraphQL); this checks no script of the sweep or the merge reaction names one again.
        for name in ('loop.py', 'sweep.py', 'after_merge.py', 'eligibility.py', 'reactor.py', 'needs_review.py'):
            text = (loop.SKILL / 'scripts' / name).read_text()
            for read in ("'graphql'", "'pr', 'view'", "'pr', 'list'", "'issue', 'view'", "'issue', 'list'"):
                self.assertNotIn(read, text, f'{name} reads GitHub through GraphQL ({read})')

    def test_a_github_it_cannot_read_stops_the_run_instead_of_looking_empty(self):
        saved = os.environ.pop('STUB_GH_ISSUES')
        try:
            with tempfile.TemporaryDirectory() as root, self.assertRaises(SystemExit) as stopped:
                loop.every_ticket(Path(root), OWN)
            self.assertIn("could not read GitHub's issues", str(stopped.exception))
        finally:
            os.environ['STUB_GH_ISSUES'] = saved


class Spec(unittest.TestCase):
    def test_every_event_step_and_agent_template_exists(self):
        spec = loop.load_spec()
        for event, steps in spec['events'].items():
            for name in steps:
                self.assertIn(name, spec['run'], f'{event} names a step that is not defined')
        for step in spec['run'].values():
            self.assertTrue((loop.SKILL / step['script']).exists())
        for step in spec['agent'].values():
            self.assertTrue((loop.SKILL / step['template']).exists())

    def test_the_queue_decides_the_agent_tasks(self):
        agent = loop.load_spec()['agent']
        self.assertEqual([t['step'] for t in loop.tasks_for([{'number': 1}, {'number': 2}], agent)], ['start', 'start'])
        self.assertEqual(loop.tasks_for([], agent), [])

    def test_an_event_writes_a_proposal_and_start_tasks_within_the_room(self):
        import run_loop
        done = run_loop.run_event('ship')
        self.assertTrue({'housekept', 'proposal', 'stale', 'parked', 'running', 'review', 'dispatch', 'to_close', 'not_checked'} <= set(done))
        self.assertTrue(json.loads(done['housekept'])['dry'])
        written = json.loads(Path(done['dispatch']).read_text())
        room = loop.load_spec()['autostart']['max_running']
        worktree_tasks = [t for t in written['tasks'] if t['step'] != 'eligibility']  # the eligibility task needs no worktree, so no room
        self.assertLessEqual(len(worktree_tasks) + len(written['running']), max(room, len(written['running'])))
        self.assertTrue(all(t['step'] in ('start', 'propose', 'eligibility') for t in written['tasks']))
        self.assertIn('to_close', written)
        parked = {(t['repo'], t['number']) for t in written['parked']}
        self.assertFalse(parked & {(t['ticket']['repo'], t['ticket']['number']) for t in written['tasks'] if t['step'] == 'start'})
        self.assertIn('The loop starts these by itself', Path(done['review']).read_text())

    def test_an_event_never_changes_a_ticket(self):
        import run_loop
        def contents():
            return {t['path']: Path(t['base'], t['path']).read_text(errors='replace') for t in loop.tickets()}
        before = contents()
        run_loop.run_event('merge')
        self.assertEqual(contents(), before)

    @unittest.skipUnless(shutil.which('uv'), 'needs uv')
    def test_the_runner_works_on_a_python_with_no_pyyaml(self):
        script = Path(__file__).with_name('run_loop.py')  # the stub gh and LOOP_AO reach it through the environment
        done = subprocess.run([sys.executable, '-S', str(script), '--event', 'merge'], text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('dispatch', json.loads(done.stdout))

    def test_an_unknown_event_is_refused(self):
        import run_loop
        with self.assertRaises(SystemExit):
            run_loop.run_event('tuesday')


if __name__ == '__main__':
    unittest.main()
