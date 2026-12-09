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

    def test_a_stop_of_gods_worker_orca_shows_finished_is_no_news(self):
        # joint with sf#918 (PR #909, "finished"): GOD's worker sent worker_done and Orca shows it succeeded; Orca's "ended without
        # worker_done" notice is neither an ask (this PR's path for a worker no task owns) nor a line for GOD's chat
        self.started()
        db = self.db()
        db['orca']['workers'][GODS] = {'dispatchId': GODS, 'runId': 'run_2546ab3e7fc5', 'state': 'succeeded', 'stage': 'settled',
                                       'liveness': 'exited'}
        self.state_file.write_text(json.dumps(db))
        done = self.run_stdin(REAL)
        self.assertEqual(self.fixes(), [])
        self.assertEqual(self.asks_to(GODS), [])
        self.assertTrue(self.actions(done)[-1].get('dropped'), done.stdout)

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


MODEL = ROOT / 'tests' / 'models' / 'stop-report'


def checked(red):
    """TLC on StopReport.tla with Red = "None" (the proposal) or "Today" (the code before sf#877), once per test run."""
    import subprocess
    import tempfile
    from tests.test_lifecycle_model import STATECHART, tools
    cache = checked.__dict__.setdefault('runs', {})
    if red not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the stop-report model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix=f'stop-report-{red}-')) / 'chart'
        done = subprocess.run([str(STATECHART), str(MODEL / 'StopReport.tla'), '--config', str(MODEL / f'{red}-all.cfg'), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True,
                              env=dict(os.environ, TLA2TOOLS=str(jar), JAVA=java), timeout=600)
        cache[red] = (done.returncode, out, done.stdout + done.stderr)
    return cache[red]


class Model(unittest.TestCase):
    def test_the_four_rules_hold_and_today_breaks_no_fix_for_gods_worker(self):
        code, _, printed = checked('None')
        self.assertEqual(code, 0, printed)
        held = printed.split('## Rules that hold')[1]
        for rule in ('NoFixForGodsWorker', 'NoteMeansNoNews', 'NoStopLost', 'AskFirst'):
            self.assertIn(rule, held)
        _, _, printed = checked('Today')
        self.assertIn('## NoFixForGodsWorker breaks', printed)

    def test_every_function_that_notes_asks_or_files_a_stop_is_in_the_model(self):
        import subprocess
        from tests.test_lifecycle_model import STATECHART
        _, out, printed = checked('None')
        done = subprocess.run([str(STATECHART), 'handlers', str(out / 'model.json'), '--root', str(ROOT), '--writes',
                               r'(?<!def )\b(note_status|note_asked|ask_stopped|failed)\(', 'bin/dispatch', 'dispatcher/askrelay.py'],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class Replay(Dispatch):
    """Each path of the checked model's paths.json, one step at a time through bin/dispatch event: a worker a task owns (CTX) or GOD's
    own (owned = FALSE), its Waiting note sent as mail or kept as Orca's progress note. Each stop report does what the model's next
    step says (AskOnce: asked; FileFix: a fix issue; ToGod: handled false; StopAfterNote: dropped), and the path ends with as many
    asks and fix issues as the model's end state."""

    run_stdin, started, fixes = StopOfGodsWorker.run_stdin, StopOfGodsWorker.started, StopOfGodsWorker.fixes
    asks_to, progress = StopOfGodsWorker.asks_to, StopOfGodsWorker.progress

    def stop(self, ctx):
        return REAL if ctx == GODS else fixtests.mail('escalation', ctx, fixtests.NO_DONE)

    def replay(self, path, note_by):
        first = path[0]['state']
        ctx = fixtests.CTX if first['owned'] else GODS
        self.started()
        fixes = 0
        for k, step in enumerate(path[1:], 1):
            action, after = step['action'], path[k + 1]['action'] if k + 1 < len(path) else None
            if action == 'SendsWaitingNote':
                if note_by == 'orca':
                    self.progress(ctx, 'Waiting: the full suite', 1)
                else:
                    self.run_stdin(fixtests.mail('status', ctx, 'Subject: Waiting: the full suite'))
            elif action in ('EndsTurnSilently', 'StopAfterNote'):
                line = self.actions(self.run_stdin(self.stop(ctx)))[-1]
                want = 'StopAfterNote' if action == 'StopAfterNote' else after
                if want == 'StopAfterNote':
                    self.assertTrue(line.get('dropped'), line)
                elif want == 'AskOnce':
                    self.assertTrue(line.get('asked'), line)
                elif want == 'FileFix':
                    fixes += 1
                    self.assertTrue(str(line.get('signature')).startswith('no-worker-done'), line)
                elif want == 'ToGod':
                    self.assertFalse(line['handled'], line)
            elif action == 'SendsWorkerDone':
                line = self.actions(self.run_stdin(fixtests.mail('worker_done', ctx)))[-1]
                self.assertEqual(line['handled'], first['owned'], line)
        end = path[-1]['state']
        # the model takes a stop report and the dispatcher's answer to it as two steps; the code does both in one event. A path that
        # ends at 'stopped' has had that answer already: an ask when the worker was not asked, else a fix issue for a task's worker
        stopped = end['phase'] == 'stopped'
        self.assertEqual(len(self.fixes()), fixes + (1 if stopped and end['asked'] and end['owned'] else 0))
        self.assertEqual(len(self.fixes()), 1 if end['outcome'] == 'fixfiled' or (stopped and end['asked'] and end['owned']) else 0)
        self.assertEqual(len(self.asks_to(ctx)), 1 if end['asked'] or stopped else 0)

    def test_every_path_of_the_model_through_bin_dispatch_event(self):
        code, out, printed = checked('None')
        self.assertEqual(code, 0, printed)
        paths = json.loads((out / 'paths.json').read_text())
        self.assertTrue(paths)
        runs = 0
        for k, path in enumerate(paths):
            steps = path['steps']
            for note_by in (('mail', 'orca') if any(s['action'] == 'SendsWaitingNote' for s in steps) else ('mail',)):
                with self.subTest(path=[s['action'] for s in steps[1:]], owned=steps[0]['state']['owned'], note=note_by):
                    self.home = self.root / f'god-{k}-{note_by}'      # a fresh dispatcher state per path
                    self.replay(steps, note_by)
                    runs += 1
        self.assertGreaterEqual(runs, len(paths))


if __name__ == '__main__':
    unittest.main()
