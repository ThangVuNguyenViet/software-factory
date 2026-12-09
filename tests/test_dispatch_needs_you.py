"""The waiting list and Orca's Needs you are one list (owner, 6 Dec 2026): what waits on a page is planned as Needs you on its item, and
leaves it in the next sync once the page is answered, both ways (a gate page that stops waiting, an ask answered on its page)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, ledger, needsyou  # noqa: E402


def task(*workers, pr=None):
    return ledger.Task(id='a/b#7', repo='a/b', number=7, title='Add export', body='', step='build', ui=False, approvals=frozenset(),
                       workers=tuple(ledger.WorkerRef(dispatch=d, run='run_1', machine='local', role=r, step=r) for d, r in workers),
                       artifacts={'pr': pr} if pr else {})


class Sync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        (self.state / 'ask-server.json').write_text(json.dumps({'url': 'http://localhost:9/c/'}))

    def apply(self, item_for):
        ops = needsyou.plan(self.state)
        needsyou.applied(self.state, [{**o, 'item': o.get('item') or item_for, 'ok': True} for o in ops])
        return ops

    def test_a_gate_page_opens_needs_you_once_and_closes_it_when_it_stops_waiting(self):
        askpage.write_waiting(self.state, [{'key': 'grill:a/b#7', 'task': 'a/b#7', 'title': 'Add export', 'url': 'http://127.0.0.1:5/',
                                            'what': 'the design session'}])
        ops = self.apply('44')
        self.assertEqual([(o['op'], o['key'], o['item']) for o in ops], [('open', 'grill:a/b#7', None)])
        self.assertEqual(ops[0]['line'], 'Waiting on you: the design session for "Add export". Open the page to answer.')
        self.assertEqual(ops[0]['url'], 'http://127.0.0.1:5/')
        self.assertEqual(needsyou.plan(self.state), [])                  # mirrored: nothing to do, the precheck stays quiet
        self.assertFalse(needsyou.pending(self.state))
        askpage.write_waiting(self.state, [])                            # the owner answered the grill page
        self.assertEqual([(o['op'], o['item']) for o in self.apply(None)], [('close', '44')])
        self.assertEqual(needsyou.mirrored(self.state), {})

    def test_an_ask_page_is_mirrored_on_its_tasks_item_and_closes_when_answered(self):
        ask = askpage.create(self.state, 'gate:prototype:a/b#9', 'gate', 'Build it?', askpage.options_of(['Go', 'Change']), task='a/b#9',
                             title='Hand prototype')
        (self.state / 'items.json').write_text(json.dumps({'a/b#9': '51'}))
        ops = self.apply(None)
        self.assertEqual([(o['op'], o['item'], o['url']) for o in ops], [('open', '51', f'http://localhost:9/c/ask/{ask["id"]}')])
        askpage.mark_answered(self.state, ask['id'], 'Go')
        self.assertEqual([(o['op'], o['item']) for o in self.apply(None)], [('close', '51')])

    def test_a_session_page_waits_until_its_grill_session_is_finished(self):
        # 6 Dec 2026: the rule audit was a file:// page; a session's grill page must be served and listed like any other
        session = self.state / 'audit-session'
        session.mkdir()
        (session / 'state.json').write_text(json.dumps({'questions': []}))
        askpage.add_page(self.state, 'page:rule-audit', 'Rule audit', 'your keep, guidance or delete calls', 'http://127.0.0.1:7/', session)
        ops = self.apply('60')
        self.assertEqual([(o['op'], o['key'], o['url']) for o in ops], [('open', 'page:rule-audit', 'http://127.0.0.1:7/')])
        (session / 'state.json').write_text(json.dumps({'questions': [], 'finished': {'at': 'now'}}))
        self.assertEqual([(o['op'], o['item']) for o in self.apply(None)], [('close', '60')])

    def test_an_item_links_the_tasks_live_session_and_pr_and_relinks_a_replaced_worker(self):
        # owner, 7 Dec 2026: item 284 (carehub#1238) showed only GOD's Home Chat; each item shows its session thread like default Orca
        needsyou.write_links(self.state, [task(('ctx_design', 'design'), ('ctx_build', 'build'), pr=12)])
        askpage.write_waiting(self.state, [{'key': 'merge:a/b#7', 'task': 'a/b#7', 'title': 'Add export', 'url': 'u', 'what': 'merge'}])
        ops = self.apply('44')
        self.assertEqual([(o['op'], o.get('links')) for o in ops], [('open', ['dispatch:ctx_build', 'pr:a/b#12'])])
        self.assertEqual(needsyou.plan(self.state), [])
        # the build worker was lost and a fresh one replaced it (sf#702): its ref is appended after the lost one
        needsyou.write_links(self.state, [task(('ctx_design', 'design'), ('ctx_build', 'build'), ('ctx_fresh', 'build'), pr=12)])
        ops = self.apply(None)
        self.assertEqual([(o['op'], o['item'], o.get('links')) for o in ops], [('link', '44', ['dispatch:ctx_fresh'])])
        self.assertEqual(needsyou.plan(self.state), [])

    def test_before_the_build_the_item_links_the_design_session(self):
        self.assertEqual(needsyou.refs(task(('ctx_design', 'design'))), ['dispatch:ctx_design'])
        self.assertEqual(needsyou.refs(task((ledger.PENDING, 'design'))), [])

    def test_a_ref_orca_keeps_refusing_is_dropped_and_the_others_stay_linked(self):
        needsyou.write_links(self.state, [task(('ctx_gone', 'build'), pr=12)])
        (self.state / 'items.json').write_text(json.dumps({'a/b#7': '44'}))
        for _ in range(needsyou.GIVE_UP):
            ops = needsyou.plan(self.state)
            needsyou.applied(self.state, [{**o, 'ok': True, 'linked': ['pr:a/b#12'], 'unlinked': ['dispatch:ctx_gone']} for o in ops])
            self.assertEqual([o['links'] for o in ops], [['dispatch:ctx_gone']] if _ else [['dispatch:ctx_gone', 'pr:a/b#12']])
        self.assertEqual(needsyou.plan(self.state), [])

    def test_a_merged_task_closes_its_items_once_after_the_merge_line(self):
        # item 361 (paino#204, PR #211, 9 Dec 2026): merged on the owner's Merge, yet its items stayed In progress, so GOD read the
        # closed worker's 'failed' as the task's state; 32 items were left like that
        (self.state / 'items.json').write_text(json.dumps({'a/b#7': '44', 'merge:a/b#7': '45', 'a/b#8': '46'}))
        needsyou.note(self.state, 'a/b#7', 'merged:12', 'Merged PR #12.')
        needsyou.finish(self.state, 'a/b#7', 'Merged PR #12.')
        ops = self.apply(None)
        self.assertEqual([(o['op'], o['item']) for o in ops], [('post', '44'), ('done', '44'), ('done', '45')])
        self.assertEqual(ops[-1]['line'], 'Merged PR #12.')
        self.assertEqual(needsyou.plan(self.state), [])

    def test_a_done_that_failed_stays_planned(self):
        (self.state / 'items.json').write_text(json.dumps({'a/b#7': '44'}))
        needsyou.finish(self.state, 'a/b#7', 'Closed.')
        needsyou.applied(self.state, [{**o, 'ok': False} for o in needsyou.plan(self.state)])
        self.assertEqual([o['op'] for o in needsyou.plan(self.state)], ['done'])
        for _ in range(needsyou.GIVE_UP - 1):      # an item Orca will not close (closed by hand) is not tried for ever
            needsyou.applied(self.state, [{**o, 'ok': False} for o in needsyou.plan(self.state)])
        self.assertEqual(needsyou.plan(self.state), [])

    def test_a_failed_op_stays_planned(self):
        askpage.write_waiting(self.state, [{'key': 'merge:a/b#3', 'task': 'a/b#3', 'title': 'x', 'url': 'u', 'what': 'review and merge'}])
        ops = needsyou.plan(self.state)
        needsyou.applied(self.state, [{**ops[0], 'item': None, 'ok': False}])
        self.assertEqual(len(needsyou.plan(self.state)), 1)


if __name__ == '__main__':
    unittest.main()
