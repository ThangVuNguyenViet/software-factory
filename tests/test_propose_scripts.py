"""The scripts behind proposing an idea (skills/propose): wayfinder-frontier, grill-log, find-prior-research and file-tickets.
GitHub is replaced by tests/fixtures/propose/fake_gh.py, which answers from responses recorded from GitHub on 2026-11-11."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / 'libexec'
FIXTURES = ROOT / 'tests' / 'fixtures' / 'propose'
REPO = 'ThangVuNguyenViet/software-factory'

TICKETS = """
repo: ThangVuNguyenViet/software-factory
map: 13
tickets:
  - key: sort
    title: Night watch sorts incidents by fixed rules
    body: |
      Base: loop/scripts/run_loop.py
      ## Why
      Sorting first.
  - key: wake
    title: Night watch wakes the cloud agent
    type: research
    labels: [needs-triage]
    blocked_by: [sort, 15]
    body: |
      ## Why
      Then wake.
"""


class GitHubCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: subprocess.run(['rm', '-rf', str(self.dir)], check=False))
        gh = self.dir / 'gh'
        gh.write_text(f'#!/bin/sh\nexec {sys.executable} {FIXTURES / "fake_gh.py"} "$@"\n')
        gh.chmod(0o755)
        self.state = self.dir / 'gh-state.json'
        recorded15 = json.loads((FIXTURES / 'recorded' / 'issue-15.json').read_text())
        self.write_state(
            {
                'issues': {REPO: [recorded15, self.issue(13, 'Wayfinder: production night watch')]},
                'sub_issues': {},
                'blocked_by': {},
                'calls': [],
                'next': 100,
            }
        )
        self.env = {**os.environ, 'FACTORY_GH': str(gh), 'FAKE_GH_STATE': str(self.state)}

    def issue(self, number, title):
        return {
            'id': 7_000_000_000 + number,
            'number': number,
            'title': title,
            'html_url': f'https://github.com/{REPO}/issues/{number}',
            'body': '',
        }

    def write_state(self, value):
        self.state.write_text(json.dumps(value))

    def read_state(self):
        return json.loads(self.state.read_text())

    def run_bin(self, name, *arguments, stdin=None):
        return subprocess.run(
            [str(BIN / name), *arguments], capture_output=True, text=True, env=self.env, cwd=self.dir, input=stdin, check=False
        )


class WayfinderFrontier(GitHubCase):
    def test_one_call_returns_destination_notes_and_the_open_unblocked_unclaimed_children(self):
        run = self.run_bin('wayfinder-frontier', '13')
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result['map']['number'], 13)
        self.assertTrue(result['destination'].startswith('CareHub production errors'))
        self.assertIn('scripts first', result['notes'])
        self.assertIn('decisions so far', result['sections'])
        # 404 is closed, 406 to 409 wait on 405, which is open; 405's only blocker, 404, is closed.
        self.assertEqual([child['number'] for child in result['frontier']], [405])
        self.assertEqual(result['frontier'][0]['repository'], 'ThangVuNguyenViet/hackathon')
        self.assertFalse(result['truncated'])
        calls = self.read_state()['calls']
        self.assertEqual(len(calls), 1)
        self.assertIn('number=13', calls[0])
        self.assertIn('owner={owner}', calls[0])

    def test_a_full_reference_names_the_repository(self):
        run = self.run_bin('wayfinder-frontier', 'https://github.com/ThangVuNguyenViet/software-factory/issues/13')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('owner=ThangVuNguyenViet', self.read_state()['calls'][0])

    def test_assigned_parked_and_blocked_children_are_not_on_the_frontier(self):
        loader = SourceFileLoader('wayfinder_frontier', str(BIN / 'wayfinder-frontier'))
        module = module_from_spec(spec_from_loader('wayfinder_frontier', loader))
        loader.exec_module(module)
        frontier = module.frontier
        response = json.loads((FIXTURES / 'recorded' / 'frontier-map-13.json').read_text())
        children = response['data']['repository']['issue']['subIssues']['nodes']
        children[1]['assignees']['totalCount'] = 1
        self.assertEqual(frontier(response)['frontier'], [])
        children[1]['assignees']['totalCount'] = 0
        children[1]['labels']['nodes'].append({'name': 'parked'})
        self.assertEqual(frontier(response)['frontier'], [])

    def test_a_bad_reference_says_how_to_name_a_map(self):
        run = self.run_bin('wayfinder-frontier', 'map-thirteen')
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('give 13, #13, owner/repo#13', run.stderr)


class GrillLog(GitHubCase):
    ROUND: ClassVar[list] = [
        {'question': 'Which product goes first?', 'answer': 'CareHub'},
        {'question': 'May runbooks deploy?', 'answer': 'No, report only'},
    ]

    def test_each_round_is_appended_numbered_and_a_repeat_adds_nothing(self):
        first = self.run_bin('grill-log', 'append', 'night-watch', '--round', '-', '--idea', 'night watch', stdin=json.dumps(self.ROUND))
        self.assertEqual(json.loads(first.stdout)['appended'], 2, first.stderr)
        again = self.run_bin('grill-log', 'append', 'night-watch', '--round', '-', stdin=json.dumps({'answers': self.ROUND}))
        self.assertEqual(
            json.loads(again.stdout), {'log': str(Path('docs/wayfinder/night-watch/assets/grill-log.jsonl')), 'appended': 0, 'skipped': 2}
        )
        second = self.run_bin(
            'grill-log', 'append', 'night-watch', '--round', '-', stdin=json.dumps([{'question': 'Alert by?', 'answer': 'Email'}])
        )
        self.assertEqual(json.loads(second.stdout)['appended'], 1)
        entries = json.loads(self.run_bin('grill-log', 'show', 'night-watch').stdout)
        self.assertEqual([(entry['round'], entry['answer']) for entry in entries], [(1, 'CareHub'), (1, 'No, report only'), (2, 'Email')])
        self.assertEqual(entries[0]['idea'], 'night watch')

    def test_a_round_without_answers_is_refused(self):
        run = self.run_bin('grill-log', 'append', 'night-watch', '--round', '-', stdin='[{"question": "Who?"}]')
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('a round is a JSON list', run.stderr)
        self.assertFalse((self.dir / 'docs').exists())


class FindPriorResearch(GitHubCase):
    def setUp(self):
        super().setUp()
        memory, research = self.dir / 'memory', self.dir / 'research'
        memory.mkdir()
        research.mkdir()
        (memory / 'owner-explainers.md').write_text('# Explainer pages\nThe owner wants an explainer page for each idea.\n')
        (memory / 'unrelated.md').write_text('# Billing\nInvoices go out monthly.\n')
        (research / 'explainer-render.md').write_text('# Rendering explainers from JSON\nThe explainer is drawn by script.\n')
        assets = self.dir / 'docs' / 'wayfinder' / 'night-watch' / 'assets'
        assets.mkdir(parents=True)
        (assets / 'contract.md').write_text('# Night watch contract\nRunbooks are report-only.\n')
        self.env |= {'FACTORY_MEMORY_DIRS': str(memory), 'FACTORY_RESEARCH_DIRS': str(research)}
        self.run_bin(
            'grill-log',
            'append',
            'night-watch',
            '--round',
            '-',
            stdin=json.dumps([{'question': 'Does the explainer page show each actor?', 'answer': 'Yes, one screen each'}]),
        )

    def search(self, *terms):
        run = self.run_bin('find-prior-research', *terms, '--repo', REPO)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def test_hits_from_every_source_are_ranked_together(self):
        result = self.search('explainer', 'page')
        self.assertEqual(result['terms'], ['explainer', 'page'])
        sources = {hit['source'] for hit in result['hits']}
        self.assertEqual(sources, {'memory', 'research', 'grill', 'issue'})
        self.assertEqual(result['hits'][0]['matched'], ['explainer', 'page'])
        scores = [hit['score'] for hit in result['hits']]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertNotIn('unrelated.md', json.dumps(result))
        issues = {hit['title'] for hit in result['hits'] if hit['source'] == 'issue'}
        self.assertEqual(
            issues,
            {
                '#11 The owner sees an idea explainer before its tickets are written',
                '#15 Explainer pages are rendered from data by a script',
            },
        )

    def test_an_answered_grill_question_is_found_with_its_answer(self):
        grill = [hit for hit in self.search('actor', 'screen')['hits'] if hit['source'] == 'grill']
        self.assertEqual(len(grill), 1)
        self.assertIn('Yes, one screen each', grill[0]['snippet'])
        self.assertTrue(grill[0]['ref'].endswith('grill-log.jsonl:1'))

    def test_effort_assets_are_searched(self):
        hits = self.search('runbooks')['hits']
        self.assertEqual([hit['source'] for hit in hits], ['asset'])
        self.assertEqual(hits[0]['title'], 'Night watch contract')

    def test_common_and_short_words_are_dropped(self):
        run = self.run_bin('find-prior-research', 'the', 'an', '--no-issues')
        self.assertEqual(run.returncode, 2)


class FileTickets(GitHubCase):
    def file(self, text=TICKETS, *flags):
        path = self.dir / 'tickets.yaml'
        path.write_text(text)
        run = self.run_bin('file-tickets', str(path), *flags)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def test_tickets_are_created_with_labels_as_sub_issues_of_the_map_with_their_blockers(self):
        result = self.file()
        self.assertEqual([(t['key'], t['number'], t['created']) for t in result['tickets']], [('sort', 101, True), ('wake', 102, True)])
        state = self.read_state()
        created = {issue['number']: issue for issue in state['issues'][REPO]}
        self.assertEqual([label['name'] for label in created[101]['labels']], ['ready-for-agent', 'wayfinder:task'])
        self.assertEqual([label['name'] for label in created[102]['labels']], ['ready-for-agent', 'wayfinder:research', 'needs-triage'])
        self.assertEqual(state['sub_issues'][f'{REPO}#13'], [created[101]['id'], created[102]['id']])
        self.assertEqual(state['blocked_by'][f'{REPO}#102'], [created[101]['id'], created[15]['id']])
        self.assertEqual(result['linked'], [101, 102])
        self.assertEqual(result['blocked'], [[102, 101], [102, 15]])

    def test_a_re_run_creates_nothing_new(self):
        self.file()
        before = self.read_state()
        result = self.file()
        after = self.read_state()
        self.assertEqual([t['created'] for t in result['tickets']], [False, False])
        self.assertEqual((result['linked'], result['blocked']), ([], []))
        self.assertEqual(
            {k: after[k] for k in ('issues', 'sub_issues', 'blocked_by')}, {k: before[k] for k in ('issues', 'sub_issues', 'blocked_by')}
        )
        posts = [call for call in after['calls'][len(before['calls']) :] if '--method' in call]
        self.assertEqual(posts, [])

    def test_a_ticket_whose_title_already_exists_is_reused_and_still_linked(self):
        state = self.read_state()
        state['issues'][REPO].append(self.issue(50, 'Night watch sorts incidents by fixed rules'))
        self.write_state(state)
        result = self.file()
        self.assertEqual([(t['number'], t['created']) for t in result['tickets']], [(50, False), (101, True)])
        self.assertEqual(result['blocked'], [[101, 50], [101, 15]])
        self.assertIn(50, result['linked'])

    def test_a_dry_run_only_reads(self):
        result = self.file(TICKETS, '--dry-run')
        self.assertTrue(result['dry_run'])
        self.assertEqual([t['created'] for t in result['tickets']], [True, True])
        self.assertEqual([call for call in self.read_state()['calls'] if '--method' in call], [])

    def test_a_blocker_that_is_neither_a_key_nor_an_issue_is_refused_before_anything_is_filed(self):
        path = self.dir / 'tickets.yaml'
        path.write_text(TICKETS.replace('[sort, 15]', '[sorting]'))
        run = self.run_bin('file-tickets', str(path))
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("blocked by 'sorting'", run.stderr)
        self.assertEqual(self.read_state()['calls'], [])

    def test_a_task_ticket_without_a_base_line_is_refused_before_anything_is_filed(self):
        path = self.dir / 'tickets.yaml'
        path.write_text(TICKETS.replace('      Base: loop/scripts/run_loop.py\n', ''))
        run = self.run_bin('file-tickets', str(path))
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('has no `Base:` line', run.stderr)
        self.assertEqual(self.read_state()['calls'], [])

    def test_a_research_ticket_needs_no_base(self):
        result = self.file()
        self.assertEqual(len(result['tickets']), 2)


if __name__ == '__main__':
    unittest.main()
