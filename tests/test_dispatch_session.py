"""`dispatch session "<owner request>"` (owner, 5 Dec 2026): walkthroughs, deep dives and research are one worker in GOD's own chat Run, briefed
in his words and opened for him at once; no issue, steps or gates. Its page opens in his Chrome with `dispatch session-open`."""

import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.test_dispatch_tracer import Dispatch, issue  # noqa: E402


class Session(Dispatch):
    def test_one_worker_in_the_callers_run_with_the_owners_words_opened_for_him(self):
        self.seed()
        done = self.run_cli('session', 'Walk me through how carehub syncs orders, I want to see where it stalls')
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        [start] = self.starts()
        self.assertNotIn('--run', start)                  # GOD's chat Run, never the dispatcher's
        from pathlib import Path
        brief = Path(start[start.index('--spec-file') + 1]).read_text()
        self.assertIn('> Walk me through how carehub syncs orders, I want to see where it stalls', brief)
        self.assertIn(f'session-open {out["id"]}', brief)
        self.assertIn('step:grill', brief)                # what comes out of it becomes a product task
        self.assertTrue(out['opened'])
        self.assertTrue(self.calls('orca', 'terminal', 'switch'))
        self.assertEqual(self.calls('gh'), [])             # no issue, no labels, no gates
        log = [json.loads(l) for l in (self.home / 'sessions.jsonl').read_text().splitlines()]
        self.assertEqual(log[0]['dispatch'], out['dispatch'])

    def test_its_page_opens_in_chrome(self):
        self.seed()
        sid = json.loads(self.run_cli('session', 'Research how peers price per seat').stdout)['id']
        done = self.run_cli('session-open', sid, '--url', 'http://localhost:4317/?t=x')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(any('localhost:4317' in ' '.join(c) for c in self.calls('open')))
        self.assertEqual(self.run_cli('session-open', 'snope', '--url', 'http://x').returncode, 1)

    def test_file_change_files_a_step_grill_issue_linked_to_the_session(self):
        self.seed()
        sid = json.loads(self.run_cli('session', 'Deep dive on the checkout flow').stdout)['id']
        shot = self.root / 'shot.png'
        shot.write_bytes(b'png')
        done = self.run_cli('file-change', 'Make the Pay button sticky on mobile', '--repo', 'acme/app', '--from', sid, '--file', str(shot))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.strip().startswith('https://'))
        [made] = self.db()['issues']
        self.assertEqual([l['name'] for l in made['labels']], ['step:grill'])
        self.assertIn('Make the Pay button sticky on mobile', made['body'])
        self.assertIn(f'GOD session {sid} ("Deep dive on the checkout flow")', made['body'])
        self.assertIn(str(shot.resolve()), made['body'])

    def test_the_session_brief_says_changes_go_through_file_change(self):
        self.seed()
        self.run_cli('session', 'Explain the sync')
        [start] = self.starts()
        from pathlib import Path
        brief = Path(start[start.index('--spec-file') + 1]).read_text()
        self.assertIn('bin/dispatch file-change', brief)
        self.assertIn('never an edit you push', brief)


def ago(hours: float) -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - hours * 3600))


def filed(number, origin, hours, title='Sign tick errors by exception class', change='The tick-error signature is the message text.', **kw):
    """An open issue as `dispatch file-change` wrote it `hours` ago, from `origin`."""
    i = issue(number=number, title=title, body=f'{change}\n\nFrom: {origin}.\n\nFiled with `dispatch file-change`; the dispatcher starts it '
                                                f'with a design session.', **kw)
    return {**i, 'createdAt': ago(hours)}


class SameCause(Dispatch):
    """sf#920: one cause, one design session. file-change links an open issue of the same cause instead of filing a second one; code picks
    the candidates (same From line while open, or any file-change issue from the last 24 hours), the cheap model decides."""
    RETRO = 'retro:acme/app#622'

    def answer(self, text):
        db = self.db()
        db['classifier_answer'] = text
        self.state_file.write_text(json.dumps(db))

    def file(self, *extra, origin=RETRO, change='A tick error with a new PR number files a new fix issue each time.'):
        return self.run_cli('file-change', change, '--repo', 'acme/app', '--from', origin, *extra)

    def asked(self):
        return self.calls('classifier')

    def issue_no(self, n):
        return next(i for i in self.db()['issues'] if i['number'] == n)

    def test_a_retro_filed_twice_with_the_same_cause_links_the_open_issue(self):
        self.seed(filed(5, self.RETRO, hours=30))
        self.answer('{"issue": 5, "why": "both are the tick-error signature built from message text"}')
        done = self.file()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([i['number'] for i in self.db()['issues']], [5])        # no second issue, so no second design session
        out = json.loads(done.stdout)
        self.assertEqual((out['linked'], out['url']), (True, 'https://github.com/acme/app/issues/5'))
        [note] = self.issue_no(5)['comments']
        self.assertIn(f'Also reported from {self.RETRO} (both are the tick-error signature built from message text)', note['body'])
        self.assertIn('A tick error with a new PR number files a new fix issue each time.', note['body'])
        log = [json.loads(l) for l in (self.home / 'sessions.jsonl').read_text().splitlines()]
        self.assertEqual(log[-1]['linked'], 'https://github.com/acme/app/issues/5')
        routes = [json.loads(l) for l in (self.home / 'routes.jsonl').read_text().splitlines()]
        self.assertEqual([(r['kind'], r['to']) for r in routes], [('same-cause', 5)])     # the replay bench scores it

    def test_the_replay_asks_a_same_cause_check_again_and_routes_stay_apart(self):
        self.seed(filed(5, self.RETRO, hours=30))
        self.answer('{"issue": 5, "why": "same signature bug"}')
        self.file()
        done = self.run_cli('replay-routes')
        self.assertEqual(done.returncode, 0, done.stderr[-300:])        # a same-cause row is no routing decision to rebuild a prompt from
        got = json.loads(done.stdout)
        self.assertEqual(got.get('same-cause'), {'cases': 1, 'right': 1, 'misses': []})
        self.assertEqual(set(got), {'same-cause'})      # not counted as a routing decision

    def test_same_from_line_but_another_cause_files_a_new_issue(self):
        self.seed(filed(5, 'retro:acme/app#660', hours=40, title='Parallel PRs conflict'))
        self.answer('{"issue": null, "why": "parallel PRs conflicting is not a false friction signal"}')
        done = self.file(origin='retro:acme/app#660', change='False friction signals from the retro.')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.asked()), 1)
        self.assertEqual([i['number'] for i in self.db()['issues']], [5, 6])
        self.assertEqual(self.issue_no(5)['comments'], [])
        self.assertEqual(done.stdout.strip(), 'https://github.com/x/issues/6')

    def test_another_source_within_a_day_is_compared(self):
        self.seed(filed(5, 'retro:acme/app#660', hours=20))
        self.answer('{"issue": 5, "why": "the same false friction signal"}')
        done = self.file(origin='retro:acme/app#655')
        self.assertEqual(len(self.db()['issues']), 1, done.stderr)
        self.assertTrue(json.loads(done.stdout)['linked'])

    def test_another_source_filed_thirty_hours_ago_is_not_a_candidate(self):
        self.seed(filed(5, 'retro:acme/app#660', hours=30))
        self.answer('{"issue": 5, "why": "same"}')
        done = self.file(origin='retro:acme/app#655')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.asked(), [])
        self.assertEqual(len(self.db()['issues']), 2)

    def test_planned_settled_and_separate_filings_never_ask_the_model(self):
        for extra in (['--parent', '3', '--blocked-by', 'none'], ['--settled', '--decided', 'Go'], ['--separate']):
            with self.subTest(extra=extra[0]):
                self.seed(issue(number=3, title='The tracker'), filed(5, self.RETRO, hours=1))
                self.answer('{"issue": 5, "why": "same"}')
                done = self.file(*extra)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.asked(), [])
                self.assertEqual(len(self.db()['issues']), 3)
        made = self.issue_no(6)
        self.assertIn('separate', [l['name'] for l in made['labels']])       # fold leaves it alone too

    def test_no_answer_or_an_unknown_issue_files_a_new_issue(self):
        for said in ('I cannot tell', '{"issue": 99, "why": "made up"}'):
            with self.subTest(said=said):
                self.seed(filed(5, self.RETRO, hours=2))
                self.answer(said)
                done = self.file()
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(len(self.asked()), 1)
                self.assertEqual([i['number'] for i in self.db()['issues']], [5, 6])      # a report is never lost to the dedupe

    def test_the_linked_issues_primary_thread_gets_one_scope_message(self):
        from test_dispatch_merge import block, worker
        ctx = worker('build', 'build')['dispatch']
        self.seed({**filed(5, self.RETRO, hours=3, step='build', labels=['approved:grill'], extra=[block([worker('build', 'build')], {})])})
        self.answer('{"issue": 5, "why": "same signature bug"}')
        done = self.file()
        self.assertEqual(done.returncode, 0, done.stderr)
        sends = self.calls('orca', 'orchestration', 'send')
        self.assertEqual(len([c for c in sends if f'dispatch:{ctx}' in c]), 1)
        brief = Path(sends[0][sends[0].index('--body-file') + 1]).read_text()
        self.assertIn('#5', brief)
        self.assertIn('same signature bug', brief)

    def test_with_no_thread_only_the_comment_lands(self):
        self.seed(filed(5, self.RETRO, hours=3))
        self.answer('{"issue": 5, "why": "same"}')
        self.file()
        self.assertEqual(self.calls('orca', 'orchestration', 'send'), [])
        self.assertEqual(len(self.issue_no(5)['comments']), 1)

    def test_closed_issues_and_other_repos_are_never_candidates(self):
        closed = {**filed(5, self.RETRO, hours=1), 'closed': True}
        elsewhere = {**filed(6, self.RETRO, hours=1), 'url': 'https://github.com/acme/other/issues/6'}
        self.seed(closed, elsewhere)
        self.answer('{"issue": 6, "why": "same"}')
        done = self.file()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.asked(), [])
        self.assertEqual(len(self.db()['issues']), 3)


class SameCauseCandidates(unittest.TestCase):
    """Spec probe on the doc's examples (sf#920): the seven retros filed twice from 6 to 8 Dec, as GitHub has them. Code builds the
    candidate set only; whether each pair is the same cause is the model's, scored by the replay bench."""
    PAIRS = json.loads((Path(__file__).parent / 'fixtures' / 'same_cause_pairs.json').read_text())['pairs']

    @staticmethod
    def at(iso):
        import calendar
        return calendar.timegm(time.strptime(iso, '%Y-%m-%dT%H:%M:%SZ'))

    @staticmethod
    def from_line(body):
        return next(l for l in body.splitlines() if l.startswith('From: '))

    def test_the_first_report_of_each_retro_is_a_candidate_for_the_second(self):
        from dispatcher import sessions
        for p in self.PAIRS:
            first, second = p['first'], p['second']
            with self.subTest(second=second['url']):
                got = sessions.same_cause_candidates(second['repo'], self.from_line(second['body']), [first], self.at(second['createdAt']))
                # same repo and same From line: a candidate at any age; carehub#1227 is in another repo than sf#870
                self.assertEqual([i['number'] for i in got], [first['number']] if first['repo'] == second['repo'] else [])

    def test_the_candidates_are_open_file_change_issues_by_from_line_or_age_newest_first_at_most_fifteen(self):
        from dispatcher import sessions
        repo = 'ThangVuNguyenViet/software-factory'
        issues = [x for p in self.PAIRS for x in (p['first'], p['second']) if x['repo'] == repo]
        hand = {**issues[0], 'number': 999, 'body': 'Filed by hand.', 'createdAt': issues[-1]['createdAt']}
        for p in self.PAIRS:
            second = p['second']
            now = self.at(second['createdAt']) + 60
            line = self.from_line(second['body'])
            got = sessions.same_cause_candidates(repo, line, [i for i in issues if i is not second] + [hand], now)
            want = [i for i in issues if i is not second
                    and (self.from_line(i['body']) == line or now - self.at(i['createdAt']) <= 24 * 3600)]
            with self.subTest(second=second['number']):
                self.assertEqual([i['number'] for i in got], sorted((i['number'] for i in want), reverse=True)[:15])


if __name__ == '__main__':
    unittest.main()
