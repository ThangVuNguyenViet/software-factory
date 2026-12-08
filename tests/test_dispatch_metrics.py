"""The factory's metrics (#652; owner, 6 Dec 2026, round 2). Worked examples, computed by hand from two task timelines: each step's start
and end, its split into agent working, waiting on the owner and waiting on a machine, and its tokens and money from the sessions' Spend
lines; then the per-repo table (Warp's four numbers, flow efficiency, first-time-right) and the week's three biggest problems."""

import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import metrics  # noqa: E402

T0 = 1764583200.0           # 2025-12-01T10:00:00Z
GATES = {'grill': 'grill', 'prototype-gate': 'prototype', 'merge-gate': 'merge'}
ASK = '<!-- dispatch:ask id=q1 -->\n{"question": "Which?"}'
ANSWER = '<!-- dispatch:ask-answer id=q1 -->\nOwner answered: A'


def at(minutes):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(T0 + minutes * 60))


def state(step, session, machine, tokens, usd):
    return (f'<!-- dispatch:state -->\nState at {step}, 2025-12-01.\nDecided: x\nDone: y\nNext: z\n'
            f'Spend: session {session} on {machine} (pi claude-opus-5-5): {tokens:,} tokens, ${usd:.2f} in this session so far.')


def issue(number, comments, step='step:done'):
    return {'number': number, 'title': f'Task {number}', 'createdAt': at(0), 'labels': [{'name': step}],
            'comments': [{'createdAt': at(m), 'body': b} for m, b in comments]}


# Task A: a grill, a build with one owner question, a Send back at the merge gate, a second build, the merge.
A = issue(7, [
    (20, state('grill', 's1', 'mac', 100000, 2.0)),
    (50, 'Approved grill by owner on 2025-12-01:\n\n> Approve spec'),
    (52, 'dispatch: grill -> build: grill approved'),
    (60, ASK), (70, ANSWER),
    (100, state('worker-done', 's2', 'vm', 300000, 6.0)),
    (101, 'dispatch: build -> verify: build done'),
    (103, 'dispatch: verify -> merge-gate: critic-decide: small, no verify'),
    (133, 'Owner answered "Send back": the table is wrong'),
    (134, 'dispatch: merge-gate -> build: send back'),
    (154, state('worker-done', 's2', 'vm', 400000, 8.0)),
    (155, 'dispatch: build -> verify: build done'),
    (157, 'dispatch: verify -> merge-gate: critic-decide: small, no verify'),
    (177, 'Approved merge by owner on 2025-12-01:\n\n> Merge'),
    (178, 'dispatch: merge-gate -> done: approved:merge'),
])
A_STARTS = [{'at': T0 + 55 * 60, 'kind': 'start', 'task': 'a/b#7', 'step': 'build'},
            {'at': T0 + 135 * 60, 'kind': 'resume', 'task': 'a/b#7', 'step': 'build'}]

# Task B: a clean run, no question, no Send back.
B = issue(8, [
    (10, '<!-- dispatch:state -->\nState at grill, 2025-12-01.\nDecided: round 1 on the page'),
    (29, 'Approved grill by owner on 2025-12-01:\n\n> Approve spec'),
    (30, 'dispatch: grill -> build: grill approved'),
    (89, state('worker-done', 's3', 'vm', 200000, 4.0)),
    (90, 'dispatch: build -> verify: build done'),
    (92, 'dispatch: verify -> merge-gate: critic-decide: small, no verify'),
    (99, 'Approved merge by owner on 2025-12-01:\n\n> Merge'),
    (100, 'dispatch: merge-gate -> done: approved:merge'),
])
B_STARTS = [{'at': T0 + 31 * 60, 'kind': 'start', 'task': 'a/b#8', 'step': 'build'}]


def minutes(span):
    return {k: round(span[k] / 60) for k in ('agent', 'owner', 'machine')} | {'step': span['step'], 'length': round((span['end'] - span['start']) / 60)}


class TaskFacts(unittest.TestCase):
    def setUp(self):
        self.a = metrics.task_facts({**A, 'repo': 'a/b'}, GATES, A_STARTS)

    def test_each_step_visit_with_its_split(self):
        self.assertEqual([minutes(s) for s in self.a['steps']], [
            {'step': 'grill', 'length': 52, 'agent': 20, 'owner': 30, 'machine': 2},
            {'step': 'build', 'length': 49, 'agent': 36, 'owner': 10, 'machine': 3},
            {'step': 'verify', 'length': 2, 'agent': 2, 'owner': 0, 'machine': 0},
            {'step': 'merge-gate', 'length': 31, 'agent': 0, 'owner': 30, 'machine': 1},
            {'step': 'build', 'length': 21, 'agent': 20, 'owner': 0, 'machine': 1},
            {'step': 'verify', 'length': 2, 'agent': 2, 'owner': 0, 'machine': 0},
            {'step': 'merge-gate', 'length': 21, 'agent': 0, 'owner': 20, 'machine': 1},
        ])

    def test_tokens_and_money_per_step_from_the_sessions_spend_lines(self):
        self.assertEqual([(s['step'], s['usd'], s['tokens']) for s in self.a['steps']],
                         [('grill', 2.0, 100000), ('build', 6.0, 300000), ('verify', 0, 0), ('merge-gate', 0, 0),
                          ('build', 2.0, 100000), ('verify', 0, 0), ('merge-gate', 0, 0)])
        self.assertEqual(self.a['sessions'], {'s1': {'machine': 'mac', 'harness': 'pi claude-opus-5-5', 'usd': 2.0, 'tokens': 100000},
                                              's2': {'machine': 'vm', 'harness': 'pi claude-opus-5-5', 'usd': 8.0, 'tokens': 400000}})

    def test_merge_time_and_what_the_owner_sent_back(self):
        self.assertEqual((self.a['id'], self.a['merged'] - T0, self.a['send_backs'], self.a['changes']), ('a/b#7', 178 * 60, 1, 0))
        self.assertEqual(round(self.a['usd'], 2), 10.0)

    def test_an_open_task_runs_to_now(self):
        open_task = metrics.task_facts({**issue(9, [(5, 'dispatch: grill -> build: grill approved')], 'step:build'), 'repo': 'a/b'},
                                       GATES, [], now=T0 + 25 * 60)
        self.assertEqual([minutes(s) for s in open_task['steps']],
                         [{'step': 'grill', 'length': 5, 'agent': 5, 'owner': 0, 'machine': 0},
                          {'step': 'build', 'length': 20, 'agent': 20, 'owner': 0, 'machine': 0}])
        self.assertIsNone(open_task['merged'])

    def test_a_grill_waits_on_a_machine_until_the_dispatcher_starts_its_design_session(self):
        # the issue sat 15 minutes before the dispatcher picked it up (its workers block), then the session worked until its page was up
        c = metrics.task_facts({**issue(10, [(15, '<!-- dispatch:workers -->\n```json\n{"workers": []}\n```'),
                                             (30, '<!-- dispatch:state -->\nState at grill, 2025-12-01.'),
                                             (40, 'Approved grill by owner on 2025-12-01:\n\n> Approve spec'),
                                             (41, 'dispatch: grill -> build: grill approved')], 'step:build'), 'repo': 'a/b'},
                               GATES, [], now=T0 + 41 * 60)
        self.assertEqual(minutes(c['steps'][0]), {'step': 'grill', 'length': 41, 'agent': 15, 'owner': 10, 'machine': 16})


class RepoTable(unittest.TestCase):
    def setUp(self):
        a = metrics.task_facts({**A, 'repo': 'a/b'}, GATES, A_STARTS)
        b = metrics.task_facts({**B, 'repo': 'a/b'}, GATES, B_STARTS)
        a['size'], b['size'] = 'big', 'small'
        self.facts = [a, b]
        self.row = metrics.repo_table(self.facts, T0, T0 + 86400)['a/b']

    def test_warps_four_numbers(self):
        row = self.row
        self.assertEqual(row['merged'], 2)
        self.assertEqual(row['autonomy'], 0.5)                    # B merged with no Send back or Change; A was sent back
        self.assertEqual(row['steps']['build'], {'median': 65 * 60, 'p90': 70 * 60, 'visits': 3})
        self.assertEqual(row['steps']['merge-gate'], {'median': 30 * 60, 'p90': 52 * 60, 'visits': 3})
        self.assertEqual(row['cycle'], {'median': 139 * 60, 'p90': 178 * 60})
        self.assertEqual(row['cost'], {'median': 7.0, 'small': 4.0, 'big': 10.0})

    def test_flow_efficiency_with_and_without_the_owners_wait(self):
        self.assertEqual(round(self.row['flow_efficiency'], 3), round(151 / 278, 3))
        self.assertEqual(round(self.row['flow_efficiency_no_owner'], 3), round(151 / 162, 3))

    def test_first_time_right(self):
        self.assertEqual(self.row['first_time_right'], {'spec': 1.0, 'merge': 0.5})

    def test_a_merge_outside_the_window_is_left_out(self):
        self.assertEqual(metrics.repo_table(self.facts, T0 + 86400, T0 + 2 * 86400), {})


class Biggest(unittest.TestCase):
    def test_the_three_largest_shares_of_the_weeks_time_or_money(self):
        facts = [metrics.task_facts({**A, 'repo': 'a/b'}, GATES, A_STARTS), metrics.task_facts({**B, 'repo': 'a/b'}, GATES, B_STARTS)]
        top = metrics.biggest(facts)
        self.assertEqual([(p['repo'], p['step'], p['part']) for p in top],
                         [('a/b', 'build', 'spend'), ('a/b', 'build', 'agent'), ('a/b', 'merge-gate', 'owner')])
        self.assertEqual(round(top[0]['share'], 3), round(12 / 14, 3))
        self.assertEqual(round(top[1]['share'], 3), round(115 / 278, 3))
        self.assertEqual(round(top[2]['share'], 3), round(57 / 278, 3))

    def test_each_problem_names_its_tasks_with_their_figures_largest_first(self):
        facts = [metrics.task_facts({**A, 'repo': 'a/b'}, GATES, A_STARTS), metrics.task_facts({**B, 'repo': 'a/b'}, GATES, B_STARTS)]
        build_agent = metrics.biggest(facts)[1]
        # build, agent working: A 36 + 20 min, B 59 min
        self.assertEqual(build_agent['tasks'], [('a/b#8', 59 * 60.0), ('a/b#7', 56 * 60.0)])


# sf#739: the week to 6 Dec 2026 in Braise-Lab/carehub, as the issues and their label histories were (tests/fixtures/metrics-clock).
CAREHUB = json.loads((ROOT / 'tests' / 'fixtures' / 'metrics-clock' / 'carehub-week-2026-12-06.json').read_text())


def carehub(number):
    i = next(i for i in CAREHUB['issues'] if i['number'] == number)
    task = f'Braise-Lab/carehub#{number}'
    return metrics.task_facts({**i, 'repo': 'Braise-Lab/carehub'}, GATES, [r for r in CAREHUB['wakeups'] if r['task'] == task],
                              now=metrics.when(CAREHUB['until']), trackers=set(CAREHUB['trackers']))


def seconds(span):
    return {k: round(span[k]) for k in ('agent', 'owner', 'machine')}


def iso(t):
    return metrics.when(t)


class QueueClock(unittest.TestCase):
    """A task's time counts only while it is on the dispatcher's queue: from its step label, a needs:owner hold as the owner's time,
    and a tracker's time ends at its spec approval (docs/metrics-clock-design.md)."""

    def test_the_clock_starts_at_the_step_label_not_at_the_issue(self):
        # #1149: opened 09:23:38, step:grill 10:10:27, approved 10:10:32, moved to build 10:12:07
        self.assertEqual(seconds(carehub(1149)['steps'][0]), {'agent': 5, 'owner': 0, 'machine': 95})

    def test_a_hold_is_the_owners_time(self):
        # #1131: step:grill with needs:owner 4 Dec 10:43:15, released 5 Dec 06:29:37, design session up 06:30:55, page 06:32:38,
        # approved 06:49:34, moved 06:51:37
        hold = iso('2026-12-05T06:29:37') - iso('2026-12-04T10:43:15')
        self.assertEqual(seconds(carehub(1131)['steps'][0]), {'agent': 103, 'owner': round(hold) + 1016, 'machine': 78 + 123})

    def test_a_tracker_stops_counting_at_its_spec_approval(self):
        # #1153: step:grill 5 Dec 11:25:18, session started 11:26:25, approved 6 Dec 16:42:17, a tracker since; still open at the week's end
        grill = carehub(1153)['steps'][0]
        self.assertEqual(round(grill['agent'] + grill['owner'] + grill['machine']), round(iso('2026-12-06T16:42:17') - iso('2026-12-05T11:25:18')))
        self.assertEqual(round(grill['machine']), 67)

    def test_nine_days_before_the_label_are_not_a_machine_wait(self):
        # #1054: opened 27 Nov, step:grill 6 Dec 04:26:17, session started 04:28:24, approved 16:36:27, a tracker since
        grill = carehub(1054)['steps'][0]
        self.assertEqual(round(grill['machine']), 127)
        self.assertEqual(round(grill['agent'] + grill['owner'] + grill['machine']), round(iso('2026-12-06T16:36:27') - iso('2026-12-06T04:26:17')))

    def test_each_part_keeps_its_intervals_and_they_add_up_to_the_part(self):
        for number in (1054, 1131, 1149, 1153):
            for span in carehub(number)['steps']:
                for part in metrics.PARTS:
                    self.assertAlmostEqual(sum(b - a for a, b in span['parts'][part]), span[part], places=3, msg=(number, span['step'], part))


if __name__ == '__main__':
    unittest.main()
