"""sf#874 (ADR 0045): an approved PR while main moves under it, models/conflict-join/Join.tla, checked with the statechart skill and tied to
the code.

  - TLC: today (before sf#874) breaks both rules, ConflictJoinTested ("a PR whose conflict fix joined its code with main's reaches main
    only with a test that runs the two together") and CleanJoinTested; the proposal (proposed.cfg) holds the first and breaks the second,
    the clean-update gap the owner accepted (Q3); proposed-conflict-only.cfg, the checked config, holds; its red twin breaks its rule;
  - (a) every function that writes the modelled state (the conflict hand-back, the joins it records, the worker-done refusal) is an
    action's handler, and every handler exists;
  - (b) every path of paths.json replays through bin/dispatch with the fake gh and orca and a real git checkout of the PR: one model step
    is one real event (main moves, a tick, the worker's push, its worker-done), the code ends where the model does or a few dispatcher
    steps further on, a fix with no test is refused wherever the model gives worker-done no step, and a PR that merges after a conflict
    fix carries a test the fix itself added;
  - the replay can fail: with the refusal taken out of a copy of bin/dispatch (one mutation), the path through WorkerAddsTest goes red.
TLC needs Java and tla2tools.jar (~/.dsh/tools on the Mac and brother-vm; JAVA and TLA2TOOLS override them)."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import test_dispatch_tracer  # noqa: E402
from dispatcher import joins  # noqa: E402
from test_dispatch_conflict import ConflictFix  # noqa: E402
from test_dispatch_merge import block, issue, worker  # noqa: E402
from test_lifecycle_model import STATECHART, tools  # noqa: E402

MODEL = ROOT / 'models' / 'conflict-join'
WRITES = r"'conflict-fix': 'yes'|'conflict-joins'|this conflict fix joins your change"
DISPATCHER_STEPS = ('TryMerge', 'BranchUpdate', 'MergeConflicts', 'Done')     # what one tick of the code may run several of
PC = {'merge-gate': 'gate', 'build': 'build', 'done': 'merged'}
JOINT_TEST = ('tests/test_ledger_join.py', 'def test_held_and_spend():\n    pass\n')


def checked(cfg):
    """Run the statechart command once per config; (exit code, out folder, printed)."""
    cache = checked.__dict__.setdefault('runs', {})
    if cfg not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the conflict-join model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix=f'conflict-join-{cfg}-')) / 'chart'
        env = dict(os.environ, TLA2TOOLS=str(jar), JAVA=java)
        done = subprocess.run([str(STATECHART), str(MODEL / 'Join.tla'), '--config', str(MODEL / f'{cfg}.cfg'), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        cache[cfg] = (done.returncode, out, done.stdout + done.stderr)
    return cache[cfg]


class ConflictJoinModel(unittest.TestCase):
    def test_today_breaks_both_rules_and_the_proposal_holds_the_conflict_rule(self):
        _, _, printed = checked('today')
        self.assertIn('## ConflictJoinTested breaks', printed)
        self.assertIn('## CleanJoinTested breaks', printed)
        _, _, printed = checked('proposed')
        self.assertIn('## CleanJoinTested breaks', printed)            # the clean-update gap (owner, 8 Dec 2026, Q3 A)
        self.assertNotIn('## ConflictJoinTested breaks', printed)
        code, _, printed = checked('proposed-conflict-only')
        self.assertEqual(code, 0, printed)
        self.assertIn('ConflictJoinTested', printed.split('## Rules that hold')[1])
        _, _, printed = checked('red-ConflictJoinTested')
        self.assertIn('## ConflictJoinTested breaks', printed)

    def test_a_every_function_that_moves_a_conflict_fix_is_in_the_model(self):
        _, out, printed = checked('proposed-conflict-only')
        done = subprocess.run([str(STATECHART), 'handlers', str(out / 'model.json'), '--root', str(ROOT), '--writes', WRITES,
                               'bin/dispatch', 'dispatcher/workers.py', 'dispatcher/joins.py'], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class Replay(ConflictFix):
    """One model path through the real dispatcher. The world: the issue's labels, the PR's head and mergeable answer, and the PR's checkout,
    where main's PR #719 and the branch meet in class Task."""

    @classmethod
    def setUpClass(cls):
        code, out, printed = checked('proposed-conflict-only')
        assert code == 0, printed
        cls.model = json.loads((out / 'model.json').read_text())
        cls.paths = json.loads((out / 'paths.json').read_text())

    def start(self):
        shutil.rmtree(self.root / 'Workspace', ignore_errors=True)
        self.checkout()
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': self.built_page()})]),
                  prs={'12': {'head': self.repo.head, 'files': ['dispatcher/ledger.py'], 'diff': ''}})
        self.fixed, self.tested, self.handed = False, False, None

    def set_pr(self, **fields):
        db = self.db()
        db['prs']['12'].update(fields)
        self.state_file.write_text(json.dumps(db))

    def code_state(self):
        step = next(l[5:] for l in self.labels() if l.startswith('step:'))
        return 'pushed' if step == 'build' and self.fixed else PC.get(step, step)

    def refused(self):
        done = self.worker_done()
        return done.returncode == 2 and 'joint test' in done.stderr

    def act(self, action, state):
        if action == 'MainMoves':       # a real overlap: GitHub's update conflicts; else GitHub merges main in itself (ADR 0035)
            self.set_pr(mergeable='CONFLICTING', update='conflict' if state['stale'] == 'conflict' else 'ok')
        elif action in DISPATCHER_STEPS:
            done = self.run_cli('tick')
            self.assertEqual(done.returncode, 0, done.stderr)
            if 'step:build' in self.labels() and self.handed is None:
                self.handed = self.db()['prs']['12']['head']
        elif action == 'WorkerResolves':
            self.fixed, self.tested = True, state['tested']
            self.set_pr(head=self.repo.resolve(test=JOINT_TEST if state['tested'] else None), mergeable='MERGEABLE', update='ok')
        elif action == 'WorkerAddsTest':
            self.assertTrue(self.refused(), 'worker-done took a conflict fix in code with no test')
            self.repo.write(*JOINT_TEST)
            self.set_pr(head=self.repo.commit('test: the join of held and spend_usd'))
            self.tested = True
        elif action == 'WorkerDone':
            done = self.worker_done()
            self.assertEqual(done.returncode, 0, done.stderr)
            self.fixed = False
            self.assertEqual(self.run_cli('tick').returncode, 0)

    def reach(self, sid):
        """The model's pc values a few dispatcher steps lead to from state `sid` (one tick of the code may run several)."""
        seen, todo = {sid}, [sid]
        while todo:
            at = todo.pop()
            for s in self.model['steps']:
                if s['from'] == at and s['action'] in DISPATCHER_STEPS and s['to'] not in seen:
                    seen.add(s['to'])
                    todo.append(s['to'])
        return {self.model['states'][i]['pc'] for i in seen}

    def state_id(self, state):
        return next(k for k, v in self.model['states'].items() if v == state)

    def replay(self, path):
        self.start()
        ahead = False
        for step in path['steps'][1:]:
            if ahead and step['action'] in DISPATCHER_STEPS:
                continue
            self.act(step['action'], step['state'])
            got = self.code_state()
            self.assertIn(got, self.reach(self.state_id(step['state'])), f'after {step["action"]}')
            if got == 'pushed' and not self.tested:     # the model gives worker-done no step here: the code refuses it
                self.assertTrue(self.refused(), 'worker-done took a conflict fix in code with no test')
            ahead = got != step['state']['pc']
        if self.code_state() == 'merged' and self.handed:     # ConflictJoinTested on the code
            self.assertTrue(joins.tests_changed(str(self.repo.dir), self.handed, self.db()['merged_heads'][-1]))

    def test_b_every_path_of_the_model_replays_through_the_code(self):
        self.assertEqual({p['covers'] for p in self.paths if p['kind'] == 'action'}, set(self.model['actions']), 'one path per action')
        for path in self.paths:
            with self.subTest(path=path['covers']):
                self.replay(path)

    def test_b_with_the_refusal_taken_out_the_replay_goes_red(self):
        mutant = Path(tempfile.mkdtemp(prefix='conflict-join-mutant-'))
        self.addCleanup(shutil.rmtree, mutant, True)
        for entry in ROOT.iterdir():
            if entry.name != 'bin':
                (mutant / entry.name).symlink_to(entry)
        shutil.copytree(ROOT / 'bin', mutant / 'bin', symlinks=True)
        source = (mutant / 'bin' / 'dispatch').read_text()
        cut = re.sub(r'(\n    if not untested:\n)', r'\n    untested = []  # mutation: the refusal is taken out\1', source, count=1)
        self.assertNotEqual(cut, source, 'the mutation found nothing to take out')
        (mutant / 'bin' / 'dispatch').write_text(cut)
        path = next(p for p in self.paths if p['covers'] == 'WorkerAddsTest')
        with mock.patch.object(test_dispatch_tracer, 'ROOT', mutant), self.assertRaises(AssertionError):
            self.replay(path)


if __name__ == '__main__':
    unittest.main()
