"""GOD decides where an idea goes (owner, 6 Dec 2026; ADR 0026): code gives the facts (`dispatch sessions --open`), carries the decision out
(`dispatch route`: a new round for the open design session) and records it with GOD's reason; an owner redirect is recorded against the
decision. A design session stays open after filing its tickets, files later approvals as children, and ends when every ticket is done.
No test here pins which session an idea must go to."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import route  # noqa: E402
from test_dispatch_merge import block, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch, issue  # noqa: E402


def own(b, n):
    return {**b, 'url': f'https://x/issues/{n}#issuecomment-{n}55'}    # each issue's block has its own comment url

TRACKER = dict(number=20, step='grill', labels=['approved:grill'], title='Onboarding: the whole flow', body='Design doc.\n- #21 Scout\n')
CHILD = dict(number=21, step='build', labels=['approved:grill'], title='Scout reads the site', body='Parent #20: approved in its design session.')


class Route(Dispatch):
    def seeded(self):
        self.seed(issue(**TRACKER, extra=[block([worker('grill', 'grill')], {'grill-page': 'http://127.0.0.1:5/'})]),
                  issue(**CHILD, extra=[block([{**worker('build', 'build'), 'dispatch': 'ctx_bbbbbbbbbbbb'}], {'pr': '12'})]),
                  issue(number=30, step='build', labels=['approved:grill'], title='Fix the header', extra=[block([worker('build', 'build')])]),
                  prs={'12': pr(files=('src/scout.ts',))})

    def test_sessions_open_lists_the_tracker_with_its_tickets_and_files_and_not_a_task_at_build(self):
        self.seeded()
        done = self.run_cli('sessions', '--open', '--repo', REPO)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        rows = got['design']
        self.assertEqual(got['deep_dives'], [])
        self.assertEqual([r['issue'] for r in rows], [20])
        row = rows[0]
        self.assertEqual((row['topic'], row['step'], row['session'], row['design_doc']),
                         ('Onboarding: the whole flow', 'tickets filed', 'ctx_aaaaaaaaaaaa', 'http://127.0.0.1:5/'))
        self.assertEqual(row['tickets'], [{'issue': 21, 'title': 'Scout reads the site', 'step': 'build', 'files': ['src/scout.ts']}])
        self.assertIn('warm', row)
        self.assertIn('last_activity', row)

    def test_sessions_open_lists_a_live_deep_dive_with_how_to_resume_it(self):
        self.seeded()
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / 'sessions.jsonl').write_text(json.dumps({'id': 's1', 'request': 'Walk me through the scout', 'repo': REPO,
                                                              'machine': 'local', 'dispatch': 'ctx_cccccccccccc', 'run': 'run_x', 'at': 'now'}) + '\n')
        dives = json.loads(self.run_cli('sessions', '--open', '--repo', REPO).stdout)['deep_dives']
        self.assertEqual([(d['session'], d['topic']) for d in dives], [('ctx_cccccccccccc', 'Walk me through the scout')])
        self.assertIn('orchestration send --to dispatch:ctx_cccccccccccc', dives[0]['resume'])

    def test_a_routed_idea_arrives_at_the_open_session_as_a_round_and_is_recorded(self):
        self.seeded()
        done = self.run_cli('route', 'Let the seller skip the scout', '--repo', REPO, '--to', '20', '--why', 'same onboarding flow',
                            '--from', 'GOD chat')
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertIn('Sent to the design session of', out['line'])
        sends = [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]
        self.assertEqual(len(sends), 1)
        body = Path(sends[0][sends[0].index('--body-file') + 1]).read_text()
        self.assertIn('new round', body)
        self.assertIn('--parent 20', body)
        twenty = next(i for i in self.db()['issues'] if i['number'] == 20)
        self.assertTrue(any('Let the seller skip the scout' in c['body'] for c in twenty['comments']))
        rows = route.load(self.home)
        self.assertEqual([(r['to'], r['why']) for r in rows], [(20, 'same onboarding flow')])

    def test_a_redirect_is_recorded_against_the_decision_it_corrects(self):
        self.seeded()
        first = json.loads(self.run_cli('route', 'Dark mode', '--repo', REPO, '--to', '20', '--why', 'looks related',
                                        '--from', 'GOD chat').stdout)
        again = self.run_cli('route', 'Dark mode', '--repo', REPO, '--to', 'new', '--why', 'owner: a new session',
                             '--from', 'GOD chat', '--redirect-of', first['route'])
        self.assertEqual(again.returncode, 0, again.stderr)
        rows = route.load(self.home)
        self.assertEqual(rows[-1]['redirect_of'], first['route'])
        self.assertEqual(route.stats(self.home), {'routed_to_open_session': 1, 'new_session': 1, 'redirected_by_owner': 1, 'adhoc': 0})

    def test_the_replay_asks_each_decision_again_and_the_owners_redirect_is_the_right_answer(self):
        self.seeded()
        first = json.loads(self.run_cli('route', 'Dark mode', '--repo', REPO, '--to', '20', '--why', 'looks related',
                                        '--from', 'GOD chat').stdout)
        self.run_cli('route', 'Dark mode', '--repo', REPO, '--to', 'new', '--why', 'owner: a new session', '--from', 'GOD chat',
                     '--redirect-of', first['route'])
        db = self.db()
        db['classifier_answer'] = '{"to": "new", "why": "x"}'
        (self.root / 'gh.json').write_text(json.dumps(db))
        got = json.loads(self.run_cli('replay-routes').stdout)
        self.assertEqual(got['new'], {'cases': 1, 'right': 1, 'misses': []})

    def test_ad_hoc_work_is_only_recorded_no_issue_no_session_no_send(self):
        """Owner, 7 Dec 2026: work no ticket fits (a check, ops, a readiness look) is ad hoc; GOD records where it went and why."""
        self.seeded()
        before = json.dumps(self.db()['issues'])
        done = self.run_cli('route', 'Is carehub ready to send to users?', '--repo', REPO, '--to', 'adhoc', '--why', 'a readiness check',
                            '--from', 'GOD chat')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)['ok'])
        self.assertEqual(json.dumps(self.db()['issues']), before)
        self.assertEqual(self.calls('orca', 'orchestration', 'send'), [])
        self.assertEqual([(r['to'], r['why']) for r in route.load(self.home)], [('adhoc', 'a readiness check')])
        self.assertEqual(route.stats(self.home), {'routed_to_open_session': 0, 'new_session': 0, 'redirected_by_owner': 0, 'adhoc': 1})

    def test_routing_to_a_task_with_no_open_design_session_is_refused(self):
        self.seeded()
        done = self.run_cli('route', 'x', '--repo', REPO, '--to', '30', '--why', 'y', '--from', 'GOD chat')
        self.assertEqual(done.returncode, 1)
        self.assertIn('no open design session', done.stdout)


class Intake(Dispatch):
    """Audit A4: an issue filed by code (a retro cause, a failure) gets the same check GOD does, with the same facts and guidance."""
    def seeded(self, answer):
        self.seed(issue(**TRACKER, extra=[own(block([worker('grill', 'grill')]), 20)]),
                  issue(**CHILD, extra=[own(block([{**worker('build', 'build'), 'dispatch': 'ctx_bbbbbbbbbbbb'}]), 21)]),
                  issue(number=40, title='Scout misses the shop logo', body='From: retro:acme/app#21\nThe scout skips <img> in the header.'))
        db = self.db()
        db['classifier_answer'] = answer
        (self.root / 'gh.json').write_text(json.dumps(db))

    def test_a_code_filed_issue_goes_to_the_open_session_the_model_names_with_its_reason(self):
        self.seeded('{"to": 20, "why": "the scout is part of the onboarding design"}')
        done = self.run_cli('tick')
        prompts = [c[1] for c in self.db()['calls'] if c[0] == 'classifier']
        self.assertTrue(any(p.startswith(route.GUIDANCE[:150]) for p in prompts), prompts)      # the same guidance GOD reads
        self.assertTrue(next(i for i in self.db()['issues'] if i['number'] == 40).get('closed'), done.stdout)
        self.assertEqual([c for c in self.starts() if 'app-40-' in ' '.join(c)], [])
        self.assertTrue(any('dispatch:ctx_aaaaaaaaaaaa' in c for c in self.calls('orca', 'orchestration', 'send')))
        self.assertEqual([(r['to'], r['why']) for r in route.load(self.home)], [(20, 'the scout is part of the onboarding design')])

    def test_new_starts_its_own_design_session_and_is_recorded(self):
        self.seeded('{"to": "new", "why": "billing, not onboarding"}')
        self.run_cli('tick')
        self.assertFalse(next(i for i in self.db()['issues'] if i['number'] == 40).get('closed'))
        self.assertEqual([r['to'] for r in route.load(self.home)], ['new'])
        self.run_cli('tick')
        self.assertEqual(len([c for c in self.db()['calls'] if c[0] == 'classifier' and c[1].startswith(route.GUIDANCE[:100])]), 1)   # asked once

    def test_a_change_a_session_filed_as_its_own_ticket_is_not_sent_back_to_a_session(self):
        # carehub#1182, 6 Dec 2026: the onboarding session filed a CI fix as its own ticket; intake sent it back to that session
        self.seeded('{"to": 20, "why": "x"}')
        self.run_cli('file-change', 'Make the CI registry key push-only', '--repo', REPO, '--from', 'onboarding-design-session')
        self.run_cli('tick')
        self.assertEqual([r['from'] for r in route.load(self.home)], ['intake of #40'])     # only the retro-filed #40 is checked

    def test_a_fix_issue_is_never_routed(self):
        self.seeded('{"to": 20, "why": "x"}')
        db = self.db()
        db['issues'][-1]['labels'] = [{'name': 'step:grill'}, {'name': 'fix'}]
        (self.root / 'gh.json').write_text(json.dumps(db))
        self.run_cli('tick')
        self.assertEqual(route.load(self.home), [])

    def test_god_filed_and_settled_issues_skip_the_check(self):
        self.seeded('{"to": 20, "why": "x"}')
        self.run_cli('file-change', 'Dark mode', '--repo', REPO, '--from', 'GOD chat', '--route', 'route_abc')
        self.run_cli('tick')
        self.assertEqual(len([r for r in route.load(self.home)]), 1)        # only #40 was checked


class StaysOpen(Dispatch):
    def test_the_tracker_is_marked_and_its_session_ends_when_every_ticket_is_done(self):
        self.seed(issue(**TRACKER, extra=[own(block([worker('grill', 'grill')]), 20)]),
                  issue(**CHILD, extra=[own(block([{**worker('build', 'build'), 'dispatch': 'ctx_bbbbbbbbbbbb'}]), 21)]))
        self.run_cli('tick')
        twenty = next(i for i in self.db()['issues'] if i['number'] == 20)
        self.assertFalse(twenty.get('closed'))
        self.assertTrue(any('"tracker": "yes"' in c['body'] for c in twenty['comments']))
        self.assertEqual(self.calls('orca', 'orchestration', 'worker-stop'), [])
        db = self.db()
        db['issues'] = [i for i in db['issues'] if i['number'] != 21]      # its last ticket merged: off the open list
        next(i for i in db['issues'] if i['number'] == 20)['updatedAt'] = '2026-12-06T10:00:00Z'     # GitHub moves it on the block edit
        (self.root / 'gh.json').write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertTrue(next(i for i in self.db()['issues'] if i['number'] == 20).get('closed'), done.stderr)
        self.assertEqual(len(self.calls('orca', 'orchestration', 'worker-stop')), 1, done.stdout)
        self.assertEqual([c for c in self.starts() if '-20-' in ' '.join(c)], [])     # the tracker never became a task again

    def test_a_later_approval_is_filed_as_a_child_listed_on_the_tracker(self):
        self.seed(issue(**TRACKER, extra=[block([worker('grill', 'grill')])]))
        done = self.run_cli('file-change', 'Skip the scout for a seller with no site', '--repo', REPO, '--from', 'ctx_aaaaaaaaaaaa',
                            '--parent', '20', '--blocked-by', 'none')
        self.assertEqual(done.returncode, 0, done.stderr)
        issues = self.db()['issues']
        child = max(issues, key=lambda i: i['number'])
        self.assertIn('Parent #20', child['body'])
        tracker = next(i for i in issues if i['number'] == 20)
        self.assertIn(f'- #{child["number"]} Skip the scout', tracker['body'])
        names = [l['name'] for l in child['labels']]
        self.assertIn('approved:grill', names)          # approved in the open design session: nobody grills him again
        self.assertTrue(any('"dispatch": "ctx_aaaaaaaaaaaa"' in c['body'] for c in child['comments']))   # its design session

    def test_a_change_settled_with_the_owner_arrives_grilled_and_starts_an_implementor_not_a_design_session(self):
        self.seed()
        done = self.run_cli('file-change', 'Export as PDF from the score menu', '--repo', REPO, '--from', 'ctx_aaaaaaaaaaaa', '--settled',
                            '--decided', 'PDF only for now; MusicXML later (owner, in the deep dive)')
        self.assertEqual(done.returncode, 0, done.stderr)
        child = max(self.db()['issues'], key=lambda i: i['number'])
        self.assertIn('approved:grill', [l['name'] for l in child['labels']])
        self.assertTrue(any('PDF only for now' in c['body'] and 'State at grill' in c['body'] for c in child['comments']))
        self.run_cli('tick')
        roles = [c[c.index('--name') + 1] for c in self.starts()]
        self.assertEqual(roles, [f'app-{child["number"]}-build'])      # an implementor, never a second design session

    def test_settled_needs_the_owners_words(self):
        self.seed()
        done = self.run_cli('file-change', 'x', '--repo', REPO, '--from', 'ctx_aaaaaaaaaaaa', '--settled')
        self.assertEqual(done.returncode, 2)


if __name__ == '__main__':
    unittest.main()
