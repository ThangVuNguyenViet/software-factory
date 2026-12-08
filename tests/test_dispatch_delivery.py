"""sf#656 (folds sf#655): a worker that waits on its test run is not a stopped worker. One Orca delivery carries several mails; the
dispatcher reads each, in order, so a Waiting note behind another mail is kept. Driven through `bin/dispatch event` (the router's entry)
with fake gh and orca, on the real 6 Dec 2026 mail shapes."""
import json
import os
import sys
import time
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import test_dispatch_frontdesk as frontdesk_tests  # noqa: E402  (a module: its test classes are not run again here)
from tests.test_dispatch_tracer import REPO, Dispatch, issue, worker_block  # noqa: E402

CTX = 'ctx_abc123def456'        # the worker `started` starts

SEP = '─' * 60
NOTE = ('\n[Agent mail. Status never wakes: put where your work stands on your item (bot) or task (worker), and read theirs there.]\n')


def box(sender, kind, subject, body, payload, high=False):
    return (f'──── From: {sender.upper()} ({sender}){" [HIGH]" if high else ""} ({kind}) ────\nSubject: {subject}\n{body}\n'
            f'[Payload: {payload}]\n{SEP}\n\n')


OTHER_DONE = box('structworker_37c4', 'worker_done', 'paino#165 grill: spec approved', 'Done.',
                 '{"taskId":"task_e5f","dispatchId":"ctx_01201e858f63","outcome":"succeeded"}')
WAITING = box('structworker_db9e', 'status', 'Waiting: full test suite', 'When it ends I build the review page.',
              '{"taskId":"task_644","dispatchId":"%s"}' % CTX)
STOP = box('structworker_db9e', 'escalation', 'Worker stopped without reporting',
           'Worker structworker_db9e ended its turn without sending worker_done for task "x" (task_644).\nThe Dispatch is still open. '
           f'Answer it with `orchestration send --to dispatch:{CTX} --subject "t" --body "g"`.\nLast output:\n'
           f"I'll wait for the test suite to finish.\nFull output: orchestration worker-read --dispatch {CTX}",
           '{"taskId":"task_644","dispatchId":"%s","handle":"structworker_db9e","stopReason":"finished"}' % CTX, high=True)

# The sf#655 log tail, verbatim: one delivery of five mails (6 Dec 2026), kept as a fixture (sf#655 Q2).
DELIVERY_655 = (ROOT / 'tests' / 'fixtures' / 'mail' / '655-block.txt').read_text()
FOOTER_655 = DELIVERY_655[DELIVERY_655.index('[Agent mail.'):]
ASK = box('term_b1', 'ask', 'Which port should the review server use?', 'Port 8080 is taken on brother-vm. 8081 or 9090?',
          '{"taskId":"task_777","dispatchId":"ctx_777777777777"}')


class Delivery(Dispatch):
    def setUp(self):
        super().setUp()
        (self.bin / 'orca').write_text(frontdesk_tests.ORCA_WITH_ITEMS)

    run_stdin = frontdesk_tests.FrontDesk.run_stdin
    started = frontdesk_tests.FrontDesk.started

    def fixes(self):
        return [i for i in self.db()['issues'] if 'fix' in [l['name'] for l in i['labels']]]

    def sends_to(self, dispatch):
        return [c for c in self.calls('orca', 'orchestration', 'send') if f'dispatch:{dispatch}' in c]

    def test_a_waiting_note_behind_another_mail_then_the_stop_is_no_news(self):
        # the sf#656 repro: the Waiting note came in a delivery behind another worker's worker_done, the stop report alone after it
        self.started()
        self.run_stdin(OTHER_DONE + WAITING + NOTE)
        done = self.run_stdin(STOP + NOTE)
        self.assertEqual(self.fixes(), [])
        self.assertTrue(self.actions(done)[-1].get('dropped'), done.stdout)
        self.assertEqual(self.sends_to(CTX), [])

    def test_the_655_delivery_records_both_worker_done_and_files_nothing(self):
        def task(number, dispatch, step):
            block = {**worker_block((dispatch, step, step)), 'url': f'https://x/issues/{number}#issuecomment-{50 + number}'}
            return issue(number=number, step=step, labels=['approved:grill'] if step == 'build' else [], extra=[block])
        self.seed(task(7, 'ctx_640a5834b74f', 'build'), task(8, 'ctx_01201e858f63', 'grill'), task(9, 'ctx_ad434c1cc466', 'grill'))
        done = self.run_stdin(DELIVERY_655)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        recorded = [a['task'] for a in self.actions(done) if a.get('action') == 'worker-done']
        self.assertEqual(recorded, [f'{REPO}#8', f'{REPO}#9'])
        self.assertEqual(self.fixes(), [])
        self.assertEqual(self.sends_to('ctx_640a5834b74f'), [])

    def seed_655(self):
        def task(number, dispatch, step):
            block = {**worker_block((dispatch, step, step)), 'url': f'https://x/issues/{number}#issuecomment-{50 + number}'}
            return issue(number=number, step=step, labels=['approved:grill'] if step == 'build' else [], extra=[block])
        self.seed(task(7, 'ctx_640a5834b74f', 'build'), task(8, 'ctx_01201e858f63', 'grill'), task(9, 'ctx_ad434c1cc466', 'grill'))

    def summary(self, done):
        return [json.loads(l) for l in done.stdout.splitlines() if '"event-block"' in l]

    def test_the_655_delivery_ends_with_one_summary_that_leaves_nothing_for_the_model(self):
        # sf#655: the router hands GOD's model only what the dispatcher did not handle; here it handled all five mails
        self.seed_655()
        done = self.run_stdin(DELIVERY_655)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.summary(done), [{'action': 'event-block', 'mails': 5, 'handled': 5, 'rest': ''}])
        self.assertEqual(self.fixes(), [])

    def test_a_question_in_the_655_delivery_is_the_only_mail_left_for_the_model(self):
        self.seed_655()
        done = self.run_stdin(DELIVERY_655.replace('[Agent mail.', ASK + '[Agent mail.', 1))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.summary(done), [{'action': 'event-block', 'mails': 6, 'handled': 5, 'rest': ASK + FOOTER_655}])


    def test_a_stop_with_no_waiting_note_asks_the_worker_once_and_a_second_silent_stop_files(self):
        # the sf#656 shape: the stop report alone, no Waiting note from that worker
        self.started()
        done = self.run_stdin(STOP + NOTE)
        self.assertEqual(self.fixes(), [])
        self.assertEqual(len(self.sends_to(CTX)), 1)
        self.assertTrue(self.actions(done)[-1].get('asked'), done.stdout)
        self.run_stdin(STOP + NOTE)
        self.assertEqual(len(self.fixes()), 1)
        self.assertEqual(len(self.sends_to(CTX)), 1)

    def test_a_stop_of_a_worker_orca_shows_finished_is_no_news(self):
        # sf#918: Orca's "ended without worker_done" notice is checked against the worker's real state before anything is filed;
        # a worker whose worker_done went out (Orca: succeeded, settled) is neither asked nor filed
        self.started()
        self.worker(CTX, state='succeeded', stage='settled', liveness='exited')
        done = self.run_stdin(STOP + NOTE)
        self.assertEqual(self.fixes(), [])
        self.assertEqual(self.sends_to(CTX), [])
        self.assertTrue(self.actions(done)[-1].get('dropped'), done.stdout)

    def test_a_stop_of_a_worker_no_task_has_is_asked_and_files_nothing(self):
        # was "files as before" (sf#656); the owner's sf#877 decision (8 Dec 2026, Q1: "Ask it once like any worker", never a fix issue)
        # replaces it: tests/test_stop_of_gods_worker.py holds the rest of that rule
        self.started()
        self.run_stdin(STOP.replace(CTX, 'ctx_999999999999') + NOTE)
        self.assertEqual(self.fixes(), [])
        self.assertEqual(len(self.sends_to('ctx_999999999999')), 1)

    def test_a_stop_of_gods_worker_orca_shows_finished_is_no_news_too(self):
        # joint (sf#877 with sf#918, PR #909): GOD's worker, which no task owns, sent worker_done and Orca shows it succeeded; the
        # "ended without worker_done" notice is neither an ask (sf#877's path for such a worker) nor a line for GOD's chat
        self.started()
        db = self.db()      # GOD started it, so it is in Orca and on no task
        db['orca']['workers']['ctx_999999999999'] = {'dispatchId': 'ctx_999999999999', 'runId': 'run_2546ab3e7fc5', 'state': 'succeeded',
                                                    'stage': 'settled', 'liveness': 'exited'}
        self.state_file.write_text(json.dumps(db))
        done = self.run_stdin(STOP.replace(CTX, 'ctx_999999999999') + NOTE)
        self.assertEqual(self.fixes(), [])
        self.assertEqual(self.sends_to('ctx_999999999999'), [])
        self.assertTrue(self.actions(done)[-1].get('dropped'), done.stdout)

    def test_the_loops_mail_path_asks_a_silent_worker_too(self):
        from dispatcher import askrelay, steps
        self.started()
        filed = []
        env = {'FAKE_STATE': str(self.state_file), 'FAKE_CALLER': 'chat-1', 'PATH': f'{self.bin}:{os.environ["PATH"]}'}
        with mock.patch.dict(os.environ, env):
            askrelay.relay(steps.load_config(str(self.config)), self.home,
                           mail=[{'id': 'm1', 'type': 'escalation', 'subject': 'Worker stopped without reporting',
                                  'body': STOP, 'payload': {'dispatchId': CTX, 'stopReason': 'finished'}}],
                           on_escalation=lambda task, ref, text: filed.append(text))
        self.assertEqual(filed, [])
        self.assertEqual(len(self.sends_to(CTX)), 1)


    def test_a_stop_whose_ask_cannot_be_sent_files_and_the_rest_of_the_delivery_is_read(self):
        # critic on #666: a failed send (machine unreachable) must not lose the stop report or the mails after it
        self.started()
        real = self.bin / 'orca-real'
        (self.bin / 'orca').rename(real)
        (self.bin / 'orca').write_text(f'#!/bin/sh\nif [ "$1 $2" = "orchestration send" ]; then echo "ssh: unreachable" >&2; exit 1; fi\n'
                                       f'exec "{real}" "$@"\n')
        (self.bin / 'orca').chmod(0o755)
        done = self.run_stdin(STOP + WAITING.replace(CTX, 'ctx_777777777777') + NOTE)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(self.fixes()), 1)
        self.assertEqual(self.actions(done)[-1], {'action': 'event', 'type': 'status', 'handled': True, 'waiting': True})

    def test_the_asked_record_lasts_six_hours(self):
        from dispatcher import askrelay
        askrelay.note_asked(self.home, CTX)
        at = time.time()
        self.assertEqual(askrelay.stop_verdict(self.home, CTX, STOP, now=at + 3600), 'file')
        self.assertEqual(askrelay.stop_verdict(self.home, CTX, STOP, now=at + 6 * 3600 + 1), 'ask')


if __name__ == '__main__':
    unittest.main()
