"""#709 (ADR 0031, #685 ticket 1): the pre-merge check. Every tick while a PR waits at the merge gate, and before its review page opens,
the dispatcher reads GitHub's mergeable state. Conflicting: back to the build worker at once, once per head, the owner's Merge (if given)
stands, and the open page says "Updating with main" with Merge off. Not computed yet: look again next tick. When the new head is
verified, Merge comes back on the same page if the PR's own change (patch-id) is unchanged; else the page is the new head's.
Driven through bin/dispatch with the fake gh of test_dispatch_tracer, which answers `mergeable` like GitHub."""

import json
import os
import shutil
import signal
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import askpage, gate, ledger, merge, reviewsession, steps  # noqa: E402
from test_dispatch_merge import DIFF, HEAD1, HEAD2, OTHER, block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402


def fake_gh(rows):
    """gh answering `--json a,b` with only the fields asked for, like the real one: `rows` is one PR (pr view) or a list (pr list)."""
    def gh(*args):
        fields = args[args.index('--json') + 1].split(',')
        if isinstance(rows, Exception):
            raise rows
        pick = lambda r: {k: r[k] for k in fields if k in r}
        return json.dumps([pick(r) for r in rows] if isinstance(rows, list) else pick(rows))
    return gh


class Mergeable(unittest.TestCase):
    def setUp(self):
        self.saved = ledger.gh
        self.addCleanup(setattr, ledger, 'gh', self.saved)

    def test_githubs_three_answers_and_a_failed_read(self):
        for answer, want in (('MERGEABLE', 'clean'), ('CONFLICTING', 'conflicting'), ('UNKNOWN', 'unknown')):
            with self.subTest(answer=answer):
                ledger.gh = fake_gh({'mergeable': answer, 'headRefOid': HEAD1})
                self.assertEqual(merge.mergeable(REPO, 12), want)
        ledger.gh = fake_gh(ledger.GhError('HTTP 502'))
        self.assertEqual(merge.mergeable(REPO, 12), 'unknown')

    def test_the_change_gate_ticks_a_waiting_pr_again_when_github_sees_a_conflict(self):
        task = SimpleNamespace(repo=REPO, artifacts={'pr': '12'}, seen='s')
        fps = []
        for answer in ('MERGEABLE', 'MERGEABLE', 'CONFLICTING'):
            ledger.gh = fake_gh([{'number': 12, 'headRefOid': HEAD1, 'mergeable': answer}])
            fps.append(gate.fingerprint(task, gate.pr_heads([REPO]), []))
        self.assertEqual(fps[0], fps[1])            # nothing moved: the task may be skipped
        self.assertNotEqual(fps[1], fps[2])         # main moved and the PR conflicts now: the task is ticked


class PreMergeCheck(Dispatch):
    def gate_issue(self, approved=False, arts=None):
        labels = ['approved:grill'] + (['approved:merge'] if approved else [])
        return issue(step='merge-gate', labels=labels, comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page', **(arts or {})})])

    def sends(self):
        return [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]

    def test_a_conflicting_pr_goes_back_to_build_before_the_owners_merge_click_and_only_once_per_head(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'mergeable': 'CONFLICTING'}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = [a['action'] for a in self.actions(done)]
        self.assertIn('merge-conflict', acts, done.stdout)
        self.assertNotIn('gate-open', acts)                  # the owner never sees a Merge for a conflict a tick has seen
        self.assertIn('step:build', self.labels())
        self.assertEqual(len(self.sends()), 1)
        self.run_cli('tick')
        self.assertEqual(len(self.sends()), 1)               # once per head
        task = ledger.parse_task(REPO, self.db()['issues'][0], steps.load_config(str(self.config)))
        self.assertEqual(task.returns, ())                   # main moved, not the work: no rework round
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])

    def test_an_approved_merge_on_a_conflicting_pr_goes_back_without_trying_the_merge(self):
        self.seed(self.gate_issue(approved=True), prs={'12': {**pr(), 'mergeable': 'CONFLICTING'}})
        done = self.run_cli('tick')
        self.assertIn('merge-conflict', [a['action'] for a in self.actions(done)], done.stdout)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertIn('approved:merge', self.labels())       # the owner's Merge stands
        self.assertIn('step:build', self.labels())

    def test_the_same_head_still_conflicting_is_not_handed_back_again_and_the_owner_is_asked_on_the_third_tick(self):
        # critic, PR #718: a quiet wait here left the PR silent for ever and never reached merge_failed's ask (#622/#633)
        self.seed(self.gate_issue(arts={f'conflict-{HEAD1[:12]}': 'yes'}), prs={'12': {**pr(), 'mergeable': 'CONFLICTING'}})
        said = [[a['action'] for a in self.actions(self.run_cli('tick'))] for _ in range(3)]
        self.assertEqual(said[:2], [['merge-retry'], ['merge-retry']], said)
        self.assertEqual(said[2], ['merge-failed'], said)
        self.assertEqual([a['kind'] for a in askpage.open_asks(self.home)], ['merge-failed'])     # the owner gets one page
        self.assertEqual(self.sends(), [])
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertIn('step:merge-gate', self.labels())

    def test_github_not_knowing_yet_waits_opens_no_page_and_merges_nothing(self):
        for approved in (False, True):
            with self.subTest(approved=approved):
                self.seed(self.gate_issue(approved=approved), prs={'12': {**pr(), 'mergeable': 'UNKNOWN'}})
                done = self.run_cli('tick')
                self.assertEqual([a['action'] for a in self.actions(done)], ['wait'], done.stdout)
                self.assertIn('GitHub', self.actions(done)[0]['why'])
                self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
                self.assertEqual(self.calls('open'), [])
                self.assertIn('step:merge-gate', self.labels())


class BranchUpdateFirst(Dispatch):
    """#758 (ADR 0035): GitHub's branch update before the implementor; only a real overlap (GitHub says the merge conflicts) goes back."""
    def gate_issue(self):
        return issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                     comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})])

    def updates(self):
        return [c for c in self.calls('gh', 'api', '-X', 'PUT') if c[4].endswith('/update-branch')]

    def sends(self):
        return [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]

    def test_a_conflict_github_can_update_never_reaches_the_implementor_and_the_new_head_merges(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'mergeable': 'CONFLICTING', 'update': 'ok'}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = [a['action'] for a in self.actions(done)]
        self.assertIn('branch-updated', acts, done.stdout)
        self.assertNotIn('merge-conflict', acts)
        self.assertEqual(len(self.updates()), 1)
        self.assertIn('step:merge-gate', self.labels())
        self.assertEqual(self.sends(), [])
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.calls('gh', 'pr', 'merge'), self.db()['merged_heads']), ([['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']], ['e' * 40]))     # the owner's Merge stands
        self.assertIn('step:done', self.labels(), done.stdout)

    def test_an_update_github_has_not_finished_waits_a_tick_before_any_hand_back(self):
        # critic of PR #785: update-branch is asynchronous; the next tick may still read the old, conflicting head
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'mergeable': 'CONFLICTING', 'update': 'slow'}})
        said = [[a['action'] for a in self.actions(self.run_cli('tick'))] for _ in range(2)]
        self.assertIn('branch-updated', said[0], said)
        self.assertNotIn('merge-conflict', said[1], said)
        self.assertIn('step:merge-gate', self.labels())
        self.assertEqual(self.sends(), [])
        said = [a['action'] for a in self.actions(self.run_cli('tick'))]
        self.assertIn('merge-conflict', said)          # still the old head a tick later: GitHub did not take it, the old path
        self.assertEqual(len(self.updates()), 1)

    def test_a_real_overlap_goes_back_to_the_implementor_after_github_says_so(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'mergeable': 'CONFLICTING'}})
        done = self.run_cli('tick')
        self.assertIn('merge-conflict', [a['action'] for a in self.actions(done)], done.stdout)
        self.assertEqual(len(self.updates()), 1)
        self.assertIn('step:build', self.labels())
        moved = [c['body'] for c in self.db()['issues'][0]['comments'] if c['body'].startswith('dispatch: merge-gate -> build')]
        self.assertIn('GitHub could not update', moved[0])
        self.assertEqual(len(self.sends()), 1)

    def test_a_merge_refused_as_a_conflict_or_an_out_of_date_branch_tries_the_update_first(self):
        for refusal in ('Not merged: main conflicts with b in src/schema.ts.',
                        'Pull request #12 is not mergeable: the head branch is not up to date with the base branch.'):
            with self.subTest(refusal=refusal):
                self.seed(self.gate_issue(), prs={'12': {**pr(), 'update': 'ok'}})
                self.merge_fails(refusal)
                done = self.run_cli('tick')
                self.assertEqual(done.returncode, 0, done.stderr)
                acts = [a['action'] for a in self.actions(done)]
                self.assertIn('branch-updated', acts, done.stdout)
                self.assertNotIn('merge-conflict', acts)
                self.assertIn('step:merge-gate', self.labels())
                self.assertEqual(self.sends(), [])


class HeldPage(unittest.TestCase):
    """The review session while the PR is updated: no server, the session files only."""
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        page = self.dir / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>review</body></html>')
        self.task = SimpleNamespace(repo=REPO, number=7, title='Add the thing', artifacts={'pr': '12'})
        self.session = reviewsession.create(self.dir, self.task, page, HEAD1)
        reviewsession.set_hook(self.session, ['true'], {'kind': 'review', 'task': f'{REPO}#7', 'head': HEAD1})
        (self.session / 'server.json').write_text(json.dumps({'pid': os.getpid(), 'url': 'http://127.0.0.1:1/'}))   # this process serves it
        reviewsession.announce(self.dir, self.task, 'http://127.0.0.1:1/', HEAD1, page, self.session)

    def q1(self):
        return reviewsession.read_state(self.session)['questions'][0]

    def test_hold_says_updating_with_main_and_keeps_merge_on(self):
        # owner, 7 Dec 2026: Merge is never off; a conflict fix is no change
        self.assertTrue(reviewsession.hold(self.dir, self.task, 'PR #12 conflicts with main.'))
        st = reviewsession.read_state(self.session)
        self.assertTrue(st['intent'].startswith('Updating with main'), st['intent'])
        self.assertEqual([o['k'] for o in self.q1()['options']], ['A', 'B', 'C'])
        self.assertTrue(reviewsession.hold(self.dir, self.task, 'again'))       # twice is once
        reviewsession.repin(self.dir, self.task, HEAD2)
        self.assertEqual([o['k'] for o in self.q1()['options']], ['A', 'B', 'C'])

    def test_repin_brings_merge_back_on_the_same_session_pinned_to_the_new_head(self):
        reviewsession.hold(self.dir, self.task, 'PR #12 conflicts with main.')
        self.assertTrue(reviewsession.repin(self.dir, self.task, HEAD2))
        st = reviewsession.read_state(self.session)
        self.assertEqual(st['intent'], '')
        self.assertIn('Updated with main', self.q1()['body'])
        self.assertEqual(self.q1()['rec']['option'], 'A')
        self.assertEqual(reviewsession.who(self.session)['head'], HEAD2)       # a click on the page is answered at the new head
        self.assertEqual(reviewsession.live(self.dir, self.task)['head'], HEAD2)


SERVER = reviewsession.grill_home() / 'server.mjs'


@unittest.skipUnless(SERVER.is_file() and shutil.which('node'), 'grill-with-ui and node are needed to serve a session')
class UpdatingWithMain(Dispatch):
    """The whole path on a served page: it waits, main moves, the page turns Merge off, the worker pushes, Merge comes back."""
    def tearDown(self):
        for info in (self.home / 'review-serve').glob('*.json'):
            got = json.loads(info.read_text())
            for pid in (got.get('pid'), got.get('server_pid')):
                try:
                    os.kill(pid, signal.SIGTERM)
                except (OSError, TypeError):
                    pass

    def run_cli(self, *args, **kw):
        os.environ['GRILL_WITH_UI'] = str(reviewsession.grill_home())
        os.environ['ORCA_CLI_COMMAND'] = str(self.bin / 'orca')
        return super().run_cli(*args, **kw)

    def state_of(self, url):
        return json.loads(urllib.request.urlopen(url + 'state').read())

    def set_pr(self, **fields):
        db = self.db()
        db['prs']['12'].update(fields)
        self.state_file.write_text(json.dumps(db))

    def wait_handled(self, url, seq):
        end = time.time() + 20
        while time.time() < end:
            st = self.state_of(url)
            if st['agent']['handled'] >= seq:
                return st
            time.sleep(0.2)
        self.fail('the listener did not handle the event')

    def waiting_page_then_conflict(self):
        page = self.built_page()
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': page})]), prs={'12': pr()})
        self.assertEqual(self.run_cli('tick').returncode, 0)
        url = self.calls('open')[0][-1]
        self.assertEqual([o['k'] for o in self.state_of(url)['questions'][0]['options']], ['A', 'B', 'C'])
        self.set_pr(mergeable='CONFLICTING')                 # another PR merged into main
        done = self.run_cli('tick')
        self.assertIn('merge-conflict', [a['action'] for a in self.actions(done)], done.stdout + done.stderr)
        st = self.state_of(url)
        self.assertTrue(st['intent'].startswith('Updating with main'), st['intent'])
        self.assertEqual([o['k'] for o in st['questions'][0]['options']], ['A', 'B', 'C'])     # Merge stays on (owner, 7 Dec 2026)
        return page, url

    def worker_pushes(self, page, diff):
        self.set_pr(head=HEAD2, diff=diff, mergeable='MERGEABLE')
        self.critic_decided()
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', page)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('step:merge-gate', self.labels(), done.stdout)

    def test_the_same_change_gets_merge_back_on_the_same_page_pinned_to_the_new_head(self):
        page, url = self.waiting_page_then_conflict()
        self.worker_pushes(page, DIFF)
        self.assertEqual(len(self.calls('open')), 1)                       # the same page, no new tab
        st = self.state_of(url)
        self.assertEqual(st['intent'], '')
        self.assertEqual([o['k'] for o in st['questions'][0]['options']], ['A', 'B', 'C'])
        code = urllib.request.urlopen(urllib.request.Request(url + 'send', json.dumps(
            {'actions': [{'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'}]}).encode(), {'content-type': 'application/json'}))
        seq = json.loads(code.read())['seq']
        self.assertEqual(self.wait_handled(url, seq)['questions'][0]['status'], 'answered')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])
        self.assertEqual(self.db()['merged_heads'], [HEAD2])

    def click(self, url, option, note=''):
        answer = {'q': 'q1', 'type': 'answer', 'kind': 'text', 'text': note} if note else {'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': option}
        got = urllib.request.urlopen(urllib.request.Request(url + 'send', json.dumps({'actions': [answer]}).encode(), {'content-type': 'application/json'}))
        return self.wait_handled(url, json.loads(got.read())['seq'])

    def test_send_back_on_the_held_page_reaches_the_build_worker(self):
        # critic, PR #718: the held page offered Send back and Hold, and the dispatcher refused both while the PR was being updated
        page, url = self.waiting_page_then_conflict()
        before = len(self.calls('orca', 'orchestration', 'send'))
        st = self.click(url, 'B', note='keep the old column order')
        self.assertEqual(st['questions'][0]['status'], 'answered', st['questions'][0]['thread'])
        sent = self.calls('orca', 'orchestration', 'send')[before:]
        self.assertEqual(len(sent), 1)
        self.assertIn('keep the old column order', Path(sent[0][sent[0].index('--body-file') + 1]).read_text())
        self.assertTrue(any('Owner answered "Send back"' in c['body'] for c in self.db()['issues'][0]['comments']))
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])

    def test_hold_on_the_held_page_is_taken(self):
        page, url = self.waiting_page_then_conflict()
        st = self.click(url, 'C')
        self.assertEqual(st['questions'][0]['status'], 'answered', st['questions'][0]['thread'])
        self.assertIn('Hold', self.db()['issues'][0]['comments'][-1]['body'])

    def test_github_updates_the_branch_on_the_same_page_and_merge_merges_the_updated_pr(self):
        # #758 (ADR 0035): no implementor; the page says it is updated with main (Merge stays on, owner 7 Dec 2026), then it is kept
        page = self.built_page()
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': page})]), prs={'12': pr()})
        self.assertEqual(self.run_cli('tick').returncode, 0)
        url = self.calls('open')[0][-1]
        self.set_pr(mergeable='CONFLICTING', update='ok')    # another PR merged into main; GitHub can merge it into this branch
        done = self.run_cli('tick')
        self.assertIn('branch-updated', [a['action'] for a in self.actions(done)], done.stdout + done.stderr)
        st = self.state_of(url)
        self.assertTrue(st['intent'].startswith('Updating with main'), st['intent'])
        self.assertEqual([o['k'] for o in st['questions'][0]['options']], ['A', 'B', 'C'])
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.calls('open')), 1)                       # the same page, no new tab
        st = self.state_of(url)
        self.assertEqual(st['intent'], '')
        self.assertEqual([o['k'] for o in st['questions'][0]['options']], ['A', 'B', 'C'])
        self.click(url, 'A')
        self.assertEqual((self.calls('gh', 'pr', 'merge'), self.db()['merged_heads']), ([['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']], ['e' * 40]))
        self.assertEqual([c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c], [])

    def test_a_conflict_fix_that_changed_the_patch_keeps_the_same_page(self):
        # owner, 7 Dec 2026: a conflict fix is no change: no new page, Merge stays on
        page, url = self.waiting_page_then_conflict()
        self.worker_pushes(page, OTHER)
        self.assertEqual(len(self.calls('open')), 1, self.calls('open'))
        self.assertEqual([o['k'] for o in self.state_of(url)['questions'][0]['options']], ['A', 'B', 'C'])

    def test_merge_on_the_held_page_merges_once_the_update_lands(self):
        page, url = self.waiting_page_then_conflict()
        st = self.click(url, 'A')
        self.assertEqual(st['questions'][0]['status'], 'answered', st['questions'][0]['thread'])
        self.assertIn('approved:merge', self.labels())
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.set_pr(head=HEAD2, diff=OTHER, mergeable='MERGEABLE')
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', page)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'pr', 'merge')[-1][:4], ['gh', 'pr', 'merge', '12'])

if __name__ == '__main__':
    unittest.main()
