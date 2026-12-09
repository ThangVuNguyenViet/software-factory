"""A stacked build starts on a fresh base, docs/models/stack-start/StackStart.tla (sf#896, ADR 0045, docs/stack-start-fresh-base-design.md),
checked with the statechart skill (TLA+ and TLC) and tied to the code:

  - the owner's rule holds on the proposed flow and breaks on today's: #698 started on #697's branch, which lacked main's #736, and PR #795
    went back to its implementor after the owner's Merge for a main change older than its build (HandBackOnlyForNewMain); the base is
    asked to take main at most once per main head (UpdateOncePerMainHead; owner, 8 Dec 2026, Q5 A);
  - (a) every function that writes the start's state (the update asked, its once-per-main-head mark, the stack recorded, the base's
    hand-back) is an action's handler or an `outside` line;
  - (b) every step of model.json and every path of paths.json replays through stack.plan, the pure decision of where a build starts:
    from each state the code waits, asks GitHub for the update, or stacks exactly where the model does. GitHub is a fake."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_lifecycle_model import ROOT, STATECHART, tools
from tests.test_dispatch_stack import BLOCKED, BehindGh, task
from dispatcher import stack  # noqa: E402

MODEL = ROOT / 'docs' / 'models' / 'stack-start'
WRITES = r"/update-branch'|'stack-base-main': |plan\.marks|stack\.artifacts\(plan\)|hand_back_conflict\(base"
REPLAYED = ('BlockerReady', 'AskUpdate', 'UpdateLands', 'BaseFixes', 'StartBuild')


def check(config: str):
    """(exit code, out folder, printed) of the statechart command on one config, once per test run."""
    cache = check.__dict__.setdefault('runs', {})
    if config not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the stack-start model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix='stack-start-model-')) / 'chart'
        env = {**os.environ, 'TLA2TOOLS': str(jar), 'JAVA': java, 'STATECHART_MAX_STATES': '5000'}
        done = subprocess.run(
            [
                str(STATECHART),
                str(MODEL / 'StackStart.tla'),
                '--config',
                str(MODEL / config),
                '--view',
                str(MODEL / 'view.mjs'),
                '--out',
                str(out),
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=600,
        )
        cache[config] = (done.returncode, out, done.stdout + done.stderr)
    return cache[config]


def key(v):
    return json.dumps(v, sort_keys=True)


class Clashing(BehindGh):
    """GitHub answering update-branch with a merge conflict (HTTP 422), as it did for PR #795 on 7 Dec 2026."""

    def __call__(self, *args):
        if args[:3] == ('api', '-X', 'PUT'):
            self.calls.append(args)
            self.updates.append(args[3])
            raise RuntimeError('gh: Merge conflict between base and head (HTTP 422)')
        return super().__call__(*args)


def world(v, clash: bool):
    """The stacked task, its blocker and GitHub in model state `v`: main moved `main` times, the base has `base` of them, the update
    was asked at main head `asked` (-1: never) and GitHub answered `update`."""
    gh = (Clashing if clash else BehindGh)(
        {'sha': f'm{v["main"]}', 'behind': v['main'] - v['base']},
        prs={'20': {'headRefName': 'me/b', 'headRefOid': f'b{v["base"]}', 'state': 'OPEN', 'baseRefName': 'main'}},
    )
    marks = (
        {}
        if v['asked'] < 0
        else {'stack-base-main': f'20@m{v["asked"]}', 'stack-base-update': 'conflict' if v['update'] == 'conflict' else 'updated'}
    )
    blocker = task(10, step='build' if v['phase'] == 'waiting' else 'merge-gate', artifacts={'pr': '20'})
    return task(11, body=BLOCKED, artifacts=marks), [blocker], gh


class StackStartModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.out, cls.printed = check('proposed.cfg')
        cls.model = json.loads((cls.out / 'model.json').read_text()) if (cls.out / 'model.json').exists() else None
        cls.paths = json.loads((cls.out / 'paths.json').read_text()) if (cls.out / 'paths.json').exists() else []

    def setUp(self):
        self.assertEqual(self.code, 0, self.printed)
        self.assertIsNotNone(self.model, self.printed)

    def enabled(self, v):
        states = self.model['states']
        return {s['action'] for s in self.model['steps'] if key(states[s['from']]) == key(v)}

    # ---- the rules

    def test_the_owners_rules_hold_on_the_proposed_flow(self):
        held = self.printed.split('## Rules that hold')[1]
        for rule in ('HandBackOnlyForNewMain', 'UpdateOncePerMainHead'):
            self.assertIn(rule, held)
        self.assertTrue(self.model['complete'], 'model.json holds every state, so the replays below see all of it')

    def test_todays_flow_hands_back_for_a_main_change_older_than_the_build(self):
        _, _, printed = check('today.cfg')
        self.assertIn('## HandBackOnlyForNewMain breaks', printed)

    def test_a_every_function_that_writes_the_start_is_in_the_model(self):
        done = subprocess.run(
            [
                str(STATECHART),
                'handlers',
                str(self.out / 'model.json'),
                '--root',
                str(ROOT),
                '--spec',
                str(MODEL / 'StackStart.tla'),
                '--writes',
                WRITES,
                'bin/dispatch',
                'dispatcher/stack.py',
                'dispatcher/merge.py',
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    # ---- (b) replays

    def plan_is_a_model_step(self, v, action=None, w=None):
        """stack.plan from `v` waits, asks for the update or stacks exactly as the model's steps out of `v` allow."""
        if v['phase'] not in ('waiting', 'ready'):
            return
        clash = action == 'AskUpdate' and w['update'] == 'conflict'
        t, tasks, gh = world(v, clash)
        p = stack.plan(t, tasks + [t], gh)
        can = self.enabled(v)
        self.assertEqual(p.kind == 'stack', 'StartBuild' in can, f'{v}: the code answered {p.kind} ({p.why}), the model allows {can}')
        self.assertEqual(bool(gh.updates), 'AskUpdate' in can, f'{v}: update asked {gh.updates}, the model allows {can}')
        if p.kind == 'stack':
            self.assertEqual((p.on, p.branch, p.head), (f'{t.repo}#10', 'me/b', f'b{v["base"]}'))
        if p.base_state == 'conflict':  # a clash GitHub answers in this very step is the base implementor's from the next state on
            after = self.enabled(w) if action == 'AskUpdate' else can
            self.assertIn('BaseFixes', after, f"{v}: the code waits on the base's implementor, the model does not")
        if action == 'AskUpdate':
            self.assertEqual(
                p.marks,
                {'stack-base-main': f'20@m{w["asked"]}', 'stack-base-update': 'conflict' if w['update'] == 'conflict' else 'updated'},
                v,
            )
            self.assertEqual(p.base_state, w['update'], v)

    def test_b_every_step_of_the_model_replays_through_the_code(self):
        states = self.model['states']
        seen = set()
        for s in self.model['steps']:
            v, w = states[s['from']], states[s['to']]
            seen.add(s['action'])
            with self.subTest(action=s['action'], state=v):
                self.plan_is_a_model_step(v, s['action'], w)
        self.assertTrue(set(REPLAYED) <= seen, f'the model has no step of {set(REPLAYED) - seen}: the replay would test nothing there')

    def test_b_every_path_replays_through_the_code(self):
        self.assertTrue(set(REPLAYED) <= {p['covers'] for p in self.paths}, 'paths.json has a path to every replayed action')
        for p in self.paths:
            for before, step in zip(p['steps'], p['steps'][1:]):
                with self.subTest(covers=p['covers'], action=step['action']):
                    self.plan_is_a_model_step(before['state'], step['action'], step['state'])

    def test_b_todays_stale_start_is_refused(self):
        """Every state of today's flow where the build starts on a base behind main (the #795 path) is a wait in the code."""
        _, out, printed = check('today.cfg')
        today = json.loads((out / 'model.json').read_text())
        states = list(today['states'].values() if isinstance(today['states'], dict) else today['states'])
        stale = [v for v in states if v['phase'] == 'ready' and v['base'] < v['main']]
        self.assertTrue(stale, printed)
        for v in stale:
            with self.subTest(state=v):
                t, tasks, gh = world(v, clash=False)
                self.assertEqual(stack.plan(t, tasks + [t], gh).kind, 'wait')


if __name__ == '__main__':
    unittest.main()
