"""The waiting list reaches Orca's Needs you through the minute check (ADR 0046; owner, 6 Dec 2026: one list): what waits on a page
gets an item linking its fixed address and its task's session and PR, and leaves Needs you once the page is answered. Orca's items are
faked here as a list the planned writes are applied to, as GOD's router applies them."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, ledger, minute, needsyou  # noqa: E402


def task(*workers, pr=None):
    return ledger.Task(id='a/b#7', repo='a/b', number=7, title='Add export', body='', step='build', ui=False, approvals=frozenset(),
                       workers=tuple(ledger.WorkerRef(dispatch=d, run='run_1', machine='local', role=r, step=r) for d, r in workers),
                       artifacts={'pr': pr} if pr else {})


class Sync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.items = []

    def link(self, ref):
        kind = ref.split(':', 1)[0] if ref.split(':', 1)[0] in ('dispatch', 'pr') else 'url'
        return {'kind': kind, 'ref': ref.split(':', 1)[1] if kind != 'url' else ref, 'state': 'running'}

    def apply(self):
        """One minute: the plan from the facts, applied to the fake Orca."""
        ops = minute.plan(self.items, minute.pages(self.state), {}, minute.sent(self.state), minute.task_refs(self.state))
        for o in ops:
            if o['op'] == 'open' and not o['item']:
                self.items.append({'number': len(self.items) + 40, 'status': 'needs_you', 'title': o['title'],
                                   'links': [self.link(r) for r in o['links']]})
                continue
            it = next(i for i in self.items if str(i['number']) == o['item'])
            it['links'] += [self.link(r) for r in o.get('links') or []]
            it['status'] = {'open': 'needs_you', 'close': 'in_progress', 'done': 'done'}.get(o['op'], it['status'])
        return ops

    def test_a_gate_page_opens_needs_you_once_and_closes_it_when_it_stops_waiting(self):
        askpage.write_waiting(self.state, [{'key': 'grill:a/b#7', 'task': 'a/b#7', 'title': 'Add export', 'url': 'http://127.0.0.1:5/',
                                            'what': 'the design session'}])
        ops = self.apply()
        self.assertEqual([(o['op'], o['key'], o['item']) for o in ops], [('open', 'grill:a/b#7', None)])
        self.assertEqual(ops[0]['line'], 'Waiting on you: the design session for "Add export". Open the page to answer.')
        self.assertEqual(ops[0]['url'], f'{askpage.PAGES}/w/a/b/7/grill/')
        self.assertEqual(self.apply(), [])                               # shown: nothing to do
        askpage.write_waiting(self.state, [])                            # the owner answered the grill page
        self.assertEqual([(o['op'], o['item']) for o in self.apply()], [('close', '40')])
        self.assertEqual(self.apply(), [])

    def test_an_ask_page_goes_on_its_tasks_item_and_leaves_needs_you_when_answered(self):
        ask = askpage.create(self.state, 'gate:prototype:a/b#9', 'gate', 'Build it?', askpage.options_of(['Go', 'Change']), task='a/b#9',
                             title='Hand prototype')
        (self.state / 'task-links.json').write_text(json.dumps({'a/b#9': ['dispatch:ctx_p']}))
        self.items.append({'number': 51, 'status': 'in_progress', 'title': 'Hand prototype', 'links': [self.link('dispatch:ctx_p')]})
        ops = self.apply()
        self.assertEqual([(o['op'], o['item'], o['url']) for o in ops], [('open', '51', f'{askpage.PAGES}/ask/{ask["id"]}/')])
        askpage.mark_answered(self.state, ask['id'], 'Go')
        self.assertEqual([(o['op'], o['item']) for o in self.apply()], [('close', '51')])

    def test_a_session_page_waits_until_its_grill_session_is_finished(self):
        # 6 Dec 2026: the rule audit was a file:// page; a session's grill page must be served and listed like any other
        session = self.state / 'audit-session'
        session.mkdir()
        (session / 'state.json').write_text(json.dumps({'questions': []}))
        askpage.add_page(self.state, 'page:rule-audit', 'Rule audit', 'your keep, guidance or delete calls', 'http://127.0.0.1:7/', session)
        ops = self.apply()
        self.assertEqual([(o['op'], o['key'], o['url']) for o in ops], [('open', 'page:rule-audit', f'{askpage.PAGES}/page/page%3Arule-audit/')])
        (session / 'state.json').write_text(json.dumps({'questions': [], 'finished': {'at': 'now'}}))
        self.assertEqual([(o['op'], o['item']) for o in self.apply()], [('close', '40')])

    def test_an_item_links_the_tasks_live_session_and_pr_and_relinks_a_replaced_worker(self):
        # owner, 7 Dec 2026: item 284 (carehub#1238) showed only GOD's Home Chat; each item shows its session thread like default Orca
        needsyou.write_links(self.state, [task(('ctx_design', 'design'), ('ctx_build', 'build'), pr=12)])
        askpage.write_waiting(self.state, [{'key': 'merge:a/b#7', 'task': 'a/b#7', 'title': 'Add export', 'url': 'u', 'what': 'merge'}])
        ops = self.apply()
        self.assertEqual([(o['op'], o.get('links')) for o in ops], [('open', [f'{askpage.PAGES}/w/a/b/7/merge/', 'dispatch:ctx_build', 'pr:a/b#12'])])
        self.assertEqual(self.apply(), [])
        # the build worker was lost and a fresh one replaced it (sf#702): its ref is appended after the lost one
        needsyou.write_links(self.state, [task(('ctx_design', 'design'), ('ctx_build', 'build'), ('ctx_fresh', 'build'), pr=12)])
        self.assertEqual([(o['op'], o['item'], o.get('links')) for o in self.apply()], [('link', '40', ['dispatch:ctx_fresh'])])
        self.assertEqual(self.apply(), [])

    def test_before_the_build_the_item_links_the_design_session(self):
        self.assertEqual(needsyou.refs(task(('ctx_design', 'design'))), ['dispatch:ctx_design'])
        self.assertEqual(needsyou.refs(task((ledger.PENDING, 'design'))), [])


if __name__ == '__main__':
    unittest.main()
