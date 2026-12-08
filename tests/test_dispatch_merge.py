"""#519: verify, review and merge steps through bin/dispatch with fake gh, orca, rsync and ship (the fakes of test_dispatch_tracer)."""

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import ledger, prs, steps  # noqa: E402
from test_dispatch_tracer import FAKE_TOOL, REPO, Dispatch  # noqa: E402
from test_dispatch_tracer import issue as tracer_issue  # noqa: E402


def issue(comments=(), **kw):
    """The tracer's issue (each approved:<gate> label with its answer comment) plus extra comments such as the workers block."""
    made = tracer_issue(**kw)
    made['comments'] += list(comments)
    return made

DIFF = 'diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n'
OTHER = DIFF.replace('x = 2', 'x = 3')
HEAD1, HEAD2 = 'a' * 40, 'b' * 40


def pr(head=HEAD1, files=('a.py',), diff=DIFF):
    return {'head': head, 'files': list(files), 'diff': diff}


def block(workers=(), artifacts=None):
    body = ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': list(workers), 'artifacts': artifacts or {}}) + '\n```'
    return {'body': body, 'url': 'https://x/issues/7#issuecomment-55'}


def worker(role, step, patch=None, done=False, run='run_0123456789ab'):
    return {'dispatch': 'ctx_aaaaaaaaaaaa', 'run': run, 'machine': 'local', 'role': role, 'step': step, 'patch_id': patch, 'done': done}


class Verify(Dispatch):
    def decide(self, decision, head=HEAD1):
        d = self.root / 'godstate'
        d.mkdir(exist_ok=True)
        (d / 'critic-decisions.json').write_text(json.dumps({f'{REPO}#12@{head}': {
            'pr': f'{REPO}#12', 'head': head, 'decision': decision, 'decidedAt': '2026-12-04T10:00:00'}}))

    def verify_issue(self, workers=()):
        return issue(step='verify', labels=['approved:grill'], comments=[block(workers, {'pr': '12'})])

    def current_patch_id(self, diff=DIFF):
        import subprocess
        out = subprocess.run(['git', 'patch-id', '--stable'], input=diff, capture_output=True, text=True).stdout
        return out.split()[0]

    def test_build_worker_done_moves_to_verify_with_the_pr_recorded(self):
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([worker('build', 'build')])]), prs={'12': pr()})
        self.critic_decided()
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        self.assertEqual(done.returncode, 0, done.stderr)
        again = self.run_cli('tick')
        # critic-decide said small: build -> verify -> merge-gate in one tick
        self.assertEqual([a['action'] for a in self.actions(again)], ['move', 'move', 'gate-open'], again.stderr)
        self.assertEqual(self.labels(), {'step:merge-gate', 'approved:grill'})

    def test_verify_waits_until_critic_decide_has_run(self):
        self.seed(self.verify_issue(), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['wait'])
        self.assertEqual(self.calls('orca'), [])

    def test_verify_tells_the_implementor_once_to_run_critic_decide(self):
        # acceptance, 4 Dec 2026: three PRs sat at verify because no implementor had run critic-decide
        self.seed(self.verify_issue([worker('build', 'build')]), prs={'12': pr()})
        first = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(first)][:1], ['resume-worker'], first.stderr)
        body = next(c for c in self.calls('orca', 'orchestration', 'send'))
        sent = Path(body[body.index('--body-file') + 1]).read_text()
        self.assertIn('critic-decide --pr', sent)
        self.assertIn(f'{REPO}#12', sent)
        again = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'], again.stderr)

    def test_a_vm_tasks_decision_is_read_from_the_vm(self):
        # acceptance test 4 Dec 2026: the VM implementor's critic-decide record exists only on brother-vm
        record = json.dumps({f'{REPO}#12@{HEAD1}': {'pr': f'{REPO}#12', 'head': HEAD1, 'decision': 'small', 'decidedAt': '2026-12-04T10:00:00'}})
        (self.bin / 'ssh').write_text(FAKE_TOOL + 'if "critic-decisions.json" in sys.argv[-1]: print(%r)\n' % record)
        self.seed(issue(step='verify', labels=['approved:grill', 'on:brother-vm'], comments=[block([], {'pr': '12'})]), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual(self.actions(done)[0]['to'], 'merge-gate', done.stderr)

    def test_small_decision_skips_verify(self):
        self.decide('small')
        self.seed(self.verify_issue(), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual(self.actions(done)[0]['to'], 'merge-gate')
        self.assertEqual(self.calls('orca'), [])

    def test_big_decision_asks_the_primary_thread_to_run_the_critic_no_new_session(self):
        # ADR 0019, owner 5 Dec 2026: one primary thread per task; verify never starts a session of its own
        self.decide('big')
        self.seed(self.verify_issue([worker('build', 'build')]), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'], done.stderr)
        self.assertEqual(self.starts(), [])
        body = next(c for c in self.calls('orca', 'orchestration', 'send'))
        self.assertIn('pi-subagents reviewer', Path(body[body.index('--body-file') + 1]).read_text())
        again = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'])

    def test_a_verified_patch_moves_to_the_merge_gate(self):
        self.decide('big')
        self.seed(self.verify_issue([worker('build', 'build')]), prs={'12': pr()})
        self.run_cli('tick')
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'verifier', '--pr', '12')
        self.assertEqual(done.returncode, 0, done.stderr)
        tick = self.run_cli('tick')
        self.assertIn('merge-gate', json.dumps(self.actions(tick)) + json.dumps(self.actions(done)) + str(self.labels()))

    def test_a_rebase_with_the_same_patch_id_is_not_verified_again(self):
        self.decide('big', HEAD2)
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([worker('build', 'build')],
                       {'pr': '12', 'verified-patch': self.current_patch_id()})]), prs={'12': pr(head=HEAD2)})
        done = self.run_cli('tick')
        self.assertEqual(self.actions(done)[0].get('to'), 'merge-gate')
        self.assertEqual(self.starts(), [])

    def test_a_changed_patch_is_verified_again_by_the_same_thread(self):
        self.decide('big', HEAD2)
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([worker('build', 'build')],
                       {'pr': '12', 'verified-patch': self.current_patch_id()})]), prs={'12': pr(head=HEAD2, diff=OTHER)})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'])
        self.assertEqual(self.starts(), [])


class MergeGate(Dispatch):
    def gate_issue(self, labels=('approved:grill',), artifacts=None):
        arts = {'pr': '12', 'review-page': '/tmp/page', **(artifacts or {})}
        return issue(step='merge-gate', labels=list(labels), comments=[block([], arts)])

    def test_without_approved_merge_the_gate_opens_the_page_and_merges_nothing(self):
        self.seed(self.gate_issue(), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['gate-open'])
        self.assertEqual(self.calls('ship'), [])
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertIn('/tmp/page', self.actions(done)[0]['url'])

    def test_approved_merge_runs_gh_unpinned_then_closes_the_task(self):
        # sf#782, owner 7 Dec 2026: ship merge is retired; every repo merges with gh pr merge --merge, never pinned to a head
        self.seed(self.gate_issue(), prs={'12': pr()})
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'merge', '--answer', 'Merge')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([a['action'] for a in self.actions(done)], ['merge'])
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])
        self.assertEqual(self.calls('ship'), [])
        self.assertEqual(self.calls('ui-baseline'), [])          # no screens, no baseline promotion
        self.assertEqual(self.labels(), {'step:done', 'approved:grill', 'approved:merge'})
        self.assertTrue(self.db()['issues'][0].get('closed'))

    def test_a_pr_with_screen_pairs_gets_its_baseline_commit_before_the_merge(self):
        # sf#782: the UI baseline promotion moved from ship merge into the dispatcher, a step before the merge, for a PR with screens
        self.seed(self.gate_issue(labels=('approved:grill', 'approved:prototype', 'approved:merge')),
                  prs={'12': pr(files=('src/Export.tsx',))})
        db = self.db()
        db['baseline_head'] = HEAD2
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = self.db()['calls']
        baseline = [i for i, c in enumerate(calls) if c[0] == 'ui-baseline']
        merged = [i for i, c in enumerate(calls) if c[:3] == ['gh', 'pr', 'merge']]
        self.assertEqual(len(baseline), 1, done.stderr)
        self.assertEqual(calls[baseline[0]][1:], ['promote', '--repo', REPO, '--pr', '12'])
        self.assertEqual(len(merged), 1, done.stderr)
        self.assertLess(baseline[0], merged[0])                 # the baseline commit first, then the merge that carries it
        self.assertNotIn('--match-head-commit', calls[merged[0]])
        self.assertEqual(self.db()['merged_heads'], [HEAD2])     # the unpinned merge carried the baseline commit
        self.assertEqual(next(a for a in self.actions(done) if a['action'] == 'merge')['head'], HEAD2)

    def test_a_merge_ends_the_implementor_and_the_design_session(self):
        # 6 Dec 2026: merged and closed tasks kept ten sessions live; a child's design session is the tracker's and stays
        design = {**worker('grill', 'grill'), 'dispatch': 'ctx_dddddddddddd'}
        for body, stopped in (('Export the table as CSV.', ['ctx_dddddddddddd', 'ctx_000000000001']),
                              ('Export the table as CSV. Parent #20.', ['ctx_000000000001'])):
            with self.subTest(body=body):
                self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'], body=body,
                                       comments=[block([design, {**worker('build', 'build'), 'dispatch': 'ctx_000000000001'}],
                                                       {'pr': '12', 'review-page': '/tmp/page'})]), prs={'12': pr()})
                before = len(self.calls('orca', 'orchestration', 'worker-stop'))
                done = self.run_cli('tick')
                self.assertIn('merge', [a['action'] for a in self.actions(done)], done.stdout + done.stderr)
                got = [c[c.index('--dispatch') + 1] for c in self.calls('orca', 'orchestration', 'worker-stop')[before:]]
                self.assertEqual(sorted(got), sorted(stopped))

    def test_a_conflict_with_main_goes_to_the_implementor_once_and_files_no_fix(self):
        # carehub PR #1185, 6 Dec 2026: an approved PR that conflicted with main was filed as a factory fix issue
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})]), prs={'12': pr()})
        self.merge_fails('Not merged: main conflicts with b in src/schema.ts.')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = [a['action'] for a in self.actions(done)]
        self.assertIn('merge-conflict', acts)
        self.assertNotIn('fix-filed', acts + [a['action'] for a in self.actions(done)])
        sends = [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]
        self.assertEqual(len(sends), 1)
        self.assertIn('src/schema.ts', Path(sends[0][sends[0].index('--body-file') + 1]).read_text())
        self.assertEqual([i for i in self.db()['issues'] if 'fix' in [l['name'] for l in i.get('labels', [])]], [])
        self.run_cli('tick')
        self.assertEqual(len([c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]), 1)   # once per head
        self.assertIn('approved:merge', self.labels())          # the owner's Merge stands
        self.assertIn('step:build', self.labels())              # #622: back to build, so the new head is verified again
        task = ledger.parse_task(REPO, self.db()['issues'][0], steps.load_config(str(self.config)))
        self.assertIn('merge', task.approvals)
        self.assertEqual(task.returns, ())                      # no cap on conflict hand-backs (owner, 6 Dec 2026)
        sent = Path(sends[0][sends[0].index('--body-file') + 1]).read_text()
        self.assertIn('merge origin/main', sent)
        self.assertIn('--role build', sent)

    def test_a_conflict_with_no_implementor_starts_a_fresh_build_worker(self):
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([], {'pr': '12', 'review-page': '/tmp/page'})]), prs={'12': pr()})
        self.merge_fails('Not merged: main conflicts with b in src/schema.ts.')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = self.actions(done)
        self.assertEqual([a['action'] for a in acts][:2], ['merge-conflict', 'start-worker'], done.stderr)
        self.assertEqual(acts[1]['role'], 'build')
        moved = [c['body'] for c in self.db()['issues'][0]['comments'] if c['body'].startswith('dispatch: merge-gate -> build')]
        self.assertIn('src/schema.ts', moved[0])                # the fresh worker is briefed from the issue

    def test_the_conflict_fix_head_merges_on_the_owners_standing_merge(self):
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': self.built_page()})]), prs={'12': pr()})
        self.merge_fails('Not merged: main conflicts with b in src/schema.ts.')
        self.run_cli('tick')
        self.merge_fails(None)
        db = self.db()
        db['prs']['12'] = pr(head=HEAD2)
        self.state_file.write_text(json.dumps(db))
        self.critic_decided()
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('step:done', self.labels(), done.stdout)               # build -> verify -> merge-gate -> merged, no new owner page
        self.assertEqual(self.db()['merged_heads'][-1], HEAD2)

    def test_a_conflict_fix_of_a_verified_big_pr_runs_no_new_critic_however_often_main_moves(self):
        # sf#736, PR #669: each conflict-fix head got a fresh 20-40 minute critic, so main moved again under it (owner, 7 Dec 2026:
        # "the cap IS PER PR"; the warm worker merges main, tests, pushes, and the PR merges on the standing Merge)
        import subprocess
        patch = subprocess.run(['git', 'patch-id', '--stable'], input=DIFF, capture_output=True, text=True).stdout.split()[0]
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': self.built_page(), 'verified-patch': patch})]),
                  prs={'12': pr()})
        self.critic_decided(decision='big')
        self.merge_fails('Not merged: main conflicts with b in src/schema.ts.')
        self.run_cli('tick')
        for n, (head, diff) in enumerate([(HEAD2, OTHER), ('c' * 40, OTHER.replace('x = 3', 'x = 4'))], 1):
            self.assertIn('step:build', self.labels())
            db = self.db()
            db['prs']['12'] = pr(head=head, diff=diff)
            self.state_file.write_text(json.dumps(db))
            self.evidenced()
            done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
            self.assertEqual(done.returncode, 0, done.stderr)
            if n == 1:
                done = self.run_cli('tick')         # build -> verify -> merge-gate with no critic; the merge conflicts again, a second hand-back
                self.assertEqual([a['action'] for a in self.actions(done)], ['move', 'move', 'merge-conflict', 'resume-worker'], done.stdout)
                self.merge_fails(None)
        done = self.run_cli('tick')
        self.assertNotIn('resume-worker', [a['action'] for a in self.actions(done)], done.stdout)
        self.assertIn('step:done', self.labels(), done.stdout)
        self.assertEqual(self.db()['merged_heads'][-1], 'c' * 40)
        sends = [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]
        self.assertEqual(len(sends), 2)                         # the two conflict hand-backs, no critic request

    def test_a_send_back_after_a_conflict_fix_is_verified_again(self):
        import subprocess
        patch = subprocess.run(['git', 'patch-id', '--stable'], input=DIFF, capture_output=True, text=True).stdout.split()[0]
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': self.built_page(), 'verified-patch': patch})]),
                  prs={'12': pr()})
        self.critic_decided(decision='big')
        self.merge_fails('Not merged: main conflicts with b in src/schema.ts.')
        self.run_cli('tick')
        db = self.db()
        db['prs']['12'] = pr(head=HEAD2, diff=OTHER)
        self.state_file.write_text(json.dumps(db))
        self.evidenced()
        self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        self.merge_fails(None)
        db = self.db()
        issue_ = db['issues'][0]
        issue_['labels'] = [l for l in issue_['labels'] if l['name'] != 'approved:merge']   # the owner looks again before merging
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick')
        self.assertIn('step:merge-gate', self.labels())
        done = self.run_cli('review-answer', f'{REPO}#7', '--head', HEAD2, '--choice', 'send-back', '--note', 'rename the flag')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('step:build', self.labels())
        db = self.db()
        db['prs']['12'] = pr(head='d' * 40, diff=OTHER.replace('x = 3', 'x = 5'))
        self.state_file.write_text(json.dumps(db))
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_cli('tick')
        self.assertIn('resume-worker', [a['action'] for a in self.actions(done)], done.stdout)   # a real change gets its critic again
        self.assertIn('step:verify', self.labels())

    def test_a_conflict_fix_is_no_change_no_critic_no_evidence_no_page(self):
        # owner, 7 Dec 2026: "we treat merge conflict resolve as nothing changed at all, so we don't waste tokens on re-criticing"
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': self.built_page(), 'critic': 'big'})]),
                  prs={'12': pr()})
        self.merge_fails('Not merged: main conflicts with b in src/schema.ts.')
        self.run_cli('tick')
        self.merge_fails(None)
        db = self.db()
        db['prs']['12'] = pr(head=HEAD2, diff=OTHER)            # the merge of main changed the patch
        self.state_file.write_text(json.dumps(db))
        self.critic_decided('12', decision='big')                # a big PR: a changed patch would be criticked again
        sends = len(self.calls('orca', 'orchestration', 'send'))
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12')   # no evidence, no page, no critic-decide for HEAD2
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('step:done', self.labels(), done.stdout + done.stderr)
        self.assertEqual(self.db()['merged_heads'][-1], HEAD2)
        self.assertEqual(len(self.calls('orca', 'orchestration', 'send')), sends)   # nobody was told to critic or verify

    def test_the_same_head_conflicting_again_is_not_handed_back_twice(self):
        # critic, PR #641: a worker that reports done without a new head looped build -> merge-gate for ever
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': self.built_page()})]), prs={'12': pr()})
        self.merge_fails('Not merged: main conflicts with b in src/schema.ts.')
        self.run_cli('tick')
        self.critic_decided()
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_cli('tick')
        self.assertIn('merge-retry', [a['action'] for a in self.actions(done)], done.stdout)
        self.assertIn('step:merge-gate', self.labels())
        self.assertEqual(len([c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]), 1)

    def test_a_branch_policy_refusal_is_no_conflict_and_a_fresh_build_brief_carries_the_conflict(self):
        from dispatcher import merge, workers
        self.assertFalse(merge.conflict(merge.MergeError('gh pr merge 12: Pull request #12 is not mergeable: the base branch policy prohibits the merge.')))
        self.assertTrue(merge.conflict(merge.MergeError('gh pr merge 12: Pull request #12 is not mergeable: the merge commit cannot be cleanly created.')))
        task = ledger.parse_task(REPO, issue(step='build', labels=['approved:grill', 'approved:merge'], comments=[
            block([], {'pr': '12'}), {'body': f'dispatch: merge-gate -> build: {ledger.CONFLICT_NOTE}: Not merged: main conflicts with b in src/schema.ts.'}]),
            steps.load_config(str(self.config)))
        text = workers.brief(task, 'build', 'build')
        self.assertIn('src/schema.ts', text)
        self.assertIn('merge origin/main', text)

    def test_another_merge_failure_retries_and_the_third_asks_the_owner(self):
        self.seed(self.gate_issue(labels=('approved:grill', 'approved:merge')), prs={'12': pr()})
        self.merge_fails('gh: HTTP 502 Bad Gateway')
        for n in (1, 2):
            done = self.run_cli('tick')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual([a['action'] for a in self.actions(done)], ['merge-retry'], done.stderr)
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['merge-failed'], done.stderr)
        asks = [json.loads(f.read_text()) for f in (self.home / 'asks').glob('*.json')]
        self.assertEqual([a['kind'] for a in asks], ['merge-failed'])
        self.assertIn('502', asks[0]['context'])
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['wait'])
        self.assertEqual(len(self.calls('gh', 'pr', 'merge')), 3)            # no retry while the owner's page is open
        self.assertEqual([i for i in self.db()['issues'] if 'fix' in [l['name'] for l in i.get('labels', [])]], [])

    def test_the_merge_refuses_without_approval_whatever_the_caller(self):
        task = ledger.parse_task(REPO, self.gate_issue())
        with self.assertRaises(ledger.GateRefused):
            ledger.require_merge_allowed(task, docs_only=False)
        ledger.require_merge_allowed(task, docs_only=True)

    def test_a_vm_page_named_by_its_index_html_copies_its_folder(self):
        self.seed(self.gate_issue(artifacts={'review-page': '/home/azuraith/review-staging/app-pr-12/index.html', 'review-page-on': 'brother-vm'}),
                  prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['gate-open'], done.stderr)
        rsync = [c for c in self.calls('rsync') if c[1] == '-a']
        self.assertEqual(rsync[0][2], 'brother-vm:/home/azuraith/review-staging/app-pr-12/')

    def test_a_vm_review_page_is_rsynced_once_before_it_opens(self):
        self.seed(self.gate_issue(artifacts={'review-page': '/home/azuraith/review-staging/app-pr-12', 'review-page-on': 'brother-vm'}),
                  prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['gate-open'], done.stderr)
        rsync = [c for c in self.calls('rsync') if c[1] == '-a']      # the page copy; the tick's sync of rules is -ac (#578)
        mac = str(self.root / 'review-staging' / 'app-pr-12')
        self.assertEqual(rsync, [['rsync', '-a', 'brother-vm:/home/azuraith/review-staging/app-pr-12/', mac + '/']])
        self.assertIn(mac, self.actions(done)[0]['url'])
        self.run_cli('tick')
        self.assertEqual(len([c for c in self.calls('rsync') if c[1] == '-a']), 1)

    def test_worker_done_from_the_vm_records_the_page_and_its_machine(self):
        self.seed(issue(step='merge-gate', labels=['approved:grill'], comments=[block([worker('build', 'build')], {'pr': '12'})]),
                  prs={'12': pr()})
        self.critic_decided()
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--review-page', self.built_page(), '--machine', 'brother-vm')
        self.assertEqual(done.returncode, 0, done.stderr)
        arts = ledger.parse_block(self.db()['issues'][0]['comments'])[1]
        self.assertEqual((arts['review-page'], arts['review-page-on']), (self.built_page(), 'brother-vm'))

    def test_docs_only_pr_merges_with_gh_and_no_review_page_or_gate(self):
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([], {'pr': '12'})]),
                  prs={'12': pr(files=('docs/adr/0021.md', 'README.md', 'plans/x.txt'))})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['merge'], done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])   # never pinned to a head (owner, 7 Dec 2026)
        self.assertEqual(self.calls('ship'), [])
        self.assertEqual(self.calls('orca'), [])

    def test_a_pr_with_one_code_file_is_not_docs_only(self):
        self.assertTrue(prs.docs_only(['docs/a.txt', 'x.md', 'plans/p/q.json']))
        self.assertFalse(prs.docs_only(['docs/a.md', 'bin/dispatch']))
        self.assertFalse(prs.docs_only([]))


CHECK = 'Required checks'


def check(status, conclusion='', minutes_ago=1, name=CHECK):
    """One check run of the PR head as `gh pr view --json statusCheckRollup` gives it, queued `minutes_ago`."""
    from datetime import datetime, timedelta, timezone
    started = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime('%Y-%m-%dT%H:%M:%SZ')
    return {'__typename': 'CheckRun', 'name': name, 'status': status, 'conclusion': conclusion, 'startedAt': started,
            'completedAt': '0001-01-01T00:00:00Z', 'workflowName': 'PR checks'}


class RequiredCheckGate(Dispatch):
    """sf#805: the merge waits for the repo's required check on the PR head (carehub PR #1199 merged on 7 Dec 2026 with every check
    queued): running or briefly queued waits, failed goes back to build, queued 30 minutes or more is said once as CI down."""

    def setUp(self):
        super().setUp()
        import yaml
        data = yaml.safe_load(self.config.read_text())
        data['required_checks'] = {REPO: CHECK}
        self.config.write_text(yaml.safe_dump(data))

    gate_issue = MergeGate.gate_issue

    def approved(self, checks, **kw):
        self.seed(self.gate_issue(labels=('approved:grill', 'approved:merge')), prs={'12': {**pr(**kw), 'checks': checks}})

    def set_checks(self, checks):
        db = self.db()
        db['prs']['12']['checks'] = checks
        self.state_file.write_text(json.dumps(db))

    def test_an_approved_pr_with_its_checks_queued_merges_only_once_they_are_green(self):
        self.approved([check('QUEUED', name='Typecheck and changed tests'), check('QUEUED', name='Lint ratchet')])   # PR #1199
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        waits = [a for a in self.actions(done) if a['action'] == 'wait']
        self.assertTrue(waits and CHECK in waits[-1]['why'], self.actions(done))
        self.set_checks([check('IN_PROGRESS')])
        self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.set_checks([check('COMPLETED', 'SUCCESS')])
        done = self.run_cli('tick')
        self.assertIn('merge', [a['action'] for a in self.actions(done)], done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])   # sf#782: unpinned

    def test_a_failed_required_check_goes_back_to_build_and_the_fixed_head_needs_the_owners_merge_again(self):
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})]),
                  prs={'12': {**pr(), 'checks': [check('COMPLETED', 'FAILURE')]}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertIn('checks-failed', [a['action'] for a in self.actions(done)], self.actions(done))
        self.assertIn('step:build', self.labels())
        task = ledger.parse_task(REPO, self.db()['issues'][0], steps.load_config(str(self.config)))
        self.assertNotIn('merge', task.approvals)       # the fix is a new change: the owner sees it again
        sends = [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]
        self.assertEqual(len(sends), 1)
        told = Path(sends[0][sends[0].index('--body-file') + 1]).read_text()
        self.assertIn(CHECK, told)
        self.assertIn('failure', told)

    def test_a_failed_check_before_the_owners_merge_goes_back_before_his_page_opens(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'checks': [check('COMPLETED', 'FAILURE')]}})
        done = self.run_cli('tick')
        acts = [a['action'] for a in self.actions(done)]
        self.assertIn('checks-failed', acts)
        self.assertNotIn('gate-open', acts)
        self.assertIn('step:build', self.labels())

    def test_a_running_check_still_opens_the_page(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'checks': [check('IN_PROGRESS')]}})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['gate-open'], done.stderr)

    def test_a_queue_of_thirty_minutes_is_said_once_as_ci_down_and_the_merge_keeps_waiting(self):
        self.approved([check('QUEUED', minutes_ago=31, name='Typecheck and changed tests')])
        for _ in range(3):
            done = self.run_cli('tick')
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        arts = ledger.parse_block(self.db()['issues'][0]['comments'])[1]
        self.assertIn(f'ci-down-{HEAD1[:12]}', arts)    # the CI fallback (sf#787) picks the task up from this
        self.assertEqual([a['action'] for a in self.actions(done)], ['wait'])
        self.set_checks([check('COMPLETED', 'SUCCESS')])
        done = self.run_cli('tick')
        self.assertIn('merge', [a['action'] for a in self.actions(done)], done.stderr)

    def test_ci_down_is_said_on_the_first_tick_only(self):
        self.approved([check('QUEUED', minutes_ago=45)])
        said = []
        for _ in range(2):
            said += [a['action'] for a in self.actions(self.run_cli('tick'))]
        self.assertEqual(said.count('ci-down'), 1, said)

    def test_a_docs_only_pr_waits_for_the_check_too(self):
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([], {'pr': '12'})]),
                  prs={'12': {**pr(files=('docs/adr/0021.md',)), 'checks': [check('QUEUED')]}})
        self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.set_checks([check('COMPLETED', 'SUCCESS')])
        self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])


class OneTaskRaises(Dispatch):
    def test_a_raise_in_one_task_is_filed_and_the_next_task_still_ticks(self):
        # #622: one task's unexpected raise stopped the tick for every task after it
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader('dispatch_bin_622', str(ROOT / 'bin' / 'dispatch'))
        spec = importlib.util.spec_from_loader('dispatch_bin_622', loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        cfg = mod.steps.load_config(str(self.config))
        self.seed(issue(number=7, step='grill'), issue(number=8, step='grill'))
        seen = []

        def tick_task(task, *a, **kw):
            seen.append(task.number)
            if task.number == 7:
                raise KeyError('review-page')
            return 0
        mod.tick_task = tick_task
        old = {k: os.environ.get(k) for k in ('FAKE_STATE', 'PATH', 'GOD_STATE_DIR')}
        os.environ.update(FAKE_STATE=str(self.state_file), PATH=f'{self.bin}:{os.environ["PATH"]}', GOD_STATE_DIR=str(self.root / 'godstate'))
        try:
            code = mod.tick(cfg, self.home)
            mod.tick(cfg, self.home)        # a tick error is transient once: the second raise files it
            mod.tick(cfg, self.home)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(code, 1)
        self.assertEqual(seen[:2], [7, 8])
        fixes = [i for i in self.db()['issues'] if 'Fix: a dispatcher tick raised' in i.get('title', '')]
        self.assertEqual(len(fixes), 1, [i.get('title') for i in self.db()['issues']])
        self.assertIn('KeyError', fixes[0]['body'])


if __name__ == '__main__':
    unittest.main()


class Rework(Dispatch):
    """#537: a step reached again after Send back (or a failed verify) is sent to its worker again."""
    def moved(self, step, to, ref):
        self.seed(issue(step=step, labels=['approved:grill'], comments=[block([ref], {'pr': '12', 'review-page': '/tmp/page'})]),
                  prs={'12': pr()})
        os.environ.update(PATH=f'{self.bin}:{os.environ["PATH"]}', FAKE_STATE=str(self.state_file))
        task = ledger.parse_task(REPO, self.db()['issues'][0])
        return ledger.move(task, to, 'sent back', steps.load_config(self.config))

    def test_send_back_to_build_forgets_that_build_was_sent(self):
        ref = {**worker('build', 'build', done=True), 'sent': ['build', 'verify'], 'finished': ['build']}
        task = self.moved('merge-gate', 'build', ref)
        w = task.workers[0]
        self.assertEqual((w.sent, w.finished, w.done), (('verify',), (), False))
        saved = json.loads(self.db()['issues'][0]['comments'][-2]['body'].split('```json\n')[1].split('\n```')[0])
        self.assertEqual(saved['workers'][0]['sent'], ['verify'])
        self.assertIsInstance(steps.next_action(task, steps.load_config(self.config)), steps.ResumeWorker)

    def test_a_forward_move_keeps_what_was_sent(self):
        ref = {**worker('verifier', 'verify', done=True), 'sent': ['verify']}
        task = self.moved('verify', 'merge-gate', ref)
        self.assertEqual(task.workers[0].sent, ('verify',))
