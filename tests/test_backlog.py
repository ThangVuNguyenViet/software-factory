"""The backlog page (ADR 0046, owner 9 Dec 2026): everything waiting on the owner on one page by repo, each with what is asked and the
recommended answer; his Merge on a row is recorded on the PR with the head he saw, then the PR merges only at that head."""
import json
import unittest

from dispatcher import backlog


def pr(n, checks=(), files=('src/a.py',), draft=False, head='h' * 40):
    return {'number': n, 'title': f'PR {n}', 'isDraft': draft, 'headRefOid': head, 'statusCheckRollup': list(checks),
            'files': [{'path': f} for f in files], 'url': f'https://github.com/a/b/pull/{n}'}


class Rows(unittest.TestCase):
    def test_the_recommendation_follows_the_checks(self):
        self.assertEqual(backlog.recommend(pr(1, [{'name': 'test', 'conclusion': 'FAILURE'}]))[0], 'Send back')
        self.assertEqual(backlog.recommend(pr(1, [{'name': 'test', 'status': 'IN_PROGRESS'}]))[0], 'Wait')
        self.assertEqual(backlog.recommend(pr(1, [{'name': 'test', 'conclusion': 'SUCCESS'}])), ('Merge', 'checks green'))
        self.assertEqual(backlog.recommend(pr(1, files=('docs/x.md', 'README.md'))), ('Merge', 'docs only'))

    def test_pages_and_prs_without_a_page_are_grouped_by_repo(self):
        pages = [{'key': 'grill:a/b#7', 'url': 'http://localhost:8765/w/a/b/7/grill/', 'title': 'Export', 'line': 'Waiting on you'},
                 {'key': 'ask-1', 'url': 'http://localhost:8765/ask/ask-1/', 'title': 'Q', 'line': 'Waiting on you: Q?'}]
        got = backlog.rows(pages, {'a/b': [pr(3), pr(4, draft=True), pr(12)]}, {'a/b#12'})
        self.assertEqual([(r['kind'], r.get('pr')) for r in got['a/b']], [('page', None), ('pr', 3)])    # no draft, no PR with a page
        self.assertEqual([r['kind'] for r in got['Questions']], ['page'])
        page = backlog.render(got)
        self.assertIn('Merge PR #3?', page)
        self.assertNotIn('Merge the', page)        # one recommended merge: no group button

    def test_a_task_pr_takes_the_review_pages_merge(self):
        """A dispatcher task's PR: the approval on the issue and the next step under the tick lock, never a merge behind the task's back."""
        calls, merged, answered = [], [], []
        said = backlog.merge([{'repo': 'a/b', 'pr': 3, 'head': 'c' * 40}], lambda *a: calls.append(a) or '',
                             lambda *a: merged.append(a) or 'merged', {'a/b#3': 'a/b#7'},
                             lambda task, head: answered.append((task, head)) or 'Merged.')
        self.assertEqual((calls, merged, answered), ([], [], [('a/b#7', 'c' * 40)]))
        self.assertEqual(said, ['a/b#3: Merged.'])

    def test_his_merge_is_recorded_with_the_head_then_merged_at_that_head(self):
        calls, merged = [], []
        said = backlog.merge([{'repo': 'a/b', 'pr': 3, 'head': 'c' * 40}], lambda *a: calls.append(a) or '',
                             lambda repo, n, head: merged.append((repo, n, head)) or 'merged')
        self.assertIn('"head": "' + 'c' * 40, calls[0][-1])
        self.assertEqual(merged, [('a/b', 3, 'c' * 40)])
        self.assertEqual(said, ['a/b#3: merged'])
        row = json.loads(backlog._hidden({'repo': 'a/b', 'pr': 3, 'head': 'c' * 40}).split('value="')[1].split('"')[0].replace('&quot;', '"'))
        self.assertEqual(row, {'repo': 'a/b', 'pr': 3, 'head': 'c' * 40})


if __name__ == '__main__':
    unittest.main()
