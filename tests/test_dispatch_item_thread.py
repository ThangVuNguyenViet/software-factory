"""Each task's Needs-you item is its conversation thread again (owner, 7 Dec 2026, sf#818, option A): every decision made on a page is
posted on the task's item once, by code; text the owner types in the item reaches the task's worker; the gates stay buttons."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import itemthread, ledger, needsyou  # noqa: E402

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

    def test_decisions_as_the_live_issues_write_them_read_as_one_line_each(self):
        # carehub#1212 and #1267 (8 Dec 2026): a design session's approval names the owner and the session; an ask's answer record was
        # written three times for one answer
        ask = ('<!-- dispatch:ask id=k1 -->\n' + json.dumps({'question': 'May I add the R2 subscription?', 'options': []}))
        answer = '<!-- dispatch:ask-answer id=k1 -->\nOwner answered: Yes, add it'
        self.tick()
        self.tick(comment(2, 'Approved grill by the owner in ctx_ae49807e763e on 2026-12-06:\n\n> agree'),
                  comment(3, 'Approved prototype by dispatcher (software-factory work: no owner gate, owner 8 Dec 2026) on 2026-12-08:\n\n> x'),
                  comment(4, ask), comment(5, answer), comment(6, answer), comment(7, answer))
        self.assertEqual(self.sync(), [('44', 'Spec approved.'), ('44', 'Prototype approved by dispatcher.'),
                                       ('44', 'You answered "May I add the R2 subscription?": Yes, add it')])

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


# The owner's comment on an item, as Orca mails it to GOD (GOD's Pi session, 8 Dec 2026, item 326; payload elided).
def items_mail(item, title, event, text, kind='commented'):
    return (f'──── From: ORCA:ITEMS (orca:items) (status) ────\nSubject: Your owner updated (item {item} "{title}")\n'
            f'Your owner changed item {item} "{title}":\n- item {item} "{title}": {kind} (event {event}):\n<<<\n{text}\n>>>\n'
            f'Check with `orca bot item show <n>` before acting: items may have changed since, and mail can repeat after a crash.\n'
            f'[Payload: {{"botItems":[{{"number":{item},"eventId":"{event}","kind":"commented"}}]}}]')


class Replies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        (self.state / 'items.json').write_text(json.dumps({'a/b#7': '44', 'grill:a/b#9': '45', 'a/b#8': '46'}))
        self.export = ledger.parse_task('a/b', issue())
        other = issue(step='build')
        other['comments'] = [comment(1, WORKERS.replace('ctx_build', 'ctx_other'))]
        self.other = ledger.parse_task('a/b', {**other, 'number': 8, 'title': 'Other'})
        self.sent = []

    def deliver(self, task, text):
        self.sent.append((task.id, task.primary.dispatch, text))
        return {'ok': True}

    def relay(self, mail, tasks=None):
        return itemthread.relay(self.state, mail, tasks if tasks is not None else [self.export, self.other], self.deliver)

    def test_a_reply_typed_in_the_item_reaches_that_tasks_worker_and_no_other(self):
        got = self.relay(items_mail(44, 'Add export', 'e4509', 'Why does the export skip archived rows?'))
        self.assertTrue(got['handled'])
        self.assertEqual(self.sent, [('a/b#7', 'ctx_build', 'Why does the export skip archived rows?')])
        self.assertEqual(got['replies'], [])

    def test_merge_typed_in_the_item_is_a_message_to_the_worker_and_merges_nothing(self):
        got = self.relay(items_mail(44, 'Add export', 'e4510', 'merge'))
        self.assertEqual(self.sent, [('a/b#7', 'ctx_build', 'merge')])
        self.assertTrue(got['handled'])
        task = ledger.parse_task('a/b', issue())
        self.assertNotIn('merge', task.approvals)

    def test_the_same_event_mailed_twice_reaches_the_worker_once(self):
        mail = items_mail(44, 'Add export', 'e4511', 'ok')
        self.relay(mail)
        self.relay(mail)
        self.assertEqual(len(self.sent), 1)

    def test_a_task_with_no_live_worker_gets_one_line_saying_which_step_holds_it(self):
        idle = ledger.parse_task('a/b', {'number': 9, 'title': 'Hand prototype', 'body': '', 'labels': [{'name': 'step:prototype-gate'}],
                                         'comments': []})
        got = self.relay(items_mail(45, 'Hand prototype', 'e4512', 'go on'), [idle])
        self.assertTrue(got['handled'])
        self.assertEqual(self.sent, [])
        self.assertEqual(got['replies'], [{'item': '45', 'text': 'No session works on this task now. Its step: prototype gate.'}])

    def test_a_comment_on_an_item_that_is_no_tasks_goes_on_to_god(self):
        got = self.relay(items_mail(99, 'Baron: rebase PR #120', 'e4513', 'remind me why we need Docker?'))
        self.assertFalse(got['handled'])
        self.assertEqual(self.sent, [])


if __name__ == '__main__':
    unittest.main()
