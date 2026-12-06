"""sf#656 (folds sf#655): a worker that waits on its test run is not a stopped worker. One Orca delivery carries several mails; the
dispatcher reads each, in order, so a Waiting note behind another mail is kept. Driven through `bin/dispatch event` (the router's entry)
with fake gh and orca, on the real 6 Dec 2026 mail shapes."""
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

# The sf#655 log tail, verbatim: one delivery of five mails (6 Dec 2026).
DELIVERY_655 = '''──── From: STRUCTWORKER_37C4387C-C5F2-4574-81B0-290B97B63879 (structworker_37c4387c-c5f2-4574-81b0-290b97b63879) (worker_done) ────
Subject: paino#165 grill: spec approved
I ran the count-in design session on the grill page: a Today view and a peer survey, three rounds covering Q1 to Q7, prototype v2, then the owner's Approve spec, which is recorded with dispatch approve grill and state comments. The design doc, the prototype, the glossary terms and the research merged to main in docs-only PR #168 (d88df847). The approved design is a count-in in Play only (Start and Resume): accented clicks at the slider tempo, a Count-in setting of Off, 1 or 2 bars, the pickup and 6/8 rules, and listening that starts with the first click. What is left is one medium build ticket on this issue, which the implementor builds from docs/count-in-bar-design.md and checks with a user-level run on macOS; I stay open for follow-up rounds.
[Payload: {"taskId":"task_e5f38db6586e","dispatchId":"ctx_01201e858f63","outcome":"succeeded"}]
[To give this worker more work: orca orchestration send --to dispatch:ctx_01201e858f63 --subject "..." --body "..."]
────────────────────────────────────────────────────────────

──── From: STRUCTWORKER_9CB7DD69-B7E7-4C31-AC45-989BCD45A999 (structworker_9cb7dd69-b7e7-4c31-ac45-989bcd45a999) (worker_done) ────
Subject: #647 built: PR #651, Review: none
Built PR #651 (head 0cdb73baf3c3ac7b481953031fd6d02615abd165): card titles are cleaned (repo named, paths/hashes/ids hidden, clipped) and a lint-refused card is logged as card-refused while the tick goes on to open the owner's page; red tests first, full suite green (83 files, 0 not ok), test-evidence passed. critic-decide small, so Review: none; merge command: gh pr merge 651 --merge --match-head-commit 0cdb73baf3c3ac7b481953031fd6d02615abd165. Left: the owner's merge decision on the review page ~/review-staging/software-factory-pr-651/index.html (934 KB, coverage 9/9 hunks claimed, 0 Other, 0 UI).
[Payload: {"taskId":"task_66cf7ea80100","dispatchId":"ctx_ad434c1cc466","outcome":"succeeded","filesModified":["dispatcher/cards.py","bin/dispatch","tests/test_dispatch_fmt.py"]}]
[Reply: orca orchestration reply --id msg_8aeb5af72ffc --body "..."]
────────────────────────────────────────────────────────────

──── From: DISPATCH:CTX_640A5834B74F (dispatch:ctx_640a5834b74f) (status) ────
Subject: Setup succeeded for worker ctx_640a5834b74f
[Payload: {"dispatchId":"ctx_640a5834b74f","setupState":"succeeded","terminalHandle":"term_de4852c4-9d84-43ee-a68d-8db36e8e7945"}]
[Reply: orca orchestration reply --id msg_3971b25a34e1 --body "..."]
────────────────────────────────────────────────────────────

──── From: TERM_A2462559-80DC-4F4A-9FE1-0D6D63408CD5 (term_a2462559-80dc-4f4a-9fe1-0d6d63408cd5) (status) ────
Subject: Waiting: full test suite for PR #653
When it ends I run the critic child on the PR head, fix any Must-Fix, build the review page and report worker-done.
[Payload: {"taskId":"task_811f950e24fc","dispatchId":"ctx_640a5834b74f"}]
[Reply: orca orchestration reply --id msg_6e3ffffb797d --body "..."]
────────────────────────────────────────────────────────────

──── From: TERM_A2462559-80DC-4F4A-9FE1-0D6D63408CD5 (term_a2462559-80dc-4f4a-9fe1-0d6d63408cd5) [HIGH] (escalation) ────
Subject: Worker stopped without reporting
Worker term_a2462559-80dc-4f4a-9fe1-0d6d63408cd5 ended its turn without sending worker_done for task "Critic rule: when the implementor pushes a fix for a critic's Must-Fix and that" (task_811f950e24fc).
The Dispatch is still open. Answer it with your Orca CLI's `orchestration send --to dispatch:ctx_640a5834b74f --subject "<topic>" --body "<guidance>"`, retry it, or stop the worker.
If it is idle on purpose, leave it: its later idle turns are not reported until you write to it.
Last output:
The full suite is running in the background; I'll continue when it reports.
Full output: orchestration worker-read --dispatch ctx_640a5834b74f
[Payload: {"taskId":"task_811f950e24fc","dispatchId":"ctx_640a5834b74f","handle":"term_a2462559-80dc-4f4a-9fe1-0d6d63408cd5","stopReason":"finished"}]
[Reply: orca orchestration reply --id msg_rest_30cc7b0ca1e3017f4515956e --body "..."]
────────────────────────────────────────────────────────────

[Agent mail. Status never wakes: put where your work stands on your item (bot) or task (worker), and read theirs there. To answer an agent waiting on you, whether accepting or reporting the result, reply to its message (orca orchestration reply --id <msg>); to make one act, or to pass on your owner's decision or an instruction, send a question or handoff (--item <n> only for the recipient's item it is about). When you answer agent mail, answer once and only what it asks; never send acknowledgements or thanks; write plain sentences with normal spacing.]
'''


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

    def test_a_stop_of_a_worker_no_task_has_files_as_before(self):
        self.started()
        self.run_stdin(STOP.replace(CTX, 'ctx_999999999999') + NOTE)
        self.assertEqual(len(self.fixes()), 1)
        self.assertEqual(self.sends_to('ctx_999999999999'), [])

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
