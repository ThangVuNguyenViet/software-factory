"""The dispatcher's task lifecycle, models/lifecycle/Lifecycle.tla, checked with the statechart skill (TLA+ and TLC) and tied to the code.

  - the model's rules hold (TLC);
  - (a) every function that writes a task's step or approvals is an action's handler, or an `outside` line, and every handler exists;
  - (b) the code agrees with the model: for every model state, steps.next_action decides what the model's dispatcher steps do; every
    path of paths.json (one per action) and every step of model.json replays through next_action and the real ledger functions;
  - (c) the dispatcher's real log of its tasks (the issue comments of 57 tasks, 30 Nov to 6 Dec 2026, tests/fixtures/lifecycle) fits the
    model, and a made-up sequence that skips the owner's gates does not.
TLC needs Java and tla2tools.jar (~/.dsh/tools on the Mac and brother-vm; JAVA and TLA2TOOLS override them)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import ledger, signals, stack, steps  # noqa: E402

MODEL = ROOT / 'models' / 'lifecycle'
STATECHART = Path(os.environ.get('STATECHART') or Path.home() / '.agents' / 'skills' / 'statechart' / 'scripts' / 'statechart')
WRITES = r'ledger\.(move|revert|stop|finish|record_approval|approve_from_parent|_approve)\(|\b_relabel\(|\b_approve\('
GATE = {'grill': 'grill', 'prototype-gate': 'prototype', 'merge-gate': 'merge'}


def tools():
    jar = Path(os.environ.get('TLA2TOOLS') or Path.home() / '.dsh' / 'tools' / 'tla2tools.jar')
    java = os.environ.get('JAVA') or next((str(p) for p in (Path.home() / '.dsh' / 'tools' / 'jre' / 'bin' / 'java', Path('/usr/bin/java'))
                                           if p.exists()), None) or shutil.which('java')
    return jar, java


def checked():
    """Run the statechart command once per test run; (exit code, out folder, printed)."""
    if not hasattr(checked, 'result'):
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the lifecycle model needs Java ({java}), {jar} and the statechart skill ({STATECHART}); '
                                 'install them (README: lifecycle model) before running the suite')
        out = Path(tempfile.mkdtemp(prefix='lifecycle-')) / 'chart'
        env = dict(os.environ, TLA2TOOLS=str(jar), JAVA=java, STATECHART_MAX_STATES='5000')
        done = subprocess.run([str(STATECHART), str(MODEL / 'Lifecycle.tla'), '--view', str(MODEL / 'view.mjs'), '--out', str(out)],
                              capture_output=True, text=True, env=env, timeout=600)
        checked.result = (done.returncode, out, done.stdout + done.stderr)
    return checked.result


def config():
    cfg = steps.load_config(ROOT / 'dispatcher.yaml')
    return replace(cfg, max_rework=2)       # the model's bound (Lifecycle.cfg MaxRework)


def task_of(v):
    """A ledger task in the model state `v`, with what each step needs."""
    step = v['step']
    design = ledger.WorkerRef('ctx_design', None, 'local', 'grill', 'grill', sent=('grill', 'prototype'),
                              finished=('prototype',) if step == 'prototype' and v['built'] else ())
    workers = (design,)
    if step in ('build', 'verify', 'merge-gate', 'done'):
        workers += (ledger.WorkerRef('ctx_build', None, 'local', 'build', 'build', sent=('build',),
                                     finished=('build',) if step == 'build' and v['built'] else ()),)
    artifacts = {'grill-page': 'yes', 'preview-link': 'https://x/preview', 'review-page': '/tmp/page'}
    if v['pr']:
        artifacts['pr'] = '12'
    if v['shown']:
        artifacts['prototype-shown'] = 'v1'
    if v['stacked'] and not v['baseMerged']:
        artifacts['stack-on'] = 'o/r#6'
    # the PR's GitHub reviews: a request changes at an earlier head for each round before this one, and the verdict at the head p1
    reviews = tuple((f'h{i}', 'changes') for i in range(v['rounds'] - (v['verdict'] == 'changes')))
    reviews += ((('p1', v['verdict']),) if v['verdict'] != 'none' else ())
    return ledger.Task(id='o/r#7', repo='o/r', number=7, title='t', body='the spec', step=step, ui=v['ui'],
                       approvals=frozenset(v['approvals']), workers=workers, artifacts=artifacts, step_labels=(step,),
                       reviews=reviews, head='p1' if v['pr'] else None, patch='p1' if v['pr'] else None, docs_only=v['docs'],
                       returns=tuple(f'return {n}' for n in range(v['returns'])), stopped=v['stopped'], signal=v['signal'])


class LifecycleModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        code, out, printed = checked()
        cls.code, cls.out, cls.printed = code, out, printed
        cls.model = json.loads((out / 'model.json').read_text()) if (out / 'model.json').exists() else None

    def setUp(self):
        self.assertEqual(self.code, 0, self.printed)
        self.assertIsNotNone(self.model, self.printed)
        self.saved = ledger.gh
        ledger.gh = lambda *args: ''        # the ledger's writes go to GitHub; here they only return the new task

    def tearDown(self):
        ledger.gh = self.saved

    def test_the_owners_rules_hold_on_the_whole_model(self):
        self.assertIn('## Rules that hold', self.printed)
        for rule in ('MergeNeedsOwner', 'ScreensNeedPrototype', 'ReviewedBeforeMerge', 'StackMergesBottomUp', 'ReworkCapped', 'NoDeadlock'):
            self.assertIn(rule, self.printed.split('## Rules that hold')[1])
        self.assertTrue(self.model['complete'], 'model.json holds every state, so the checks below see all of it')

    def test_a_every_function_that_moves_a_task_is_in_the_model(self):
        done = subprocess.run([str(STATECHART), 'handlers', str(self.out / 'model.json'), '--root', str(ROOT), '--writes', WRITES,
                               'bin/dispatch', 'dispatcher'], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def expected(self, sid):
        """What the model's dispatcher does in state `sid`: ('move', step) | ('merge',) | ('stop',) | ('wait',)."""
        out = [s for s in self.model['steps'] if s['from'] == sid and s['action'].startswith('Tick')]
        if not out:
            return ('wait',)
        kinds = {s['action'] for s in out}
        self.assertEqual(len(kinds), 1, f'the model decides one thing per state: {kinds}')
        s = out[0]
        return {'TickMove': ('move', self.model['states'][s['to']]['step']), 'TickBack': ('move', 'build'), 'TickMerge': ('merge',), 'TickStop': ('stop',)}[s['action']]

    def decided(self, act):
        if isinstance(act, steps.Move):
            return ('move', act.to)
        if isinstance(act, steps.Merge):
            return ('merge',)
        if isinstance(act, steps.StopTask):
            return ('stop',)
        return ('wait',)

    def test_b_next_action_decides_what_the_model_does_in_every_state(self):
        cfg = config()
        for sid, v in self.model['states'].items():
            with self.subTest(state=v):
                task = task_of(v)
                got = self.decided(steps.next_action(task, cfg))
                want = self.expected(sid)
                if got == ('merge',) and want == ('wait',) and v['stacked'] and not v['baseMerged']:
                    # next_action says Merge; tick_task holds it while the base is open (the model's TickMerge guard)
                    self.assertIsNotNone(stack.merge_waits(task, [replace(task, id='o/r#6', number=6)]))
                    continue
                self.assertEqual(got, want)

    def replay(self, cfg, action, v, w):
        """One model step through the real code: next_action for the dispatcher's steps, the ledger's writes for the owner's and the
        guards' (gh stubbed). Worker reports, the reviewer's GitHub reviews and the base merge write artifacts the model abstracts; they have no replay."""
        task = task_of(v)
        if action.startswith('Tick'):
            want = ('move', w['step']) if action in ('TickMove', 'TickBack') else ('merge',) if action == 'TickMerge' else ('stop',)
            self.assertEqual(self.decided(steps.next_action(task, cfg)), want)
            if action in ('TickMove', 'TickBack'):
                self.assertEqual(ledger.move(task, w['step'], 'tick', cfg).step, w['step'])
        elif action in ('ApproveGrill', 'ApprovePrototype', 'ApproveMerge'):
            got = ledger.record_approval(task, GATE[v['step']], 'yes', 'owner', cfg)
            self.assertEqual(sorted(got.approvals), sorted(w['approvals']))
        elif action == 'SettleSignal':
            self.assertEqual(sorted(signals.settle_signal(task).approvals), sorted(w['approvals']))
        elif action == 'StillFiring':
            moved = signals.retry(task, 'still firing', cfg)
            self.assertEqual((moved.step, sorted(moved.approvals)), (w['step'], sorted(w['approvals'])))
            self.assertNotIn('pr', moved.artifacts)
            self.assertFalse(any('build' in r.finished or 'build' in r.sent for r in moved.workers), 'the fix is a new round')
        elif action == 'SecondMiss':
            self.assertTrue(signals.stop(task, signals.MISSED_TWICE).stopped)
        elif action == 'OwnerSendsBackMiss':
            self.assertFalse(ledger.reset_rework(task, cfg).stopped)
        elif action == 'InheritPrototype':
            self.assertEqual(sorted(ledger.approve_from_parent(task, 'o/r#5').approvals), sorted(w['approvals']))
        elif action in ('SendBack', 'VerifyFails'):
            moved = ledger.move(task, w['step'], 'owner Send back' if action == 'SendBack' else 'verify failed: x', cfg)
            self.assertEqual(moved.step, w['step'])
            role = cfg.step(w['step']).role
            self.assertFalse(any(role in r.finished for r in moved.workers), 'a returned step is a new round')

    def test_b_every_path_of_the_model_replays_through_the_code(self):
        cfg = config()
        paths = json.loads((self.out / 'paths.json').read_text())
        self.assertEqual({p['covers'] for p in paths if p['kind'] == 'action'}, set(self.model['actions']), 'one path per action')
        for path in paths:
            for before, after in zip(path['steps'], path['steps'][1:]):
                with self.subTest(path=path['covers'], action=after['action']):
                    self.replay(cfg, after['action'], before['state'], after['state'])

    def test_b_every_step_of_the_model_replays_through_the_code(self):
        cfg, states = config(), self.model['states']
        for s in self.model['steps']:
            with self.subTest(step=s['action'], state=states[s['from']]):
                self.replay(cfg, s['action'], states[s['from']], states[s['to']])

    def trace(self, events):
        with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False) as f:
            f.write(events)
        return subprocess.run([str(STATECHART), 'trace', str(self.out / 'model.json'), f.name], capture_output=True, text=True, timeout=120)

    def test_c_the_dispatchers_real_log_fits_the_model(self):
        events = subprocess.run([sys.executable, str(ROOT / 'libexec' / 'lifecycle-events'), '--from-json',
                                 str(ROOT / 'tests' / 'fixtures' / 'lifecycle' / 'issues.json')], capture_output=True, text=True, check=True).stdout
        done = self.trace(events)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('57 of 57 logged sequences fit the model', done.stdout)

    def test_c_a_log_that_skips_the_owners_gates_is_impossible(self):
        events = ''.join(json.dumps({'entity': 'o/r#1', 'state': s}) + '\n' for s in (
            {'step': 'grill', 'approvals': []}, {'step': 'build', 'approvals': []}, {'step': 'done', 'approvals': []}))
        done = self.trace(events)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('impossible for the model: o/r#1, line 2', done.stdout)


if __name__ == '__main__':
    unittest.main()
