"""#652: the weekly page files each of the week's three biggest problems as a step:grill issue with its numbers, and never files the same
problem (repo, step, part) again within four weeks; the page links the issue either way."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import metrics, weekly  # noqa: E402

DAY = 24 * 3600
GATES = {'grill': 'grill', 'prototype-gate': 'prototype', 'merge-gate': 'merge'}
PROBLEM = {'repo': 'a/b', 'step': 'build', 'part': 'agent', 'value': 7200.0, 'share': 0.4, 'total': 18000.0, 'tasks': [('a/b#7', 4000.0), ('a/b#8', 3200.0)]}


class FileProblems(unittest.TestCase):
    def test_filed_once_in_four_weeks_with_its_numbers(self):
        filed = []

        def file_change(state, repo, text, origin):
            filed.append((repo, text, origin))
            return {'ok': True, 'url': f'https://github.com/o/sf/issues/{len(filed)}'}

        with tempfile.TemporaryDirectory() as state:
            first = weekly.file_problems(state, [PROBLEM], 'o/sf', '2026-12-06', 1000.0, file_change)
            again = weekly.file_problems(state, [PROBLEM], 'o/sf', '2026-12-13', 1000.0 + 7 * DAY, file_change)
            later = weekly.file_problems(state, [PROBLEM], 'o/sf', '2027-01-03', 1000.0 + 28 * DAY, file_change)
        self.assertEqual([p['url'] for p in first + again + later],
                         ['https://github.com/o/sf/issues/1', 'https://github.com/o/sf/issues/1', 'https://github.com/o/sf/issues/2'])
        repo, text, origin = filed[0]
        self.assertEqual((repo, origin, len(filed)), ('o/sf', 'metrics weekly', 2))
        self.assertEqual(text.splitlines()[0], "Weekly metrics: build in a/b took 40% of the week's time")
        self.assertIn('2.0 h agent working, 40% of the week\'s 5.0 h', text)
        self.assertIn('- a/b#7: 1.1 h\n- a/b#8: 53 min', text)


class TheWeek(unittest.TestCase):
    def test_a_visit_from_before_the_week_keeps_only_the_in_week_part_of_each_interval(self):
        # owner 0..60, agent 60..100; the week starts at 50: 10 s of owner and 40 s of agent, not the visit's proportions (30 and 20)
        span = {'step': 'grill', 'start': 0.0, 'end': 100.0, 'agent': 40.0, 'owner': 60.0, 'machine': 0.0, 'usd': 0, 'tokens': 0,
                'parts': {'agent': [(60.0, 100.0)], 'owner': [(0.0, 60.0)], 'machine': []}}
        got = weekly._trim(span, 50.0, 200.0)
        self.assertEqual((got['start'], got['owner'], got['agent'], got['machine']), (50.0, 10.0, 40.0, 0.0))

    def test_carehubs_grill_machine_wait_for_the_week_to_6_dec_is_under_an_hour(self):
        # the weekly issue sf#739 said 228.7 h; the ten tasks' real start-up waits came to minutes
        week = json.loads((ROOT / 'tests' / 'fixtures' / 'metrics-clock' / 'carehub-week-2026-12-06.json').read_text())
        until = metrics.when(week['until'])
        since = until - weekly.WEEK
        wait = 0.0
        for i in week['issues']:
            task = f'Braise-Lab/carehub#{i["number"]}'
            f = metrics.task_facts({**i, 'repo': 'Braise-Lab/carehub'}, GATES, [r for r in week['wakeups'] if r['task'] == task],
                                   now=until, trackers=set(week['trackers']))
            wait += sum(weekly._trim(s, since, until)['machine'] for s in f['steps'] if s['step'] == 'grill' and s['end'] > since)
        self.assertLess(wait, 3600)


class ProblemText(unittest.TestCase):
    def test_each_task_with_its_figure_largest_first(self):
        p = {**PROBLEM, 'tasks': [('a/b#8', 5400.0), ('a/b#7', 1800.0)]}
        self.assertIn('- a/b#8: 1.5 h\n- a/b#7: 30 min', weekly.problem_text(p, '2026-12-06'))
        spend = {**PROBLEM, 'part': 'spend', 'value': 9.0, 'total': 20.0, 'tasks': [('a/b#7', 6.0), ('a/b#8', 3.0)]}
        self.assertIn('- a/b#7: $6.00\n- a/b#8: $3.00', weekly.problem_text(spend, '2026-12-06'))



class Speed(unittest.TestCase):
    """Owner, 7 Dec 2026: `metrics --since 24h` took over 400 s (586 gh calls one after another)."""

    def test_a_timeline_is_read_once_per_updatedAt_and_a_502_is_retried(self):
        import json as j, tempfile
        from unittest import mock
        calls = []
        listed = [0]

        def gh(*argv):
            calls.append(argv[0:2])
            if argv[:2] == ('issue', 'list'):
                listed[0] += 1
                if listed[0] == 1:
                    raise RuntimeError('HTTP 502: 502 Bad Gateway')
                return j.dumps([{'number': 5, 'labels': [{'name': 'step:build'}], 'updatedAt': '2026-12-07T01:00:00Z'}])
            return '{"at": "2026-12-07T00:00:00Z", "event": "labeled", "label": "step:build"}'
        with tempfile.TemporaryDirectory() as d, mock.patch.object(weekly.time, 'sleep'):
            cache = weekly.Cache(d)
            first = weekly.issues('acme/app', 0, gh, cache)
            cache.save()
            again = weekly.issues('acme/app', 0, gh, weekly.Cache(d))
        self.assertEqual(first, again)
        self.assertEqual(first[0]['labelEvents'][0]['label'], 'step:build')
        self.assertEqual(sum(1 for c in calls if c == ('api', '--paginate')), 1)      # the second read came from the cache

if __name__ == '__main__':
    unittest.main()
