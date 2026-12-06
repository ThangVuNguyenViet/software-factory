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
from dispatcher import judge, weekly  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

DAY = 24 * 3600
PROBLEM = {'repo': 'a/b', 'step': 'build', 'part': 'agent', 'value': 7200.0, 'share': 0.4, 'total': 18000.0, 'tasks': ['a/b#7', 'a/b#8']}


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
        self.assertIn('- a/b#7\n- a/b#8', text)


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
        self.assertNotIn('<tr><th>a/b</th><td>1</td><td>1 efficient, 0 some waste, 0 wasteful</td><td>0 fit, 1 partial, 0 off spec</td></tr>',
                      page.partition('<h2>What the judge said</h2>')[0])   # after the per-repo table, never before it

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


class MetricsCommand(Dispatch):
    def test_the_metrics_json_has_the_judges_summary_for_the_window(self):
        self.home.mkdir(parents=True, exist_ok=True)
        judged(self.home, f'{REPO}#9', 'wasteful', 'fit', 'ran the whole suite eleven times', days_ago=2)
        judged(self.home, f'{REPO}#10', 'efficient', 'partial', days_ago=10)
        done = self.run_cli('metrics', '--since', '7d')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout).get('judge'), judge.summary(self.home, 7 * DAY))


if __name__ == '__main__':
    unittest.main()
