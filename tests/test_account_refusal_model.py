"""sf#881 (ADR 0043): the checked model of a worker's stopped turn, models/accountstop/StopHandling.tla, tied to the code with the
statechart skill:

  - the owner's rules hold on the proposed flow (proposed.cfg) and today's flow (today.cfg) breaks both of the 8 Dec rules: it asked the
    refused worker whether it was waiting, then filed a factory fix (#880, #881);
  - (a) every function that notes, resumes or clears a refused worker, asks a stopped one or files a fix is an action's handler;
  - (b) every path of paths.json replays through `bin/dispatch event` and `bin/dispatch tick` (fake gh and Orca of test_dispatch_tracer),
    one model step at a time, and the code ends where the model does: asked or not, filed or not, waiting or not, on the owner's list
    or not. Dropping the refusal test from fixes.classify turns the replay red (the PR body quotes the run)."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import test_account_refusal as refusal_tests  # noqa: E402  (a module: its test classes are not run again here)
from test_dispatch_frontdesk import mail  # noqa: E402
from test_lifecycle_model import STATECHART, tools  # noqa: E402
from dispatcher import refusal  # noqa: E402

MODEL = ROOT / 'models' / 'accountstop'
CTX = 'ctx_aaaaaaaa0007'
WRITES = r'refusal\.(note|resumed|cleared)\(|refusal_lines\(|ask_stopped\(|fixes\.file\('
SILENT = 'Worker stopped without reporting. Worker ended its turn without sending worker_done. Last output: done'


def checked(config: str):
    """(exit code, out folder, printed) of the statechart command on one config, once per test run."""
    cache = checked.__dict__.setdefault('runs', {})
    if config not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the account-refusal model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix='accountstop-')) / 'chart'
        env = {**os.environ, 'TLA2TOOLS': str(jar), 'JAVA': java, 'STATECHART_MAX_STATES': '5000'}
        done = subprocess.run([str(STATECHART), str(MODEL / 'StopHandling.tla'), '--config', str(MODEL / config), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        cache[config] = (done.returncode, out, done.stdout + done.stderr)
    return cache[config]


class Model(unittest.TestCase):
    def test_the_rules_hold_on_the_proposed_flow_and_today_breaks_both(self):
        code, _, printed = checked('proposed.cfg')
        self.assertEqual(code, 0, printed)
        held = printed.split('## Rules that hold')[1]
        for rule in ('NoFixForAccountRefusal', 'NoAskWhileRefused', 'LineAfterHalfHour', 'NoDeadlock'):
            self.assertIn(rule, held)
        _, _, printed = checked('today.cfg')
        for rule in ('NoFixForAccountRefusal', 'NoAskWhileRefused'):
            self.assertIn(f'## {rule} breaks', printed)

    def test_a_every_function_that_moves_a_stopped_worker_is_in_the_model(self):
        _, out, printed = checked('proposed.cfg')
        done = subprocess.run([str(STATECHART), 'handlers', str(out / 'model.json'), '--root', str(ROOT), '--writes', WRITES,
                               'bin/dispatch', 'dispatcher'], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class Replay(refusal_tests.RefusedWorld):
    """Each step of each path through the code. The model's world steps (the account refusing or coming back) only choose which mail
    the worker sends next; a resumed worker's turn running is Orca's `activity: working`."""

    def asks(self):
        return [c for c in self.sends_to(CTX) if c[c.index('--subject') + 1] == 'Your turn ended without worker_done']

    def stop_mail(self, kind):
        return refusal_tests.STOP_881.replace('ctx_b6f60caff046', CTX) if kind == 'refused' else mail('escalation', CTX, SILENT)

    def backdate(self, ticks):
        """The refusal began `ticks` 15-minute resumes ago, and the last resume (or the refusal) is due again."""
        self.refused_ago(ticks * 15 + 0.5, 16)

    def step(self, action, v, w):
        if action in ('WorkerHitsRefusal', 'AskedWorkerStopsAgain', 'WorkerStopsSilently'):
            self.pending = w['mail']
            self.activity(CTX, 'idle')
        elif action == 'AskedWorkerCarriesOn':     # the model forgets the ask (outside: askrelay#note_asked's 6 hours)
            path = self.home / 'asked-stopped' / f'{CTX}.json'
            path.write_text(json.dumps({'at': time.time() - 7 * 3600}))
            self.activity(CTX, 'working')
        elif action == 'WorkerFinishes':
            self.run_stdin(mail('worker_done', CTX))
        elif action == 'DispatcherReadsStop':
            asks, sends = len(self.asks()), len(self.sends_to(CTX))
            done = self.run_stdin(self.stop_mail(self.pending))
            self.assertEqual(done.returncode, 0, done.stderr[-1500:])
            self.assertEqual(len(self.asks()) - asks, 1 if w['disp'] == 'asked' else 0, done.stdout)
            if w['disp'] == 'waiting':
                self.assertEqual(len(self.sends_to(CTX)), sends, done.stdout)
        elif action == 'TickResumes':
            self.backdate(w['ticks'])
            resumes = len(self.resumes(CTX))
            done = self.run_cli('tick')
            self.assertEqual(len(self.resumes(CTX)) - resumes, 1, done.stderr[-1500:])
            self.assertEqual(bool(self.refusal_lines()), w['line'], done.stderr[-1500:])
            self.pending = w['mail']
            self.activity(CTX, 'working' if w['worker'] == 'working' else 'idle')
        elif action == 'WaitEnds':
            self.backdate(v['ticks'])
            resumes = len(self.resumes(CTX))
            done = self.run_cli('tick')
            self.assertEqual(len(self.resumes(CTX)), resumes, done.stderr[-1500:])
            self.assertEqual(self.refusal_lines(), [], done.stderr[-1500:])
        self.assertEqual(len(self.calls('gh', 'issue', 'create')), 1 if w['disp'] == 'filedFix' else 0)
        self.assertEqual(CTX in refusal.due(self.home, now=time.time() + 16 * 60), w['disp'] == 'waiting')
        self.assertEqual(bool(refusal.lines(self.home)), w['line'])

    def test_b_every_path_replays_through_the_code_to_where_the_model_ends(self):
        code, out, printed = checked('proposed.cfg')
        self.assertEqual(code, 0, printed)
        paths = json.loads((out / 'paths.json').read_text())
        self.assertTrue(paths)
        covered = set()
        for k, path in enumerate(paths):
            actions = [s['action'] for s in path['steps'][1:]]
            with self.subTest(path=actions):
                self.home = self.root / f'god-{k}'      # a fresh dispatcher state per path
                self.world('brother-vm')
                self.activity(CTX, 'working')
                self.pending = 'none'
                for prev, nxt in zip(path['steps'], path['steps'][1:]):
                    self.step(nxt['action'], prev['state'], nxt['state'])
                    covered.add(nxt['action'])
        self.assertTrue({'DispatcherReadsStop', 'TickResumes', 'WaitEnds', 'AskedWorkerStopsAgain'} <= covered, covered)


if __name__ == '__main__':
    unittest.main()
