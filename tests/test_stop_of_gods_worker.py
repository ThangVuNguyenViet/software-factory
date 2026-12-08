"""sf#877 (ADR 0044, docs/stop-of-gods-worker-design.md): a stop of a worker no dispatcher task owns (GOD's own worker) is asked once
like any worker, a second silent stop goes to GOD's chat, never to a factory fix issue; and a Waiting note counts whether it came as
mail or is read from the worker's progress note in Orca. Driven through bin/dispatch event with the fake gh and orca of
test_dispatch_tracer, on the real 8 Dec 2026 stop report of ctx_f12c60bf0848."""
import json
import os
import sys
import time
import unittest
from datetime import datetime, timezone
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import test_dispatch_fixes as fixtests, test_dispatch_frontdesk as desk  # noqa: E402  (modules: their TestCases run once)
from tests.test_dispatch_tracer import Dispatch  # noqa: E402

GODS = 'ctx_f12c60bf0848'
REAL = '''──── From: STRUCTWORKER_BE92A5E6-8FEB-4387-B8B5-0E130F548BD6 (structworker_be92a5e6-8feb-4387-b8b5-0e130f548bd6) [HIGH] (escalation) ────
Subject: Worker stopped without reporting
Worker structworker_be92a5e6-8feb-4387-b8b5-0e130f548bd6 ended its turn without sending worker_done for task "Goal: get the open PRs in Braise-Lab/carehub and ThangVuNguyenViet/software-f..." (task_de57dfc27e4a).
The Dispatch is still open. Answer it with your Orca CLI's `orchestration send --to dispatch:ctx_f12c60bf0848 --subject "<topic>" --body "<guidance>"`, retry it, or stop the worker.
If it is idle on purpose, leave it: its later idle turns are not reported until you write to it.
Last output:
Waiting on the background check runs (bg2 carehub, bg3 sf#876).
Full output: orchestration worker-read --dispatch ctx_f12c60bf0848
[Payload: {"taskId":"task_de57dfc27e4a","dispatchId":"ctx_f12c60bf0848","handle":"structworker_be92a5e6-8feb-4387-b8b5-0e130f548bd6","stopReason":"finished"}]
[Reply: orca orchestration reply --id msg_rest_889ac7dbf8dbf0257811746e --body "..."]
────────────────────────────────────────────────────────────
'''


class StopOfGodsWorker(Dispatch):
    # the fix tests' harness, without inheriting (and running again) their tests
    run_stdin, started, fixes = desk.FrontDesk.run_stdin, desk.FrontDesk.started, fixtests.Fixes.fixes

    def asks_to(self, ctx):
        return [c for c in self.calls('orca', 'orchestration', 'send') if f'dispatch:{ctx}' in c]

    def test_a_stop_of_a_worker_no_task_owns_is_asked_once_and_files_no_issue(self):
        self.started()
        done = self.run_stdin(REAL)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.fixes(), [], 'a stop of GOD\'s own worker filed a factory fix issue')
        self.assertEqual(len(self.asks_to(GODS)), 1)
        self.assertTrue(self.actions(done)[-1].get('asked'), done.stdout)

    def test_a_second_silent_stop_after_the_ask_goes_to_gods_chat_not_a_fix_issue(self):
        self.started()
        self.run_stdin(REAL)
        done = self.run_stdin(REAL)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.fixes(), [])
        self.assertFalse(self.actions(done)[-1]['handled'], done.stdout)     # the router hands the mail to GOD's chat
        self.assertEqual(len(self.asks_to(GODS)), 1)                         # asked once only

    def test_the_loops_mail_path_asks_a_worker_no_task_owns_once_and_never_files_it(self):
        from dispatcher import askrelay, steps
        self.started()
        filed = []
        stop = {'id': 'm1', 'type': 'escalation', 'subject': 'Worker stopped without reporting', 'body': REAL,
                'payload': {'dispatchId': GODS, 'stopReason': 'finished'}}
        env = {'FAKE_STATE': str(self.state_file), 'FAKE_CALLER': 'chat-1', 'PATH': f'{self.bin}:{os.environ["PATH"]}'}
        with mock.patch.dict(os.environ, env):
            for _ in range(2):
                askrelay.relay(steps.load_config(str(self.config)), self.home, mail=[stop],
                               on_escalation=lambda task, ref, text: filed.append(text))
        self.assertEqual(len(self.asks_to(GODS)), 1)
        self.assertEqual(filed, [], 'the loop handed a stop of GOD\'s worker to the fix path')

    def progress(self, ctx, note, minutes_ago):
        """The worker's progress note as Orca keeps it on this Mac (worker-show: progress, progressUpdatedAt), never mailed."""
        db = self.db()
        at = datetime.fromtimestamp(time.time() - minutes_ago * 60, timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        db['orca']['workers'].setdefault(ctx, {'dispatchId': ctx, 'runId': 'run_2546ab3e7fc5', 'liveness': 'live'}).update(progress=note, progressUpdatedAt=at)
        self.state_file.write_text(json.dumps(db))

    def test_a_waiting_progress_note_in_orca_makes_a_stop_no_news_for_6_hours(self):
        self.started()
        self.progress(fixtests.CTX, 'Waiting: the full suite', 10)
        done = self.run_stdin(fixtests.mail('escalation', fixtests.CTX, fixtests.NO_DONE))
        self.assertTrue(self.actions(done)[-1].get('dropped'), done.stdout)
        self.assertEqual(self.asks_to(fixtests.CTX), [])
        self.assertEqual(self.fixes(), [])
        self.progress(GODS, 'Waiting: the full suite', 7 * 60)
        done = self.run_stdin(REAL)
        self.assertTrue(self.actions(done)[-1].get('asked'), done.stdout)
        self.assertEqual(len(self.asks_to(GODS)), 1)


if __name__ == '__main__':
    unittest.main()
