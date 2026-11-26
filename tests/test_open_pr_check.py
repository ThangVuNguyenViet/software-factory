"""Every open PR has its review page and a waiting card (pane/open_prs.py, owner 2026-11-26). Fakes stand in for gh and runpane:
a FakeWorld for the checker, fake binaries for the CLI. Nothing reaches the network or Pane."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import batch_page
import ledger
import open_prs

BARON = '__orchestration_session_464027ee-a1e5-40f0-92f2-97bc84f4c7c0__'
CAREHUB = '__orchestration_session_79e4d422-03f9-41a1-a645-7ffa2ec2108f__'
SOURCES = {
    'software-factory': {'project': 'software-factory', 'review_artifact': 'optional', 'keeper': {'session': None}},
    'baron': {'remote': 'https://github.com/o/baron', 'keeper': {'session': BARON}},
    'hackathon': {'remote': 'https://github.com/o/hackathon', 'keeper': {'session': CAREHUB}},
    'forbidden': {'remote': 'https://github.com/o/forbidden', 'keeper': {'session': open_prs.FORBIDDEN_SESSIONS[0]}},
}
HEAD = 'a' * 40
DIFF = 'diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1,1 +1,2 @@\n a = 1\n+b = 2\n'
SLIDER_PAIR = batch_page.compare_html('Home', 'before.png', 'after.png')
NO_SLIDER_PAIR = '<div class="pair"><h4>Home</h4><img src="before.png"><img src="after.png"></div>'


def page(head=HEAD, pair=SLIDER_PAIR, graph=True, built_on=True, patch=None):
    key = f'<meta name="review-key" content="patch={patch} inputs=00">' if patch else ''
    return (
        f'<html><head>{key}</head><body><p>This page shows head {head[:12]}</p>'
        f'{"<iframe " + batch_page.ARCHIFY_MARKER + "></iframe>" if graph else ""}'
        f'{"<h3>Built on top of pane/batch_page.py</h3>" if built_on else ""}{pair}</body></html>'
    )


def pr(number=7, head=HEAD, draft=False, repo='o/baron'):
    return {'number': number, 'title': f'PR {number}', 'url': f'https://github.com/{repo}/pull/{number}', 'headRefName': f'b{number}',
            'headRefOid': head, 'isDraft': draft}  # fmt: skip


class FakeWorld:
    def __init__(self, prs=(), waiting=(), worker=None, panel='panel-1'):
        self._prs, self._waiting, self._worker, self._panel = list(prs), list(waiting), worker, panel
        self.notified, self.submitted, self.statuses = [], [], []

    def prs(self, repo):
        return self._prs

    def diff(self, repo, number):
        return DIFF

    def waiting(self):
        return self._waiting

    def worker(self, branch, repo):
        return self._worker

    def agent_panel(self, pane_id):
        return self._panel

    def submit(self, panel, text):
        self.submitted.append((panel, text))
        return True

    def notify(self, title, context, links, session=None):
        self.notified.append({'title': title, 'context': context, 'links': links, 'session': session})
        return True

    def post_status(self, repo, sha, state, description):
        self.statuses.append((sha, state))
        return True


def card(number=7, repo='o/baron'):
    return {'id': f'card-{number}', 'title': f'Are these changes good? {repo.split("/")[1]} #{number}: something',
            'links': [{'label': 'PR', 'url': f'https://github.com/{repo}/pull/{number}'}]}  # fmt: skip


class OpenPrCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.old = os.environ.get('SHIP_LEDGER_DIR')
        os.environ['SHIP_LEDGER_DIR'] = str(self.dir / 'ledger')

    def tearDown(self):
        if self.old is None:
            os.environ.pop('SHIP_LEDGER_DIR', None)
        else:
            os.environ['SHIP_LEDGER_DIR'] = self.old
        self.tmp.cleanup()

    def with_page(self, text, number=7, sha=HEAD, repo='o/baron'):
        path = self.dir / f'page-{number}.html'
        path.write_text(text)
        ledger.record_reviewed(repo, number, sha, page=str(path), via='test')
        return path

    def check(self, world, repo='o/baron', **kw):
        return open_prs.open_pr_check(repo, world=world, sources=SOURCES, **kw)

    def test_a_pr_with_its_page_and_a_waiting_card_passes(self):
        self.with_page(page())
        world = FakeWorld([pr()], [card()])
        report = self.check(world)
        self.assertTrue(report['ok'], report['prs'])
        self.assertEqual(world.notified, [])
        self.assertEqual(world.statuses, [(HEAD, 'pending')], 'pending until the person answers Merge')

    def test_a_missing_page_is_a_breach(self):
        world = FakeWorld([pr()], [card()])
        report = self.check(world, dry_run=True)
        self.assertFalse(report['ok'])
        self.assertIn('review page: no review page', report['breaches'][0]['lacks'][0])

    def test_a_page_without_a_slider_fails(self):
        self.with_page(page(pair=NO_SLIDER_PAIR))
        report = self.check(FakeWorld([pr()], [card()]), dry_run=True)
        self.assertFalse(report['ok'])
        self.assertIn('no slider: Home', report['breaches'][0]['lacks'][0])

    def test_a_page_without_a_graph_or_built_on_top_of_fails(self):
        self.with_page(page(graph=False, built_on=False))
        lacks = self.check(FakeWorld([pr()], [card()]), dry_run=True)['breaches'][0]['lacks'][0]
        self.assertIn('no archify graph', lacks)
        self.assertIn('Built on top of', lacks)

    def test_a_page_for_another_head_does_not_count(self):
        self.with_page(page(head='b' * 40), sha='b' * 40)
        report = self.check(FakeWorld([pr()], [card()]), dry_run=True)
        self.assertIn('shows another head', report['breaches'][0]['lacks'][0])

    def test_a_page_for_the_same_patch_id_counts_after_a_rebase(self):
        pid = open_prs.patch_id(DIFF)
        self.with_page(page(head='b' * 40, patch=pid), sha='b' * 40)
        self.assertTrue(self.check(FakeWorld([pr()], [card()]), dry_run=True)['ok'])

    def test_a_missing_card_fails(self):
        self.with_page(page())
        report = self.check(FakeWorld([pr()], [card(number=8)]), dry_run=True)
        self.assertEqual(report['breaches'][0]['lacks'], ['no card waiting on the person and no recorded decision'])

    def test_a_decision_recorded_at_the_same_patch_id_passes_and_lets_it_merge(self):
        self.with_page(page())
        path = ledger.root() / 'decisions' / f'{ledger.slug("o/baron", 7)}@{"c" * 40}.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'pick': 'Merge', 'patchId': open_prs.patch_id(DIFF)}))
        world = FakeWorld([pr()], [])
        self.assertTrue(self.check(world)['ok'])
        self.assertEqual(world.statuses, [(HEAD, 'success')])

    def test_the_breach_card_is_posted_once_per_set(self):
        world = FakeWorld([pr(7), pr(8)], [], panel=None)
        first = self.check(world)
        self.assertEqual(first['card'], 'posted')
        self.assertEqual(len(world.notified), 1, 'one card for the repository, not one per PR')
        self.assertIn('#7', world.notified[0]['context'])
        self.assertIn('#8', world.notified[0]['context'])
        self.assertEqual(self.check(world)['card'], 'deduplicated')
        self.assertEqual(len(world.notified), 1)
        world._prs.append(pr(9))
        self.assertEqual(self.check(world)['card'], 'posted', 'a new set posts again')

    def test_the_card_goes_to_the_repos_own_session(self):
        world = FakeWorld([pr(repo='o/hackathon')], [], panel=None)
        self.check(world, repo='o/hackathon')
        self.assertEqual(world.notified[0]['session'], CAREHUB)
        world = FakeWorld([pr()], [], panel=None)
        self.check(world)
        self.assertEqual(world.notified[0]['session'], BARON)

    def test_never_the_forbidden_session(self):
        world = FakeWorld([pr(repo='o/forbidden')], [], panel=None)
        self.check(world, repo='o/forbidden')
        self.assertIsNone(world.notified[0]['session'])

    def test_an_exempt_repo_passes_without_a_page(self):
        world = FakeWorld([pr(repo='o/software-factory')], [])
        report = self.check(world, repo='o/software-factory')
        self.assertTrue(report['ok'])
        self.assertTrue(report['exempt'])
        self.assertEqual((world.notified, world.statuses), ([], []))

    def test_an_enforced_repo_with_a_missing_page_sends_it_back_to_its_worker(self):
        worker = {'id': 'pane-7', 'name': 'ticket-7', 'worktreePath': str(self.dir)}
        world = FakeWorld([pr()], [card()], worker=worker)
        report = self.check(world)
        self.assertEqual(report['sent_back'], [{'pr': 7, 'panel': 'panel-1'}])
        self.assertIn('o/baron#7', world.submitted[0][1])
        self.check(world)
        self.assertEqual(len(world.submitted), 1, 'once per head')
        self.assertEqual(world.statuses[0], (HEAD, 'failure'))

    def test_a_draft_is_exempt(self):
        world = FakeWorld([pr(draft=True)], [])
        report = self.check(world)
        self.assertTrue(report['ok'])
        self.assertEqual(report['prs'][0]['exempt'], 'draft')
        self.assertEqual((world.notified, world.statuses), ([], []))

    def test_the_page_opened_record_in_the_worker_pane_is_found(self):
        path = self.dir / 'review.html'
        path.write_text(page())
        scratch = self.dir / '.pane' / 'scratch'
        scratch.mkdir(parents=True)
        (scratch / 'page-opened.json').write_text(json.dumps({'page': str(path), 'panelId': 'p'}))
        worker = {'id': 'pane-7', 'name': 'ticket-7', 'worktreePath': str(self.dir)}
        report = self.check(FakeWorld([pr()], [card()], worker=worker), dry_run=True)
        self.assertTrue(report['ok'])
        self.assertEqual(report['prs'][0]['page']['via'], 'page-opened record')

    def test_merge_refusal_needs_the_persons_merge(self):
        sources = self.dir / 'sources.json'
        sources.write_text(json.dumps(SOURCES))
        os.environ['TICKET_SOURCES'] = str(sources)
        try:
            self.assertIn('no Merge answer', open_prs.merge_refusal('o/baron', 7, HEAD, DIFF, answers=[]))
            ledger._write_atomic(ledger.root() / 'decisions' / f'{ledger.slug("o/baron", 7)}@{HEAD}.json', {'pick': 'Merge', 'by': 'you'})
            self.assertIsNone(open_prs.merge_refusal('o/baron', 7, HEAD, DIFF, answers=[]))
            self.assertIsNone(open_prs.merge_refusal('o/software-factory', 1, HEAD))
        finally:
            os.environ.pop('TICKET_SOURCES')


FAKE_GH = """#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if args[:2] == ['pr', 'list']:
    print(json.dumps([{'number': 7, 'title': 'PR 7', 'url': 'https://github.com/o/baron/pull/7', 'headRefName': 'b7',
                       'headRefOid': 'a' * 40, 'isDraft': False}]))
elif args[:2] == ['pr', 'diff']:
    print('')
"""
FAKE_RUNPANE = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
open(os.environ['FAKE_LOG'], 'a').write(json.dumps({'args': args, 'session': os.environ.get('PANE_SESSION_ID')}) + '\\n')
if args[:2] == ['autopilot', 'waiting']:
    print(json.dumps({'ok': True, 'items': []}))
elif args[:2] == ['sessions', 'get']:
    print(json.dumps({'ok': True, 'session': {'agent': 'pi', 'internalSessionId': args[3] + 'terminal__',
                                              'panelIds': {'pi': 'orch-panel'}}}))
elif args[:2] == ['panes', 'list']:
    print(json.dumps({'panes': []}))
else:
    print(json.dumps({'ok': True, 'delivered': 'screen'}))
"""


class Cli(unittest.TestCase):
    def test_the_cli_exits_1_and_posts_one_card_to_the_repos_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for name, body in (('gh', FAKE_GH), ('runpane', FAKE_RUNPANE)):
                (tmp / name).write_text(body)
                (tmp / name).chmod(0o755)
            (tmp / 'sources.json').write_text(json.dumps(SOURCES))
            env = {k: v for k, v in os.environ.items() if not k.startswith('PANE_')}
            env.update(OPEN_PR_GH=str(tmp / 'gh'), PANE_RUNPANE_BIN=str(tmp / 'runpane'), SHIP_LEDGER_DIR=str(tmp / 'ledger'),
                       TICKET_SOURCES=str(tmp / 'sources.json'), FAKE_LOG=str(tmp / 'log'),
                       PANE_SESSION_ID='caller-session')  # fmt: skip
            run = [sys.executable, str(ROOT / 'pane' / 'steps' / 'open-pr-check'), '--repo', 'o/baron', '--json']
            done = subprocess.run(run, capture_output=True, text=True, env=env, check=False)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertFalse(json.loads(done.stdout)['ok'])
            calls = [json.loads(line) for line in (tmp / 'log').read_text().splitlines()]
            notify = [c for c in calls if c['args'][0] == 'notify']
            self.assertEqual(len(notify), 1)
            self.assertEqual(notify[0]['session'], BARON + 'terminal__', "the repo's own Session, never the caller's")
            again = subprocess.run(run, capture_output=True, text=True, env=env, check=False)
            self.assertEqual(again.returncode, 1)
            calls = [json.loads(line) for line in (tmp / 'log').read_text().splitlines()]
            self.assertEqual(len([c for c in calls if c['args'][0] == 'notify']), 1, 'deduplicated')
            exempt = subprocess.run(run[:-3] + ['--repo', 'o/software-factory'], capture_output=True, text=True, env=env, check=False)
            self.assertEqual(exempt.returncode, 0, exempt.stdout)


if __name__ == '__main__':
    unittest.main()
