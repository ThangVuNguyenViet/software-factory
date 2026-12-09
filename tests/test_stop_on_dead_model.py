"""9 Dec 2026 (route_3028c52fc9): two chat workers started on claude-code/claude-sonnet-5-5, a model Pi no longer had, failed every
message. Each stop report was asked "your turn ended without worker_done", each ask opened one more dispatch on the same chat (Orca's
reused_terminal), that dispatch failed the same way and its stop report looked like a first stop: 110 asks in an hour. A worker whose
model refuses every message is never asked, and a chat already asked is not asked again on its next dispatch. Driven through
bin/dispatch event with the fake orca of test_dispatch_tracer, on the real stop reports of structworker_109d060b."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.test_stop_of_gods_worker import StopOfGodsWorker  # noqa: E402
from tests.test_dispatch_tracer import Dispatch  # noqa: E402
from dispatcher import askrelay, fixes  # noqa: E402

CHAT = 'structworker_109d060b-e583-4205-be52-805a8149c907'


def refused(ctx, task):
    return f'''──── From: STRUCTWORKER_109D060B-E583-4205-BE52-805A8149C907 ({CHAT}) [HIGH] (escalation) ────
Subject: Worker stopped on an error without reporting
Worker {CHAT} hit an error while running task "Your turn ended without worker_done" ({task}).
Error: Pi didn't accept this message: Model not found: claude-code/claude-sonnet-5-5.
The Dispatch is still open. Answer it with your Orca CLI's `orchestration send --to dispatch:{ctx} --subject "<topic>" --body "<guidance>"`, retry it, or stop the worker.
Full output: orchestration worker-read --dispatch {ctx}
[Payload: {{"taskId":"{task}","dispatchId":"{ctx}","handle":"{CHAT}","sessionId":"5d743cbc-9611-48c3-85f2-db525bd1c7bd","agent":"pi","turnOutcome":"failure","failureKind":"providerRejected","error":"Pi didn't accept this message: Model not found: claude-code/claude-sonnet-5-5."}}]
────────────────────────────────────────────────────────────
'''


def silent(ctx, task):
    return f'''──── From: STRUCTWORKER_109D060B-E583-4205-BE52-805A8149C907 ({CHAT}) [HIGH] (escalation) ────
Subject: Worker stopped without reporting
Worker {CHAT} ended its turn without sending worker_done for task "Your turn ended without worker_done" ({task}).
The Dispatch is still open. Answer it with your Orca CLI's `orchestration send --to dispatch:{ctx} --subject "<topic>" --body "<guidance>"`, retry it, or stop the worker.
Full output: orchestration worker-read --dispatch {ctx}
[Payload: {{"taskId":"{task}","dispatchId":"{ctx}","handle":"{CHAT}","stopReason":"finished"}}]
────────────────────────────────────────────────────────────
'''


class DeadModel(Dispatch):
    run_stdin, started, fixes, asks_to = StopOfGodsWorker.run_stdin, StopOfGodsWorker.started, StopOfGodsWorker.fixes, \
        StopOfGodsWorker.asks_to

    def test_a_worker_whose_model_refuses_every_message_is_never_asked_and_goes_to_gods_chat(self):
        self.started()
        for ctx, task in (('ctx_fac73238a795', 'task_4d0cc208da2b'), ('ctx_e602abc29b68', 'task_e602abc29b68')):
            done = self.run_stdin(refused(ctx, task))
            self.assertEqual(done.returncode, 0, done.stderr)
            line = self.actions(done)[-1]
            self.assertFalse(line['handled'], line)
            self.assertIn('Model not found', line['why'])
            self.assertEqual(self.asks_to(ctx), [], 'a worker on a dead model was asked, which opens one more failing dispatch')
        self.assertEqual(self.fixes(), [])

    def test_a_chat_asked_once_is_not_asked_again_on_the_next_dispatch_orca_opened_for_the_ask(self):
        self.started()
        first = self.actions(self.run_stdin(silent('ctx_aaaaaaaaaaaa', 'task_aaaaaaaaaaaa')))[-1]
        self.assertTrue(first.get('asked'), first)
        again = self.actions(self.run_stdin(silent('ctx_bbbbbbbbbbbb', 'task_bbbbbbbbbbbb')))[-1]
        self.assertFalse(again['handled'], again)          # silent again after the ask: GOD's chat, not a second ask
        self.assertEqual(self.asks_to('ctx_bbbbbbbbbbbb'), [])
        self.assertEqual(len(self.asks_to('ctx_aaaaaaaaaaaa')), 1)


class Classify(Dispatch):
    def test_the_refusals_pi_gives_for_a_model_it_cannot_run_are_one_kind_and_not_a_silent_stop(self):
        for text in ("Error: Pi didn't accept this message: Model not found: claude-code/claude-sonnet-5-5.",
                     'Error: No API key found for claude-code.',
                     'The dispatch preamble was not delivered (providerRejected): something'):
            self.assertEqual(fixes.classify(text).kind, 'model', text)
        self.assertEqual(askrelay.stop_verdict(self.home, 'ctx_1192ef574968', refused('ctx_1192ef574968', 'task_acf1a73802ee')), 'other')
        self.assertEqual(fixes.classify('Worker x ended its turn without sending worker_done').kind, 'no-worker-done')
