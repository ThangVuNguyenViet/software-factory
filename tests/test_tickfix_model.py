"""A tick error that names code a factory PR is changing, models/tickfix/TickFix.tla (sf#837, ADR 0041), checked with the statechart
skill (TLA+ and TLC) and tied to the code:

  - the owner's rules hold on the proposed flow (proposed.cfg): no fix issue for code that is going away (NoDeadFix) and no endless
    hold (NoEndlessHold); today's flow (today.cfg) breaks the first, the hold without its 2-day cap (nocap.cfg) breaks the second;
  - (a) every function that writes the held fixes is an action's handler or an `outside` line;
  - (b) every step of model.json for the dispatcher's actions replays through the code and ends where the model does: hold_for for an
    error raised, decide for the hold running out, the error coming back after the change runs, or a quiet day; every held state
    decides 'hold' until one of those, and every path of paths.json replays the same way.

The running code is a real git checkout: a merge is loaded when it is an ancestor of the commit the dispatcher runs."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from dispatcher import fixes
from tests.test_lifecycle_model import ROOT, STATECHART, tools

MODEL = ROOT / 'models' / 'tickfix'
WRITES = r'_save_held\(state, '
MAX_AGE = 3                     # proposed.cfg MaxAge: the model's hold runs out at age 3, the code's at HOLD_MAX
PR_STATE = {'building': 'open', 'merged': 'merged', 'closed': 'closed'}
VERDICT = {'held': 'hold', 'filed': 'file', 'dropped': 'drop'}
DISPATCHER = ('ErrorRaised', 'CapReached', 'RepeatAfter', 'QuietAfter')


def check(config: str):
    """(exit code, out folder, printed) of the statechart command on one config, once per test run."""
    cache = check.__dict__.setdefault('runs', {})
    if config not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the tickfix model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix='tickfix-')) / 'chart'
        env = {**os.environ, 'TLA2TOOLS': str(jar), 'JAVA': java, 'STATECHART_MAX_STATES': '5000'}
        done = subprocess.run([str(STATECHART), str(MODEL / 'TickFix.tla'), '--config', str(MODEL / config), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        cache[config] = (done.returncode, out, done.stdout + done.stderr)
    return cache[config]


def git(root, *args) -> str:
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


class TickFixModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.out, cls.printed = check('proposed.cfg')
        cls.model = json.loads((cls.out / 'model.json').read_text()) if (cls.out / 'model.json').exists() else None
        cls.paths = json.loads((cls.out / 'paths.json').read_text()) if (cls.out / 'paths.json').exists() else []
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        git(cls.root, 'init', '-q')
        for name in ('before', 'the merge of T'):
            git(cls.root, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', name)
        cls.merge = git(cls.root, 'rev-parse', 'HEAD')
        cls.before = git(cls.root, 'rev-parse', 'HEAD~1')
        cls.log = f'Traceback (most recent call last):\n  File "{cls.root}/dispatcher/status.py", line 46, in block\nValueError: x\n'
        cls.failure = fixes.tick_error('ValueError: x')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.assertEqual(self.code, 0, self.printed)
        self.assertIsNotNone(self.model, self.printed)

    # --- the model's state as the code's inputs ---

    def raised(self, v):
        """hold_for in the world of model state v: T's PR is open, merged (loaded or not) or closed and changes the named file."""
        pr = {'number': 646, 'files': [{'path': 'dispatcher/status.py'}], 'state': PR_STATE[v['t']].upper()}
        if v['t'] == 'merged':
            pr['mergeCommit'] = {'oid': self.merge}
        running = self.merge if v['loaded'] else self.before
        got = fixes.hold_for('o/software-factory', self.failure, self.log, None, running, self.root, lambda: [pr], now=0.0)
        return 'held' if got else 'filed'

    def decided(self, v, since_age, seen_again=False, quiet=False):
        """decide in model state v for a hold first seen `since_age` model ages ago."""
        hold = fixes.Hold(self.failure.signature, 646, self.merge if v['t'] == 'merged' else None,
                          since=-since_age * fixes.HOLD_MAX / MAX_AGE,
                          loaded_at=(-fixes.QUIET if quiet else 0.0) if v['loaded'] else None)
        return fixes.decide(hold, 0.0, PR_STATE[v['t']], v['loaded'], seen_again)

    def code_step(self, action, v, w):
        """What the code does for one dispatcher step from model state v to w: the issue state it leaves."""
        if action == 'ErrorRaised':
            return self.raised(v)
        if action == 'CapReached':
            return {v_: k for k, v_ in VERDICT.items()}[self.decided(v, w['age'])]
        if action == 'RepeatAfter':
            return {v_: k for k, v_ in VERDICT.items()}[self.decided(v, v['age'], seen_again=True)]
        if action == 'QuietAfter':
            return {v_: k for k, v_ in VERDICT.items()}[self.decided(v, v['age'], quiet=True)]
        raise AssertionError(action)

    # --- the rules ---

    def test_the_owners_rules_hold_on_the_proposed_flow(self):
        held = self.printed.split('## Rules that hold')[1]
        for rule in ('NoDeadFix', 'NoEndlessHold', 'NoDeadlock'):
            self.assertIn(rule, held)
        self.assertTrue(self.model['complete'], 'model.json holds every state, so the replays below see all of it')

    def test_todays_flow_files_a_dead_fix_and_no_cap_holds_for_ever(self):
        self.assertIn('## NoDeadFix breaks', check('today.cfg')[2])
        self.assertIn('## NoEndlessHold breaks', check('nocap.cfg')[2])

    # --- (a) handlers ---

    def test_a_every_function_that_writes_the_held_fixes_is_in_the_model(self):
        done = subprocess.run([str(STATECHART), 'handlers', str(self.out / 'model.json'), '--root', str(ROOT), '--writes', WRITES,
                               'bin/dispatch', 'dispatcher'], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    # --- (b) replays ---

    def test_b_every_dispatcher_step_ends_where_the_model_does(self):
        states = self.model['states']
        seen = set()
        for step in self.model['steps']:
            if step['action'] not in DISPATCHER:
                continue
            v, w = states[step['from']], states[step['to']]
            seen.add(step['action'])
            with self.subTest(action=step['action'], state=v):
                self.assertEqual(self.code_step(step['action'], v, w), w['issue'])
        self.assertEqual(seen, set(DISPATCHER))

    def test_b_a_held_state_holds_until_a_dispatcher_step(self):
        """With no time passed and the error not back, every held state decides 'hold', except a closed T (the model's next step
        files it; the code files it on that tick)."""
        for v in self.model['states'].values():
            if v['issue'] != 'held':
                continue
            with self.subTest(state=v):
                self.assertEqual(self.decided(v, v['age']), 'file' if v['t'] == 'closed' else 'hold')

    def test_b_every_path_replays(self):
        self.assertTrue(self.paths)
        for path in self.paths:
            for before, after in zip(path['steps'], path['steps'][1:]):
                if after['action'] in DISPATCHER:
                    with self.subTest(covers=path['covers'], action=after['action']):
                        self.assertEqual(self.code_step(after['action'], before['state'], after['state']), after['state']['issue'])


if __name__ == '__main__':
    unittest.main()
