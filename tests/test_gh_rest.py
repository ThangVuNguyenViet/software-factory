"""loop/scripts/gh_rest.py (sf#343): the one-shot REST reads left after Pane's PR watch took the polling: `gh api -i`, Link pages
followed, a non-200 is an error, never GraphQL, no cache and no quota floor."""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import gh_rest


def answer(status, body, link=None):
    head = f'HTTP/2.0 {status} X\n' + (f'Link: <https://api.github.com/{link}>; rel="next"\n' if link else '')
    return f'{head}\n{body}'


class FakeGh:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def __call__(self, command, **_):
        self.asked.append(command)
        assert 'graphql' not in ' '.join(command)
        return subprocess.CompletedProcess(command, 0, self.pages[command[-1]], '')


class GhRest(unittest.TestCase):
    def test_a_list_follows_its_link_pages(self):
        fake = FakeGh(
            {'repos/o/r/pulls?page=1': answer(200, '[1, 2]', link='repos/o/r/pulls?page=2'), 'repos/o/r/pulls?page=2': answer(200, '[3]')}
        )
        original = gh_rest.request
        gh_rest.request = lambda path, cwd=None, **kw: original(path, cwd=cwd, run=fake)
        self.addCleanup(setattr, gh_rest, 'request', original)
        self.assertEqual(gh_rest.get_all('repos/o/r/pulls?page=1'), [1, 2, 3])
        self.assertEqual([c[:3] for c in fake.asked], [[gh_rest.GH, 'api', '-i']] * 2)

    def test_a_refused_read_is_an_error_naming_the_path(self):
        fake = FakeGh({'repos/o/r/issues/9': answer(404, '{"message": "Not Found"}')})
        status, _, _ = gh_rest.request('repos/o/r/issues/9', run=fake)
        self.assertEqual(status, 404)
        original = gh_rest.request
        gh_rest.request = lambda path, cwd=None, **kw: original(path, cwd=cwd, run=fake)
        self.addCleanup(setattr, gh_rest, 'request', original)
        with self.assertRaisesRegex(RuntimeError, 'GitHub answered 404 for repos/o/r/issues/9'):
            gh_rest.get_json('repos/o/r/issues/9')

    def test_no_answer_at_all_is_status_zero_with_gh_s_error(self):
        def failing(command, **_):
            return subprocess.CompletedProcess(command, 1, '', 'error connecting to api.github.com')

        self.assertEqual(gh_rest.request('repos/o/r', run=failing), (0, {}, 'error connecting to api.github.com'))


if __name__ == '__main__':
    unittest.main()
