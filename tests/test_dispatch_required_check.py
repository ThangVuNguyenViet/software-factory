"""sf#878 (ADR 0044): the merge gate reads the repo's required check on the PR head before any merge, through bin/dispatch with the fake gh
of test_dispatch_tracer answering the head's status rollup and GitHub's jobs API. carehub PR #1199 merged on 7 Dec 2026 with every check
queued; carehub #1241 and #1192 had their jobs cancelled after a day queued while the summing check said FAILURE. The rules are the design
doc's (docs/merge-gate-required-check-design.md) and the owner's answers of 8 Dec 2026 (Q1 A, Q2 A, Q5 B, Q6 B, Q7 B)."""

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import askpage, ledger, steps  # noqa: E402
from test_dispatch_merge import HEAD1, HEAD2, OTHER, block, issue, pr, worker  # noqa: E402
from test_dispatch_tick_now import load_dispatch  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

CHECK = 'Required checks'
FIXTURES = ROOT / 'tests' / 'fixtures' / 'required-check'


def check(status, conclusion='', minutes_ago=1, name=CHECK, job=900):
    """One check run of the PR head as `gh pr view --json statusCheckRollup` gives it, queued `minutes_ago`."""
    started = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime('%Y-%m-%dT%H:%M:%SZ')
    return {'__typename': 'CheckRun', 'name': name, 'status': status, 'conclusion': conclusion, 'startedAt': started,
            'completedAt': started if status == 'COMPLETED' else '0001-01-01T00:00:00Z', 'workflowName': 'PR checks',
            'detailsUrl': f'https://github.com/{REPO}/actions/runs/4775/job/{job}'}


def outage():
    """carehub #1241's real rollup on 8 Dec 2026, named for this repo: three jobs CANCELLED after a day queued, the summing check FAILURE."""
    rollup = json.loads((FIXTURES / 'carehub-1241.json').read_text())['statusCheckRollup']
    for c in rollup:
        c['name'] = CHECK if c['name'] == 'CareHub required checks' else c['name']
    return rollup


class RequiredCheckGate(Dispatch):
    def setUp(self):
        super().setUp()
        import yaml
        data = yaml.safe_load(self.config.read_text())
        data['required_checks'] = {REPO: CHECK}
        self.config.write_text(yaml.safe_dump(data))

    def gate_issue(self, labels=('approved:grill',), workers=()):
        return issue(step='merge-gate', labels=list(labels), comments=[block(list(workers), {'pr': '12', 'review-page': '/tmp/page'})])

    def approved(self, checks, files=('a.py',), labels=('approved:grill', 'approved:merge')):
        self.seed(self.gate_issue(labels=labels, workers=[worker('build', 'build')]), prs={'12': {**pr(files=files), 'checks': checks}})

    def set_db(self, **fields):
        db = self.db()
        db.update(fields)
        self.state_file.write_text(json.dumps(db))

    def set_checks(self, checks):
        db = self.db()
        db['prs']['12']['checks'] = checks
        self.state_file.write_text(json.dumps(db))

    def merges(self):
        return self.calls('gh', 'pr', 'merge')

    def acts(self, done):
        self.assertEqual(done.returncode, 0, done.stderr)
        return [a['action'] for a in self.actions(done)]

    def artifacts(self):
        return ledger.parse_block(self.db()['issues'][0]['comments'])[1]

    def asks(self):
        return [a for a in askpage.open_asks(self.home) if a.get('kind') == 'ci-unchecked']

    def test_an_approved_pr_with_its_checks_queued_merges_only_once_they_are_green(self):
        self.approved([check('QUEUED', name='Typecheck and changed tests'), check('QUEUED', name='Lint ratchet')])   # PR #1199
        done = self.run_cli('tick')
        self.assertEqual(self.merges(), [])
        waits = [a for a in self.actions(done) if a['action'] == 'wait']
        self.assertTrue(waits and CHECK in waits[-1]['why'], self.actions(done))
        self.set_checks([check('IN_PROGRESS')])
        self.acts(self.run_cli('tick'))
        self.assertEqual(self.merges(), [])
        self.set_checks([check('COMPLETED', 'SUCCESS')])
        self.assertIn('merge', self.acts(self.run_cli('tick')))
        self.assertEqual(self.merges(), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])   # sf#782: unpinned

    def test_a_failed_check_goes_back_to_build_and_the_fixed_head_merges_once_green_with_the_owners_merge_kept(self):
        self.approved([check('COMPLETED', 'FAILURE', name='Lint ratchet', job=905), check('COMPLETED', 'FAILURE')])
        self.assertIn('checks-failed', self.acts(self.run_cli('tick')))
        self.assertEqual(self.merges(), [])
        self.assertIn('step:build', self.labels())
        task = ledger.parse_task(REPO, self.db()['issues'][0], steps.load_config(str(self.config)))
        self.assertIn('merge', task.approvals)          # owner, 8 Dec 2026 (Q6 B): his Merge stands through the fix
        sends = [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]
        self.assertEqual(len(sends), 1)
        told = Path(sends[0][sends[0].index('--body-file') + 1]).read_text()
        self.assertIn('Lint ratchet', told)                                         # the job that failed
        self.assertIn(f'https://github.com/{REPO}/actions/runs/4775/job/905', told)  # and its log
        self.assertIn('rerun', told)                                                # a flake is rerun, never handed to the owner
        # the worker fixes the cause and pushes; the new head's check passes and it merges on the standing Merge, with no new page
        db = self.db()
        db['prs']['12'].update(head=HEAD2, diff=OTHER, checks=[check('COMPLETED', 'SUCCESS')])
        self.state_file.write_text(json.dumps(db))
        self.critic_decided()
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = self.acts(self.run_cli('tick'))
        self.assertIn('merge', acts)
        self.assertNotIn('gate-open', acts)
        self.assertEqual(self.db()['merged_heads'], [HEAD2])

    def test_a_failed_check_before_the_owners_merge_goes_back_before_his_page_opens(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'checks': [check('COMPLETED', 'FAILURE')]}})
        acts = self.acts(self.run_cli('tick'))
        self.assertIn('checks-failed', acts)
        self.assertNotIn('gate-open', acts)
        self.assertIn('step:build', self.labels())

    def test_a_running_check_still_opens_the_page(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'checks': [check('IN_PROGRESS')]}})
        self.assertEqual(self.acts(self.run_cli('tick')), ['gate-open'])

    def test_a_queue_of_thirty_minutes_is_said_once_as_ci_down_and_the_merge_keeps_waiting(self):
        self.approved([check('QUEUED', minutes_ago=31, name='Typecheck and changed tests')])
        said = []
        for _ in range(3):
            said += self.acts(self.run_cli('tick'))
        self.assertEqual(self.merges(), [])
        self.assertEqual(said.count('ci-down'), 1, said)
        self.assertIn(f'ci-down-{HEAD1[:12]}', self.artifacts())    # the CI fallback (sf#787) picks the task up from this
        self.set_checks([check('COMPLETED', 'SUCCESS')])
        self.assertIn('merge', self.acts(self.run_cli('tick')))

    def test_jobs_cancelled_without_running_say_ci_down_and_move_nothing_to_build(self):
        # owner, 8 Dec 2026 (Q1 A): carehub #1241's rollup is CI down, not a failed check; the jobs API shows no step started
        self.approved(outage())
        self.set_db(job_steps={'147222058413': 3})
        said = []
        for _ in range(2):
            said += self.acts(self.run_cli('tick'))
        self.assertEqual(said.count('ci-down'), 1, said)
        self.assertNotIn('checks-failed', said)
        self.assertIn('step:merge-gate', self.labels())
        self.assertEqual(self.merges(), [])
        self.assertEqual(self.calls('orca', 'orchestration', 'send'), [])

    def test_a_cancelled_job_that_ran_a_step_is_a_failed_check(self):
        rollup = outage()
        self.approved(rollup)
        self.set_db(job_steps={'146410046240': 5})       # Lint ratchet started a step before it was cancelled
        self.assertIn('checks-failed', self.acts(self.run_cli('tick')))
        self.assertIn('step:build', self.labels())

    def test_ci_down_for_four_hours_on_an_approved_pr_opens_one_ask_page(self):
        # owner, 8 Dec 2026 (Q5 B): "after 4 hours of CI down, a one-question page asks you whether to merge without the check"
        self.approved([check('QUEUED', minutes_ago=3 * 60)])       # down since 2.5 hours: no page yet
        self.acts(self.run_cli('tick'))
        self.assertEqual(self.asks(), [])
        self.set_checks([check('QUEUED', minutes_ago=5 * 60)])     # down since 4.5 hours
        for _ in range(2):
            self.acts(self.run_cli('tick'))
        asks = self.asks()
        self.assertEqual(len(asks), 1, asks)
        self.assertEqual([o['label'] for o in asks[0]['options']], ['Keep waiting', 'Merge without the check'])
        self.assertIn(CHECK, asks[0]['context'])
        self.assertEqual(self.merges(), [])

    def test_no_ask_page_before_the_owners_merge(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'checks': [check('QUEUED', minutes_ago=5 * 60)]}})
        self.acts(self.run_cli('tick'))
        self.assertEqual(self.asks(), [])

    def one_ask(self):
        asks = self.asks()
        self.assertEqual(len(asks), 1, asks)
        return asks[0]

    def answer(self, ask, label):
        mod = load_dispatch()
        cfg = mod.steps.load_config(str(self.config))
        env = {'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file), 'GOD_STATE_DIR': str(self.root / 'godstate')}
        with mock.patch.dict(os.environ, env):
            got = mod.answer_ask(cfg, self.home, ask['id'], label, '')
        self.assertTrue(got.get('ok'), got)

    def test_his_merge_without_the_check_merges_that_head_and_a_new_head_reads_its_check_again(self):
        self.approved([check('QUEUED', minutes_ago=5 * 60)])
        self.acts(self.run_cli('tick'))
        self.answer(self.one_ask(), 'Merge without the check')
        self.assertEqual(self.artifacts().get(f'ci-unchecked-{HEAD1[:12]}'), 'Merge without the check')
        self.assertIn('merge', self.acts(self.run_cli('tick')))
        self.assertEqual(self.db()['merged_heads'], [HEAD1])

    def test_his_answer_on_one_head_never_carries_to_a_new_head(self):
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'], comments=[block([worker('build', 'build')], {
            'pr': '12', 'review-page': '/tmp/page', f'ci-unchecked-{HEAD1[:12]}': 'Merge without the check'})]),
            prs={'12': {**pr(head=HEAD2), 'checks': [check('QUEUED', minutes_ago=5 * 60)]}})
        self.acts(self.run_cli('tick'))
        self.assertEqual(self.merges(), [])
        self.assertEqual(len(self.asks()), 1)        # the new head gets its own question

    def test_keep_waiting_asks_no_more_for_that_head(self):
        self.approved([check('QUEUED', minutes_ago=5 * 60)])
        self.acts(self.run_cli('tick'))
        self.answer(self.one_ask(), 'Keep waiting')
        for _ in range(2):
            self.acts(self.run_cli('tick'))
        self.assertEqual(self.asks(), [])
        self.assertEqual(self.merges(), [])

    def test_a_ui_prs_merge_pushes_the_baseline_commit_and_the_merge_waits_for_that_heads_check(self):
        # owner, 8 Dec 2026 (Q2 A): the baseline commit waits for its own check
        self.approved([check('COMPLETED', 'SUCCESS')], files=('src/Export.tsx',),
                      labels=('approved:grill', 'approved:prototype', 'approved:merge'))
        self.set_db(baseline_head=HEAD2, checks_on_new_head=[check('QUEUED')])
        self.acts(self.run_cli('tick'))
        self.assertEqual(len(self.calls('ui-baseline')), 1)
        self.assertEqual(self.merges(), [])
        self.acts(self.run_cli('tick'))
        self.assertEqual(self.merges(), [])
        self.set_checks([check('COMPLETED', 'SUCCESS')])
        self.assertIn('merge', self.acts(self.run_cli('tick')))
        self.assertEqual(len(self.calls('ui-baseline')), 1)             # once per approved head
        self.assertEqual(self.db()['merged_heads'], [HEAD2])

    def test_a_docs_only_pr_merges_without_reading_the_check(self):
        # owner, 8 Dec 2026 (Q7 B): "docs-only PRs merge without reading the check"
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([], {'pr': '12'})]),
                  prs={'12': {**pr(files=('docs/adr/0021.md',)), 'checks': [check('QUEUED')]}})
        self.acts(self.run_cli('tick'))
        self.assertEqual(self.merges(), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])


if __name__ == '__main__':
    unittest.main()
