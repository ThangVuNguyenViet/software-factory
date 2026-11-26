"""A merge needs the person's Merge answer for that PR at that head or patch-id (sf#412, retro 2026-11-26 bug 4b): hackathon #1012
merged on a card Autopilot answered, #1008 and #1026 and baron #95-#98 on no answer at all.

The one check is pane/open_prs.py `merge_refusal`. It reads the ship ledger's decisions and Pane's approvals (sessions.db, through
pane/approvals.py); every merge path calls it: bin/ship merge (libexec/ship-merge), matt-batch merge, and the gh shim
(libexec/gh-shim) that stands in for `gh` on PATH. software-factory is exempt (review_artifact: optional, sf#406).
Fakes stand in for gh and Pane's database; nothing reaches the network or the owner's Pane."""

import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import approvals
import ledger
import open_prs

HEAD = 'a' * 40
OLD = 'b' * 40
DIFF = 'diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1,1 +1,2 @@\n a = 1\n+b = 2\n'
OTHER_DIFF = DIFF.replace('+b = 2', '+b = 3')
SOURCES = {
    'software-factory': {'remote': 'https://github.com/o/software-factory', 'review_artifact': 'optional'},
    'hackathon': {'remote': 'https://github.com/o/hackathon'},
}
URL = 'https://github.com/o/hackathon/pull/1012'

# Pane's approvals table as Pane 2.4.253 creates it (the columns this check reads, and the ones around them).
SCHEMA = """CREATE TABLE approvals (id TEXT PRIMARY KEY, machine TEXT NOT NULL, connected_kind TEXT NOT NULL, connected_id TEXT NOT NULL,
connected_name TEXT NOT NULL, origin_kind TEXT NOT NULL, session_id TEXT, pane_id TEXT, panel_id TEXT, addressee TEXT NOT NULL,
qn TEXT, state TEXT NOT NULL, item_json TEXT, report_json TEXT, inbox_session_id TEXT, acked_at INTEGER, answered_by TEXT,
closed_by TEXT, closed_reason TEXT, stale_since INTEGER, rewritten_from TEXT, rewritten_as TEXT, delivered_via TEXT,
delivered_at INTEGER, decision TEXT, created_at INTEGER NOT NULL, ended_at INTEGER, todo_id INTEGER, install_id TEXT)"""


def card_row(id='Q-1', by='you', answer=f'Merge at head {HEAD[:7]}', head=HEAD, url=URL, state='answered', pane=None, title=None,
             report=None, at=1795716870818):  # fmt: skip
    """One Approvals card as Pane stores it: answered_by is 'autopilot' for Autopilot's answer, 'you' (or empty) for the person's."""
    item = {'id': id, 'ui': 'options', 'title': title or 'Are these changes good?',
            'context': f'#1012 Export CSV. The review page shows head {head[:7]}.',
            'choices': [{'label': f'Merge at head {head[:7]}', 'recommended': True}, {'label': 'Send it back with my note'},
                        {'label': 'Hold: leave the PR open'}],
            'links': [{'label': 'PR #1012', 'url': url}] if url else [], 'state': state, 'answerSummary': answer}  # fmt: skip
    if by and by != 'you':
        item['answeredBy'] = {'by': by, 'because': 'the page names no Must-Fix'}
    return {'id': id, 'machine': 'mac', 'connected_kind': 'session', 'connected_id': 's', 'connected_name': 'S', 'origin_kind': 'orchestrator',
            'pane_id': pane, 'addressee': 'person', 'qn': id, 'state': state, 'item_json': json.dumps(item),
            'report_json': json.dumps(report) if report else None, 'answered_by': by, 'created_at': at, 'ended_at': at + 5000}  # fmt: skip


def write_db(path, rows):
    with sqlite3.connect(path) as db:
        db.execute(SCHEMA)
        for row in rows:
            db.execute(f'INSERT INTO approvals ({", ".join(row)}) VALUES ({", ".join("?" for _ in row)})', list(row.values()))
    return path


class Isolated(unittest.TestCase):
    """A ship ledger, a ticket-sources.json and a Pane database of the test's own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / 'sources.json').write_text(json.dumps(SOURCES))
        self.db = self.dir / 'sessions.db'
        env = {'SHIP_LEDGER_DIR': str(self.dir / 'ledger'), 'TICKET_SOURCES': str(self.dir / 'sources.json'),
               'PANE_SESSIONS_DB': str(self.db)}  # fmt: skip
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def pane(self, *rows):
        if self.db.exists():
            self.db.unlink()
        write_db(self.db, rows)


class TheOneCheck(Isolated):
    def refusal(self, head=HEAD, diff=DIFF, repo='o/hackathon', pr=1012):
        return open_prs.merge_refusal(repo, pr, head, diff)

    def test_no_answer_at_all_is_refused_with_the_reason(self):
        self.pane()
        why = self.refusal()
        self.assertIn('o/hackathon#1012', why)
        self.assertIn('no Merge answer from the person', why)

    def test_only_an_autopilot_answer_is_refused(self):
        # hackathon #1012: the card was answered by Autopilot.
        self.pane(card_row(by='autopilot'))
        why = self.refusal()
        self.assertIn('answered by autopilot', why)
        self.assertIn('not by the person', why)

    def test_the_persons_merge_on_the_prs_card_at_this_head_passes(self):
        self.pane(card_row(by='you'))
        self.assertIsNone(self.refusal())

    def test_an_answer_pane_recorded_with_no_actor_is_the_persons(self):
        # Pane's own reading (runpane inbox: `by: item.answeredBy?.by ?? 'you'`).
        self.pane(card_row(by=None))
        self.assertIsNone(self.refusal())

    def test_the_persons_answer_on_another_pr_another_head_or_not_merge_does_not_count(self):
        for row, why in ((card_row(url='https://github.com/o/hackathon/pull/1013'), 'another PR'),
                         (card_row(url='https://github.com/o/other/pull/1012'), 'another repository'),
                         (card_row(head=OLD, answer=f'Merge at head {OLD[:7]}'), 'another head, no patch-id on record'),
                         (card_row(answer='Send it back with my note'), 'not Merge'),
                         (card_row(state='sent'), 'still in its Undo hold')):  # fmt: skip
            with self.subTest(why=why):
                self.pane(row)
                self.assertIn('no Merge answer from the person', self.refusal())

    def test_the_persons_merge_at_the_same_patch_id_passes(self):
        # The person answered Merge on the page for OLD; the PR was rebased to HEAD with the same change.
        ledger.record_decision('o/hackathon', 1012, OLD, 'Merge', via='card', patch_id=open_prs.patch_id(DIFF))
        self.pane(card_row(head=OLD, answer=f'Merge at head {OLD[:7]}'))
        self.assertIsNone(self.refusal())
        self.assertIn('no Merge answer from the person', self.refusal(diff=OTHER_DIFF), 'a changed diff needs its own answer')

    def test_a_ledger_merge_counts_only_when_the_person_gave_it(self):
        self.pane()
        ledger.record_decision('o/hackathon', 1012, HEAD, 'Merge', via='card', by='autopilot')
        self.assertIn('answered by autopilot', self.refusal())
        ledger.record_decision('o/hackathon', 1012, HEAD, 'Merge', via='card')
        self.assertIn('who answered was not recorded', self.refusal())
        ledger.record_decision('o/hackathon', 1012, HEAD, 'Merge', via='card', by='you')
        self.assertIsNone(self.refusal())

    def test_pane_has_the_last_word_on_who_answered_a_recorded_card(self):
        ledger.record_decision('o/hackathon', 1012, HEAD, 'Merge', via='card', by='you', approval='Q-7')
        self.pane(card_row(id='Q-7', by='autopilot', url=None))
        self.assertIn('answered by autopilot', self.refusal())

    def test_a_recorded_send_back_is_named(self):
        self.pane()
        ledger.record_decision('o/hackathon', 1012, HEAD, 'Send back', via='card', by='you')
        self.assertIn('was decided Send back, not Merge', self.refusal())

    def test_a_worker_report_card_names_its_pr_and_head_in_the_report(self):
        report = {'state': 'blocked', 'question': 'Are these changes good?', 'pr': 1012, 'head': HEAD, 'repo': 'o/hackathon'}
        self.pane(card_row(url=None, report=report))
        self.assertIsNone(self.refusal())

    def test_software_factory_is_exempt(self):
        self.pane(card_row(by='autopilot'))
        self.assertIsNone(self.refusal(repo='o/software-factory', pr=1))

    def test_an_unreadable_pane_leaves_only_the_ledger(self):
        os.environ['PANE_SESSIONS_DB'] = str(self.dir / 'missing.db')
        self.assertIn('no Merge answer from the person', self.refusal())
        ledger.record_decision('o/hackathon', 1012, HEAD, 'Merge', via='card', by='you')
        self.assertIsNone(self.refusal())


class PaneApprovals(Isolated):
    def test_reads_answered_cards_with_who_answered(self):
        self.pane(card_row(id='Q-1', by='autopilot'), card_row(id='Q-2', by=None), card_row(id='Q-3', state='waiting', answer=None))
        rows = {row['id']: row for row in approvals.answered()}
        self.assertEqual(sorted(rows), ['Q-1', 'Q-2'])
        self.assertEqual((rows['Q-1']['by'], rows['Q-2']['by']), ('autopilot', 'you'))
        self.assertEqual(rows['Q-1']['answer'], f'Merge at head {HEAD[:7]}')

    def test_no_database_is_none_not_an_empty_list(self):
        os.environ['PANE_SESSIONS_DB'] = str(self.dir / 'missing.db')
        self.assertIsNone(approvals.answered())

    def test_finds_the_card_a_step_just_asked(self):
        self.pane(card_row(id='Q-1', by='you', at=1000, pane='p1'), card_row(id='Q-2', by='autopilot', at=2000, pane='p1'),
                  card_row(id='Q-3', by='you', at=3000, pane='p2'))  # fmt: skip
        found = approvals.latest(approvals.answered(), title='Are these changes good?', pane='p1')
        self.assertEqual((found['id'], found['by']), ('Q-2', 'autopilot'))
        self.assertIsNone(approvals.latest(approvals.answered(), title='Are these changes good?', pane='p1', since_ms=7500))
        self.assertEqual(approvals.latest(approvals.answered(), title='Are these', pr=1012)['id'], 'Q-3')


# The merge paths --------------------------------------------------------------------------------------------------------------


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ShipMerge(Isolated):
    def ship(self):
        ship_merge = load('ship_merge_412', ROOT / 'libexec' / 'ship-merge')
        pull = {'state': 'open', 'merged': False, 'draft': False, 'mergeable': True, 'mergeable_state': 'clean',
                'head': {'sha': HEAD, 'ref': 'feature'}, 'base': {'ref': 'main'}}  # fmt: skip
        calls = []

        def gh(*args, stdin=None):
            calls.append(args)
            if args[1] == 'GET':
                return True, pull
            return True, {'merged': True, 'sha': 'm' * 40}

        try:
            done = ship_merge.ship('o/hackathon', 1012, HEAD, gh=gh, notes_of=lambda r, p: [], fire=lambda *a, **k: {}, out=lambda s: None,
                                   sleep=lambda s: None)  # fmt: skip
        except ship_merge.Refused as why:
            return str(why), calls
        return done, calls

    def test_ship_merge_refuses_an_autopilot_answer_and_merges_on_the_persons(self):
        self.pane(card_row(by='autopilot'))
        why, calls = self.ship()
        self.assertIn('answered by autopilot', why)
        self.assertFalse([c for c in calls if str(c[2]).endswith('/merge')], 'nothing merged')
        self.pane(card_row(by='you'))
        done, calls = self.ship()
        self.assertEqual(done['merged'], HEAD)


FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    args = sys.argv[1:]
    with open(os.environ['FAKE_GH_LOG'], 'a') as log:
        log.write(json.dumps(args) + '\\n')
    if args[:2] == ['pr', 'view']:
        number = next((a for a in args[2:] if a.isdigit()), '1012')
        repo = args[args.index('--repo') + 1] if '--repo' in args else 'o/hackathon'
        print(json.dumps({'number': int(number), 'headRefOid': 'a' * 40, 'url': f'https://github.com/{repo}/pull/{number}'}))
    elif args[:2] == ['pr', 'diff']:
        print(os.environ.get('FAKE_DIFF', ''), end='')
    else:
        print('real gh ran')
""")


class GhShim(Isolated):
    """`gh` on PATH is the shim: `gh pr merge` and a merge through `gh api` run the check first; everything else is gh itself."""

    def setUp(self):
        super().setUp()
        self.fake = self.dir / 'real-gh'
        self.fake.write_text(FAKE_GH)
        self.fake.chmod(0o755)
        self.log = self.dir / 'gh.log'

    def gh(self, *args):
        env = {**os.environ, 'SF_REAL_GH': str(self.fake), 'FAKE_GH_LOG': str(self.log), 'FAKE_DIFF': DIFF}
        return subprocess.run(
            [sys.executable, str(ROOT / 'libexec' / 'gh-shim'), *args], env=env, capture_output=True, text=True, check=False
        )

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def merged(self):
        return [c for c in self.calls() if c[:2] == ['pr', 'merge'] or (c[:1] == ['api'] and any(a.endswith('/merge') for a in c))]

    def test_gh_pr_merge_without_the_persons_answer_is_refused(self):
        for rows, why in (((), 'no Merge answer from the person'), ((card_row(by='autopilot'),), 'answered by autopilot')):
            with self.subTest(why=why):
                self.pane(*rows)
                done = self.gh('pr', 'merge', '1012', '--repo', 'o/hackathon', '--merge')
                self.assertEqual(done.returncode, 1)
                self.assertIn(why, done.stderr)
                self.assertEqual(self.merged(), [])

    def test_gh_pr_merge_with_the_persons_merge_runs_gh(self):
        self.pane(card_row(by='you'))
        done = self.gh('pr', 'merge', URL, '--squash')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.merged(), [['pr', 'merge', URL, '--squash']])

    def test_a_merge_through_gh_api_is_checked_too(self):
        self.pane(card_row(by='autopilot'))
        done = self.gh('api', '-X', 'PUT', 'repos/o/hackathon/pulls/1012/merge')
        self.assertEqual(done.returncode, 1)
        self.assertIn('answered by autopilot', done.stderr)
        self.assertEqual(self.merged(), [])

    def test_software_factory_and_every_other_command_pass_through(self):
        self.pane()
        self.assertEqual(self.gh('pr', 'merge', '5', '--repo', 'o/software-factory').returncode, 0)
        done = self.gh('pr', 'list', '--repo', 'o/hackathon')
        self.assertEqual((done.returncode, done.stdout.strip()), (0, 'real gh ran'))
        self.assertEqual(self.calls()[-1], ['pr', 'list', '--repo', 'o/hackathon'])

    def test_install_puts_the_shim_first_as_gh_and_check_finds_it(self):
        guard = ROOT / 'libexec' / 'merge-guard'
        folder = self.dir / 'shims'
        done = subprocess.run(
            [sys.executable, str(guard), 'install-shim', '--dir', str(folder)], capture_output=True, text=True, check=False
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((folder / 'gh').resolve(), (ROOT / 'libexec' / 'gh-shim').resolve())
        env = {**os.environ, 'PATH': f'{folder}{os.pathsep}{os.environ["PATH"]}'}
        self.assertEqual(
            subprocess.run([sys.executable, str(guard), 'check-shim'], env=env, capture_output=True, check=False).returncode, 0
        )
        env['PATH'] = str(self.dir)  # no shim first on PATH
        done = subprocess.run([sys.executable, str(guard), 'check-shim'], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 1)
        self.assertIn('install-shim', done.stderr)


class Recording(Isolated):
    """Who answered is kept with the decision: from the inbox (a relayed card), or from Pane's approvals (a notify card or a profile
    ask, whose run history says `by: you` even for Autopilot's answer, Pane 2.4.253)."""

    def test_sf_ticket_keeps_who_answered_its_visual_card(self):
        sf_step = load('sf_step_412', ROOT / 'pane' / 'steps' / 'sf-step')
        ask = 'Are these changes good? The review page is open beside the run (.pane/scratch/page.html has its link)'
        state = {'repo': 'o/hackathon', 'pr': 1012, 'shown_page': '/p.html', 'reviewed_patch_id': 'f' * 40}
        for by in ('autopilot', 'you'):
            with self.subTest(by=by), mock.patch.dict(os.environ, {'PANE_SESSION_ID': 'pane-9'}):
                self.pane(card_row(id='Q-4', by=by, pane='pane-9', title=ask, url=None, answer='Merge it at the head the page shows'))
                sf_step.keep_merge(state, HEAD)
                kept = ledger.decision('o/hackathon', 1012, HEAD)
                self.assertEqual((kept['pick'], kept['by'], kept['approval'], kept['patchId']), ('Merge', by, 'Q-4', 'f' * 40))
                self.assertEqual(open_prs.merge_refusal('o/hackathon', 1012, HEAD, DIFF) is None, by == 'you')

    def test_a_pr_decision_card_is_marked_for_the_person_only_and_records_who_answered(self):
        import review_card

        self.pane(card_row(by='autopilot', at=4102444800000))  # answered after the card was asked
        the_card = review_card.card('review', ('merge', 'merge #1012 at head aaaaaaa'),
                                    [('back', 'Send it back with my note', ''), ('hold', 'Hold: leave the PR open', '')])  # fmt: skip
        asked = []

        def ask_choices(card, folder, artifact=None, links=(), extra=()):
            asked.append(card)
            return {'answer': next(c['label'] for c in card['choices'] if c.get('recommended'))}, 'notify'

        folder = self.dir / 'scratch'
        with mock.patch.object(review_card, 'ask_choices', ask_choices):
            key, result = review_card.post(the_card, folder, None, [{'label': 'PR #1012', 'url': URL}], decision='pr', pr=None)
        self.assertIn(review_card.PERSON_ONLY, asked[0]['why'])
        self.assertEqual((key, result['by'], result['approval']), ('merge', 'autopilot', 'Q-1'))
        self.assertEqual(review_card.load(folder)['by'], 'autopilot')


if __name__ == '__main__':
    unittest.main()
