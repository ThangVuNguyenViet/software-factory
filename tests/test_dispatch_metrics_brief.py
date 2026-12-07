"""Metric work gets the metrics-invariants checklist in its build brief (sf#628, retro of recsys#18 PR #22): code decides from
the issue's title and body; only the implementor's brief carries it, once."""

import os
import sys
import tempfile
import unittest
import unittest.mock
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import ledger, workers  # noqa: E402
from test_dispatch_tracer import REPO, issue  # noqa: E402

# Braise-Lab/recsys#18, copied 7 Dec 2026: every critic Must-Fix on its PR #22 was a measurement invariant.
RECSYS_18 = ('Decision log and holdouts for every capability that chooses',
             'Decision log and holdouts for every capability that chooses what to show.\n\nDecisions 159, 167.\n'
             '- Every choosing call (ranked list, search result order, later a next action) logs what was shown, with its '
             'propensity where the choice is random, and the outcome when it arrives (order, click, reply), keyed so a product '
             'can report it back.\n- A holdout per capability per business, sized and kept by recsys; the existing `ab-uplift`, '
             '`replay` and `arm-results` are reused, not rewritten.\n- An `outcome_report(capability, period)` tool: what it '
             'changed, against the holdout, with the interval, in words an agent can quote.\nDone when: CareHub\'s product search '
             '(R2) logs shown and outcome, and the report gives an uplift with its interval on replayed data.\n')
# ThangVuNguyenViet/software-factory#838 (a review-page screen) and #839 (dispatcher plumbing), copied 7 Dec 2026.
UI_ONLY = ('Review page Screens: a per-repo screen atlas (flow graph whose nodes are real screen image',
           'Review page Screens: a per-repo screen atlas (flow graph whose nodes are real screen images, updated incrementally on '
           'merge), shown whenever the PR changes what users see (pictures differ, not just UI files), for every product repo\n\n'
           'From: coordinator-run_1dd6b5f34915.\n\nAttached on MacBook-Pro.local:\n- '
           '`/Users/vietthangvunguyen/tmp/screen-atlas/notes.md`\n\n\nRoute: route_by_session.\n\nFiled with `dispatch '
           'file-change`; the dispatcher starts it with a design session.')
PLUMBING = ("subprocess.run(['orca', ...]) has no timeout and no FileNotFoundError handling (P2)",
            "Should-Fix P2 from the independent critic on PR #810 (head 768f2640) of ThangVuNguyenViet/software-factory#797, "
            "filed by the dispatcher after the merge.\n\nWhere: `dispatcher/plugintest.py:34`\n\nsubprocess.run(['orca', ...]) has "
            "no timeout and no FileNotFoundError handling. The outer sh() timeout (300 s) kills only the python wrapper, which can "
            "leave the `orca plugin test` child (and its node tests, e.g. the spawned watch-cli) running; with no orca on PATH the "
            "traceback ('FileNotFoundError ... [Errno 2]') does not match RUNNER_MISSING ('could not run: [Errno 2]'), so the slice "
            "is reported as a failure at head instead of 'not checked'. Catch OSError and print '<orca> could not run: ...', and "
            "pass a timeout below sh()'s.\n\nFrom: ThangVuNguyenViet/software-factory#797.\n")


class MetricsBrief(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {'GOD_STATE_DIR': tmp.name})   # this machine's agy probe must not leak in
        env.start()
        self.addCleanup(env.stop)

    def task(self, text, step='build', sent=()):
        title, body = text
        t = ledger.parse_task(REPO, issue(step=step, labels=['approved:grill'], title=title, body=body))
        if sent:
            t = replace(t, workers=(ledger.WorkerRef('ctx_abc123def456', 'run_0123456789ab', 'local', 'grill', 'build', sent=sent),))
        return t

    def test_recsys_18_is_metric_work_and_a_ui_and_a_plumbing_issue_are_not(self):
        self.assertTrue(workers.is_metric_work(self.task(RECSYS_18)))
        self.assertFalse(workers.is_metric_work(self.task(UI_ONLY)))
        self.assertFalse(workers.is_metric_work(self.task(PLUMBING)))

    def test_the_build_brief_carries_the_checklist_only_for_metric_work(self):
        self.assertEqual(workers.brief(self.task(RECSYS_18), 'build', 'build').count(workers.METRICS_BRIEF), 1)
        self.assertEqual(workers.brief(self.task(RECSYS_18), 'build', 'build', cold=True).count(workers.METRICS_BRIEF), 1)
        for text in (UI_ONLY, PLUMBING):
            self.assertNotIn(workers.METRICS_BRIEF, workers.brief(self.task(text), 'build', 'build'))

    def test_no_other_role_carries_it(self):
        task = self.task(RECSYS_18)
        for role, step in (('grill', 'grill'), ('prototype', 'prototype'), ('verifier', 'verify'), ('retro', 'retro')):
            self.assertNotIn(workers.METRICS_BRIEF, workers.brief(task, role, step), role)

    def test_a_warm_build_message_carries_it_once_and_not_again_once_build_was_sent(self):
        self.assertEqual(workers.message(self.task(RECSYS_18, sent=('grill',)), 'build', 'build').count(workers.METRICS_BRIEF), 1)
        self.assertNotIn(workers.METRICS_BRIEF, workers.message(self.task(RECSYS_18, sent=('grill', 'build')), 'build', 'build'))
        self.assertNotIn(workers.METRICS_BRIEF, workers.message(self.task(UI_ONLY, sent=('grill',)), 'build', 'build'))


if __name__ == '__main__':
    unittest.main()
