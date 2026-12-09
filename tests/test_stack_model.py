"""A stacked PR stays its own change, models/stack/Stack.tla (sf#873, ADR 0044, docs/stacked-pr-own-change-design.md), checked with the
statechart skill (TLA+ and TLC) and tied to the code:

  - the owner's rules hold on the proposed flow (proposed.cfg) and break on today's (today.cfg): #688 merged main into a branch whose base
    #663 lagged main (OwnChangeOnly) and merged into #663's branch, closing #679 with its code off main (DoneMeansOnMain);
  - (a) every function that writes the stack's state (the retarget, the base's update with main, a merge elsewhere) is an action's
    handler or an `outside` line;
  - (b) every step of model.json and every path of paths.json replays through the code and ends where the model does:
      stack.upkeep        what the dispatcher does for a stacked PR from each state (BaseTakesMain, TopTakesBase, BaseMerges, BaseClosed);
      scope_bleed.check   worker-done's refusal (WorkerDone's guard), on a real git repository built to each state;
      prs.landed          whether a merged PR is its task's merge (TopMergesIntoBase, BaseMerges, TopMerges: `done`).
GitHub is a fake; git is real."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_lifecycle_model import ROOT, STATECHART, tools
from tests.test_scope_bleed import Repo
from tests.test_dispatch_stack import BehindGh, task as stack_task

sys.path.insert(0, str(ROOT / 'libexec'))
import scope_bleed  # noqa: E402
from dispatcher import prs, stack  # noqa: E402

MODEL = ROOT / 'models' / 'stack'
WRITES = r"'stack-retargeted': '1'|/update-branch'|'merged-elsewhere': |'stack-base-main': |record_artifacts\(task, up\.artifacts"
REPLAYED = ('BaseTakesMain', 'TopTakesBase', 'BaseMerges', 'BaseClosed', 'WorkerDone', 'TopMergesIntoBase', 'TopMerges')
KIND = {'rebase': 'TopTakesBase', 'base-behind': 'BaseTakesMain', 'retarget': 'BaseMerges'}


def check(config: str):
    """(exit code, out folder, printed) of the statechart command on one config, once per test run."""
    cache = check.__dict__.setdefault('runs', {})
    if config not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the stack model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix='stack-model-')) / 'chart'
        env = {**os.environ, 'TLA2TOOLS': str(jar), 'JAVA': java, 'STATECHART_MAX_STATES': '5000'}
        done = subprocess.run([str(STATECHART), str(MODEL / 'Stack.tla'), '--config', str(MODEL / config), '--view', str(MODEL / 'view.mjs'),
                               '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        cache[config] = (done.returncode, out, done.stdout + done.stderr)
    return cache[config]


def key(v):
    return json.dumps(v, sort_keys=True)


class World:
    """Git repositories built to a model state: main moved `main` times (each a PR merged), the base took main up to `baseHas`, the top
    took the base (or main) up to `topHas`. Built once per (main, baseHas, topHas, retargeted)."""

    def __init__(self, root: Path):
        self.root, self.built = root, {}

    def bleed(self, v):
        k = (v['main'], v['baseHas'], v['topHas'], v['retargeted'], v['base'] if v['retargeted'] else 'open')
        if k not in self.built:
            self.built[k] = self.build(*k)
        return self.built[k]

    def build(self, main, base_has, top_has, retargeted, base_state):
        r = Repo(self.root / f'w{len(self.built)}')
        levels = [r.git('rev-parse', 'origin/main')]
        for n in range(main):
            r.main_moves(700 + n, f'main{n}.py')
            levels.append(r.git('rev-parse', 'origin/main'))
        r.branch('base', levels[0])
        r.commit('base.py')
        base_at = [r.head()]
        for n in range(1, base_has + 1):
            r.merge(levels[n])
            base_at.append(r.head())
        r.push('base')
        r.branch('top', base_at[0])
        r.commit('page.py')
        if top_has and not retargeted:
            # the implementor merges the base at that level; past what the base has, it merged main itself (#688's step 8)
            r.merge(base_at[top_has] if top_has <= base_has else levels[top_has])
        if retargeted:
            if base_state == 'merged':      # the base merged into main
                r.git('checkout', '-q', 'main')
                r.git('merge', '-q', 'origin/main')
                r.merge('origin/base', 'Merge pull request #663 from acme/base')
                r.push('main')
                r.git('checkout', '-q', 'top')
            r.merge('origin/main')          # the retarget message: merge origin/main into your branch
        r.push('top')
        prs_ = {'688': ('main' if retargeted else 'base', 'top'), '663': ('main', 'base')}

        def gh(*args):
            if args[:2] == ('pr', 'view'):
                base, branch = prs_[str(args[2])]
                return json.dumps({'baseRefName': base, 'headRefName': branch, 'headRefOid': Repo.git_at(r.origin, 'rev-parse', branch)})
            return json.dumps([])
        return bool(scope_bleed.check(str(r.dir), 'acme/app', 688, gh=gh))


class StackModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.out, cls.printed = check('proposed.cfg')
        cls.model = json.loads((cls.out / 'model.json').read_text()) if (cls.out / 'model.json').exists() else None
        cls.paths = json.loads((cls.out / 'paths.json').read_text()) if (cls.out / 'paths.json').exists() else []
        tmp = tempfile.TemporaryDirectory(prefix='stack-world-')
        cls.addClassCleanup(tmp.cleanup)
        cls.world = World(Path(tmp.name))

    def setUp(self):
        self.assertEqual(self.code, 0, self.printed)
        self.assertIsNotNone(self.model, self.printed)

    def enabled(self, v):
        states = self.model['states']
        return {s['action'] for s in self.model['steps'] if key(states[s['from']]) == key(v)}

    # ---- the rules

    def test_the_owners_rules_hold_on_the_proposed_flow(self):
        held = self.printed.split('## Rules that hold')[1]
        for rule in ('OwnChangeOnly', 'DoneMeansOnMain'):
            self.assertIn(rule, held)
        self.assertTrue(self.model['complete'], 'model.json holds every state, so the replays below see all of it')

    def test_todays_flow_breaks_both_rules(self):
        _, _, printed = check('today.cfg')
        for rule in ('OwnChangeOnly', 'DoneMeansOnMain'):
            self.assertIn(f'## {rule} breaks', printed)

    def test_a_every_function_that_writes_the_stack_is_in_the_model(self):
        done = subprocess.run([str(STATECHART), 'handlers', str(self.out / 'model.json'), '--root', str(ROOT), '--spec', str(MODEL / 'Stack.tla'),
                               '--writes', WRITES, 'bin/dispatch', 'dispatcher/stack.py', 'dispatcher/prs.py', 'libexec/scope_bleed.py'],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    # ---- (b) replays: one check per action, used by every state and every path

    def upkeep_is_a_model_step(self, v):
        """stack.upkeep from `v` (a stacked PR, its base open, merged or closed) does what one of the model's steps out of `v` does."""
        if v['retargeted'] or v['top'] not in ('building', 'open', 'inBase'):
            return
        github = {'open': 'OPEN', 'merged': 'MERGED', 'closed': 'CLOSED'}[v['base']]
        gh = BehindGh({'sha': f'm{v["main"]}', 'behind': v['main'] - v['baseHas']},
                      prs={'20': {'headRefOid': f'b{v["baseHas"]}', 'state': github, 'baseRefName': 'main', 'headRefName': 'me/b'},
                           '21': {'headRefOid': 't' * 40, 'state': 'MERGED' if v['top'] == 'inBase' else 'OPEN',
                                  'baseRefName': 'me/b', 'headRefName': 'me/t'}})
        t = stack_task(11, artifacts={'pr': '21', 'stack-on': 'o/carehub#10', 'stack-base': 'me/b', 'stack-base-pr': '20',
                                      'stack-base-head': f'b{v["topHas"]}'})
        up = stack.upkeep(t, [], gh)
        if v['top'] == 'inBase':     # the PR merged into its base: nothing of the stack is its business any more (critic of PR #892)
            self.assertEqual((up.kind, [c for c in gh.calls if c[:2] == ('pr', 'edit')]), ('none', []), v)
            return
        can = self.enabled(v)
        if up.kind == 'none':
            self.assertFalse(can & {'BaseTakesMain', 'TopTakesBase'}, f'{v}: the model moves on ({can}), the code does nothing')
            return
        want = 'BaseClosed' if up.kind == 'retarget' and v['base'] == 'closed' else KIND[up.kind]
        if v['base'] != 'open':      # the base left the stack before this tick saw it: the retarget the model made with that step
            self.assertEqual(up.kind, 'retarget', v)
            self.assertEqual(up.artifacts, {'stack-retargeted': '1'})
            return
        self.assertIn(want, can, f'{v}: the code did {up.kind}, the model allows {can}')

    def worker_done_follows_the_guard(self, v):
        """worker-done refuses (scope bleed) exactly where the proposed WorkerDone guard forbids opening the PR."""
        if v['top'] != 'building':
            return
        allowed = v['retargeted'] or v['topHas'] <= v['baseHas']
        self.assertEqual(self.world.bleed(v), not allowed, v)

    def landed_says_done_where_the_model_does(self, v, action, w):
        """prs.landed on the merged PR: on main (the task's merge) exactly when the model marks the task done."""
        into = 'base' if action == 'TopMergesIntoBase' or v['top'] == 'inBase' else 'main'
        reached = into == 'main' or action == 'BaseMerges'          # the base's merge brings the PR's head to main
        answers = {'pr': json.dumps({'state': 'MERGED', 'mergedAt': 't', 'mergedBy': {'login': 'o'}, 'baseRefName': into,
                                     'headRefOid': 'h' * 40}),
                   'api': json.dumps({'status': 'behind' if reached else 'diverged'})}
        old = prs.gh
        prs.gh = lambda *args: answers['pr'] if args[0] == 'pr' else answers['api']
        try:
            got = prs.landed('acme/app', 688)
        finally:
            prs.gh = old
        self.assertEqual(got['on_main'], w['done'], (v, action, w))

    def replay(self, v, action, w):
        if action in ('BaseTakesMain', 'TopTakesBase'):
            self.upkeep_is_a_model_step(v)
        elif action in ('BaseMerges', 'BaseClosed'):
            self.upkeep_is_a_model_step({**v, 'base': w['base']})
            if action == 'BaseMerges' and v['top'] == 'inBase':
                self.landed_says_done_where_the_model_does(v, action, w)
        elif action == 'WorkerDone':
            self.worker_done_follows_the_guard(v)
        elif action in ('TopMergesIntoBase', 'TopMerges'):
            self.landed_says_done_where_the_model_does(v, action, w)

    def test_b_every_step_of_the_model_replays_through_the_code(self):
        states = self.model['states']
        seen = set()
        for s in self.model['steps']:
            v, w = states[s['from']], states[s['to']]
            seen.add(s['action'])
            with self.subTest(action=s['action'], state=v):
                self.replay(v, s['action'], w)
        self.assertTrue(set(REPLAYED) <= seen, f'the model has no step of {set(REPLAYED) - seen}: the replay would test nothing there')

    def test_b_every_path_replays_through_the_code(self):
        self.assertTrue(set(REPLAYED) <= {p['covers'] for p in self.paths}, 'paths.json has a path to every replayed action')
        for p in self.paths:
            for before, step in zip(p['steps'], p['steps'][1:]):
                with self.subTest(covers=p['covers'], action=step['action']):
                    self.replay(before['state'], step['action'], step['state'])

    def test_b_worker_done_refuses_every_bleeding_state_of_todays_flow(self):
        """Today's flow reaches the states #688 was in (the top took main past its base); worker-done refuses each one."""
        _, out, printed = check('today.cfg')
        today = json.loads((out / 'model.json').read_text())
        states = today['states'].values() if isinstance(today['states'], dict) else today['states']
        bleeding = [v for v in states if v['top'] == 'building' and not v['retargeted'] and v['topHas'] > v['baseHas']]
        self.assertTrue(bleeding, printed)
        for v in bleeding:
            with self.subTest(state=v):
                self.worker_done_follows_the_guard(v)


if __name__ == '__main__':
    unittest.main()
