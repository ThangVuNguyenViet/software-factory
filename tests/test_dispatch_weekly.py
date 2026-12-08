"""#652: the weekly page files each of the week's three biggest problems as a step:grill issue with its numbers, and never files the same
problem (repo, step, part) again within four weeks; the page links the issue either way."""

import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import judge, metrics, weekly  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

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


def judged(state, task, efficiency, fit, why_eff='', why_fit='', days_ago=1.0, now=None):
    """A row of <state>/judge.jsonl, as `dispatch judge-record` writes it, `days_ago` before `now`."""
    labels = {'efficiency': efficiency, 'spec-fit': fit}
    at = datetime.fromtimestamp((now or time.time()) - days_ago * DAY, timezone.utc).isoformat(timespec='seconds')
    row = {'task': task, 'repo': task.partition('#')[0], 'labels': labels, 'why': {'efficiency': why_eff, 'spec-fit': why_fit},
           'outlier': judge.outliers(labels), 'worker': 'ctx_j', 'at': at}
    with (Path(state) / judge.FILE).open('a') as handle:
        handle.write(json.dumps(row) + '\n')


def page_data(judge_summary=None):
    now = 1765000000.0
    data = {'since': now - weekly.WEEK, 'until': now, 'table': {}, 'machines': {}, 'routing': {}, 'replay': None, 'failed': {}}
    if judge_summary is not None:
        data['judge'] = judge_summary
    return data


PROBLEMS = [{**PROBLEM, 'url': 'https://github.com/o/sf/issues/1'}, {**PROBLEM, 'step': 'verify', 'url': 'https://github.com/o/sf/issues/2'},
            {**PROBLEM, 'step': 'grill', 'url': 'https://github.com/o/sf/issues/3'}]
WASTEFUL = {'judged': 2, 'efficiency': {'efficient': 1, 'some-waste': 0, 'wasteful': 1}, 'spec-fit': {'fit': 2, 'partial': 0, 'off-spec': 0},
            'outliers': [{'task': 'a/b#9', 'labels': {'efficiency': 'wasteful', 'spec-fit': 'fit'},
                          'why': {'efficiency': 'ran the whole suite eleven times', 'spec-fit': 'the CSV button the spec named'}}]}
CLEAN = {'judged': 1, 'efficiency': {'efficient': 1, 'some-waste': 0, 'wasteful': 0}, 'spec-fit': {'fit': 0, 'partial': 1, 'off-spec': 0},
         'outliers': []}


class JudgeOnThePage(unittest.TestCase):
    """#679 (owner, 6 Dec 2026): the judge's outliers get their own cards under the three biggest problems, outside the ranking and not
    filed; its labels per repo show as counts in "What the judge said" after the per-repo table; neither shows with no judged task."""

    def test_an_outlier_gets_its_own_card_after_the_three_problems(self):
        page = weekly.render(page_data({'a/b': WASTEFUL}), PROBLEMS)
        plain = weekly.render(page_data(), PROBLEMS)
        cards = plain[plain.index('<div class="problems">'):plain.index('</div></div></div>') + len('</div></div></div>')]
        self.assertIn(cards, page)                                   # the three problem cards are unchanged
        self.assertTrue("The judge's outliers" in page, "no outlier cards on the page")
        outliers = page.index("The judge's outliers")
        self.assertLess(page.index(cards), outliers)
        card = page[outliers:]
        self.assertIn('<a href="https://github.com/a/b/issues/9">a/b#9</a> judged wasteful', card)
        self.assertIn('efficiency wasteful: ran the whole suite eleven times', card)
        self.assertNotIn('the CSV button', card)                     # only the worst label's reason
        self.assertIn('A retro runs on this task; it is not filed again here.', card)

    def test_labels_per_repo_without_an_outlier(self):
        page = weekly.render(page_data({'a/b': CLEAN}), PROBLEMS)
        self.assertNotIn("The judge's outliers", page)
        self.assertIn('<tr><th>a/b</th><td>1</td><td>1 efficient, 0 some waste, 0 wasteful</td><td>0 fit, 1 partial, 0 off spec</td></tr>',
                      page.partition('<h2>What the judge said</h2>')[2])

    def test_the_judge_table_sits_after_the_per_repo_table_and_before_the_step_times(self):
        data = page_data({'a/b': CLEAN})
        data['table'] = {'a/b': {'merged': 1, 'autonomy': 1.0, 'cycle': {'median': 3600, 'p90': 3600}, 'cost': {},
                                 'flow_efficiency': 0.5, 'flow_efficiency_no_owner': 0.8, 'first_time_right': {}, 'steps': {}}}
        page = weekly.render(data, PROBLEMS)
        self.assertLess(page.index('<h2>Per repo</h2>'), page.index('<h2>What the judge said</h2>'))
        self.assertLess(page.index('<h2>What the judge said</h2>'), page.index('<h2>Time in each step'))

    def test_no_judged_task_shows_neither(self):
        for data in (page_data(), page_data({})):
            page = weekly.render(data, PROBLEMS)
            self.assertNotIn('What the judge said', page)
            self.assertNotIn("The judge's outliers", page)

    def test_the_week_reads_the_judge_for_its_window_and_an_outlier_is_never_a_problem_to_file(self):
        config = SimpleNamespace(steps=[], repos=['a/b'], home_repo='o/sf')
        with tempfile.TemporaryDirectory() as state:
            judged(state, 'a/b#9', 'wasteful', 'fit', 'ran the whole suite eleven times')
            judged(state, 'a/b#10', 'efficient', 'off-spec', days_ago=8)       # judged before the week: left out
            data = weekly.gather(config, state, time.time(), gh=lambda *a: '[]')
        self.assertEqual(data.get('judge', {}).get('a/b', {}).get('judged'), 1)
        self.assertEqual([o['task'] for o in data.get('judge', {}).get('a/b', {}).get('outliers', [])], ['a/b#9'])
        self.assertEqual(data['problems'], [])          # what file_problems files: the outlier is not among them
        self.assertIn('a/b#9</a> judged wasteful', weekly.render(data, []))


ZERO = {'judged': 0, 'efficiency': {'efficient': 0, 'some-waste': 0, 'wasteful': 0}, 'spec-fit': {'fit': 0, 'partial': 0, 'off-spec': 0},
        'outliers': []}


class JudgeInvariants(unittest.TestCase):
    """sf#628's metric invariants for the judge's summary (#879; owner, 8 Dec 2026)."""
    NOW = 1765000000.0

    def test_a_task_judged_twice_counts_once_with_its_newest_labels(self):
        with tempfile.TemporaryDirectory() as state:
            judged(state, 'a/b#7', 'efficient', 'fit', days_ago=1, now=self.NOW)          # the newer row, written first (another machine's file)
            judged(state, 'a/b#7', 'wasteful', 'off-spec', days_ago=3, now=self.NOW)
            judged(state, 'a/b#8', 'some-waste', 'fit', days_ago=2, now=self.NOW)        # another task of the same repo counts on its own
            s = judge.summary(Path(state), 7 * DAY, self.NOW)
        self.assertEqual(s['a/b']['judged'], 2)
        self.assertEqual(s['a/b']['efficiency'], {'efficient': 1, 'some-waste': 1, 'wasteful': 0})
        self.assertEqual(s['a/b']['outliers'], [])

    def test_the_same_issue_number_in_two_repos_counts_in_each(self):
        with tempfile.TemporaryDirectory() as state:
            judged(state, 'a/b#7', 'wasteful', 'fit', now=self.NOW)
            judged(state, 'c/d#7', 'efficient', 'fit', now=self.NOW)
            s = judge.summary(Path(state), 7 * DAY, self.NOW)
        self.assertEqual((s['a/b']['judged'], s['a/b']['efficiency']['wasteful']), (1, 1))
        self.assertEqual((s['c/d']['judged'], s['c/d']['efficiency']['efficient']), (1, 1))

    def test_a_configured_repo_with_no_judged_task_is_zero_in_the_json_and_off_the_page(self):
        config = SimpleNamespace(steps=[], repos=['a/b', 'c/d'], home_repo='o/sf')
        with tempfile.TemporaryDirectory() as state:
            judged(state, 'a/b#9', 'efficient', 'fit')
            data = weekly.gather(config, state, time.time(), gh=lambda *a: '[]')
        self.assertEqual(data['judge'].get('c/d'), ZERO)
        self.assertEqual(data['judge']['a/b']['judged'], 1)
        page = weekly.render(data, []).partition('<h2>What the judge said</h2>')[2]
        self.assertIn('<tr><th>a/b</th>', page)
        self.assertNotIn('c/d', page)

    def test_a_row_with_an_unreadable_time_or_after_now_is_left_out(self):
        with tempfile.TemporaryDirectory() as state:
            judged(state, 'a/b#1', 'wasteful', 'fit', days_ago=-1, now=self.NOW)          # after now
            judged(state, 'a/b#2', 'efficient', 'fit', now=self.NOW)
            with (Path(state) / judge.FILE).open('a') as handle:
                handle.write(json.dumps({'task': 'a/b#3', 'repo': 'a/b', 'labels': {'efficiency': 'wasteful', 'spec-fit': 'off-spec'},
                                         'outlier': ['efficiency', 'spec-fit'], 'at': 'yesterday'}) + '\n')
            s = judge.summary(Path(state), 7 * DAY, self.NOW)
        self.assertEqual(s['a/b']['judged'], 1)
        self.assertEqual(s['a/b']['efficiency']['efficient'], 1)
        self.assertEqual(s['a/b']['outliers'], [])

    def test_a_malformed_row_is_left_out_and_the_rest_still_count(self):
        with tempfile.TemporaryDirectory() as state:
            judged(state, 'a/b#2', 'efficient', 'fit', now=self.NOW)
            at = datetime.fromtimestamp(self.NOW - DAY, timezone.utc).isoformat(timespec='seconds')
            with (Path(state) / judge.FILE).open('a') as handle:
                for bad in (['a list'], 'a string', {'repo': 'a/b', 'labels': {}, 'at': at},
                            {'task': 'a/b#4', 'repo': 'a/b', 'labels': ['wasteful'], 'at': at},
                            {'task': 'a/b#5', 'repo': 'a/b', 'labels': {'efficiency': ['wasteful']}, 'at': at}):
                    handle.write(json.dumps(bad) + '\n')
            s = judge.summary(Path(state), 7 * DAY, self.NOW)
        self.assertEqual(s['a/b']['judged'], 1)
        self.assertEqual(s['a/b']['efficiency']['efficient'], 1)


class MetricsCommand(Dispatch):
    def test_the_metrics_json_has_the_judges_summary_for_the_window(self):
        self.home.mkdir(parents=True, exist_ok=True)
        judged(self.home, f'{REPO}#9', 'wasteful', 'fit', 'ran the whole suite eleven times', days_ago=2)
        judged(self.home, f'{REPO}#10', 'efficient', 'partial', days_ago=5)                   # inside the default week, outside --since 3d
        done = self.run_cli('metrics', '--since', '3d')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout).get('judge'), {REPO: {
            'judged': 1, 'efficiency': {'efficient': 0, 'some-waste': 0, 'wasteful': 1}, 'spec-fit': {'fit': 1, 'partial': 0, 'off-spec': 0},
            'outliers': [{'task': f'{REPO}#9', 'labels': {'efficiency': 'wasteful', 'spec-fit': 'fit'},
                          'why': {'efficiency': 'ran the whole suite eleven times', 'spec-fit': ''}}]}})


if __name__ == '__main__':
    unittest.main()
