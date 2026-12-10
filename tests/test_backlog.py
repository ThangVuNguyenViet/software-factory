"""The backlog page (ADR 0046, owner 9 Dec 2026): everything waiting on the owner on one page by repo, each with what is asked and the
recommended answer, each a link to the page where he answers."""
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
        self.assertNotIn('<form', page)        # a list of links: the merge itself is the review page's (owner, 10 Dec 2026)


if __name__ == '__main__':
    unittest.main()
