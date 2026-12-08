"""Each task's Needs-you item is its conversation thread again (owner, 7 Dec 2026, sf#818, option A): every decision made on a page is
posted on the task's item once, by code; text the owner types in the item reaches the task's worker; the gates stay buttons."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import ledger, needsyou  # noqa: E402

WORKERS = ('<!-- dispatch:workers -->\n```json\n' + json.dumps({'workers': [
    {'dispatch': 'ctx_build', 'run': 'run_1', 'machine': 'local', 'role': 'build', 'step': 'build'}], 'artifacts': {'pr': 12}}) + '\n```')


def comment(n, body):
    return {'body': body, 'url': f'https://github.com/a/b/issues/7#issuecomment-{n}'}


def issue(*comments, step='merge-gate'):
    return {'number': 7, 'title': 'Add export', 'body': '', 'labels': [{'name': f'step:{step}'}],
            'comments': [comment(1, WORKERS), *comments]}


class Decisions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        (self.state / 'items.json').write_text(json.dumps({'a/b#7': '44'}))

    def tick(self, *comments, step='merge-gate'):
        needsyou.write_links(self.state, [ledger.parse_task('a/b', issue(*comments, step=step))])

    def sync(self):
        ops = [o for o in needsyou.plan(self.state) if o['op'] == 'post']
        needsyou.applied(self.state, [{**o, 'ok': True} for o in ops])
        return [(o['item'], o['line']) for o in ops]

    def test_a_send_back_on_the_review_page_is_posted_on_the_tasks_item_once(self):
        self.tick()
        self.assertEqual(self.sync(), [])
        send_back = comment(2, 'Owner answered "Send back":\n\n> The export button is cut off on a phone.')
        self.tick(send_back, step='build')
        self.assertEqual(self.sync(), [('44', 'Sent back: The export button is cut off on a phone.')])
        self.tick(send_back, step='build')                     # the next tick reads the same comment: nothing twice
        self.assertEqual(self.sync(), [])

    def test_approvals_and_hold_read_as_one_line_each(self):
        self.tick()
        self.tick(comment(2, 'Approved grill by owner on 2026-12-07:\n\n> agree'),
                  comment(3, 'Owner answered "Hold".'))
        self.assertEqual(self.sync(), [('44', 'Spec approved.'), ('44', 'Held.')])

    def test_a_merge_is_posted_after_the_merge_closed_the_issue(self):
        self.tick()
        needsyou.note(self.state, 'a/b#7', 'merged:12', 'Merged PR #12.')     # the tick merged it; the issue is closed
        needsyou.write_links(self.state, [])                                  # the next tick no longer reads the task
        self.assertEqual(self.sync(), [('44', 'Merged PR #12.')])
        needsyou.write_links(self.state, [])
        self.assertEqual(self.sync(), [])

    def test_what_was_on_the_issue_before_the_item_thread_existed_is_not_posted(self):
        # the first sync after install: the old decisions are history, never a flood of comments on every open item
        self.tick(comment(2, 'Approved grill by owner on 2026-12-07:\n\n> agree'))
        self.assertEqual(self.sync(), [])


if __name__ == '__main__':
    unittest.main()
