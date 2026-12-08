"""sf#878 (ADR 0044): the merge gate and the required check, docs/models/required-check/RequiredCheck.tla, checked with the statechart skill
and tied to the code.

  - TLC: the proposed configs hold all four rules (no merge without a green check or the owner's word, only his Merge merges, no build
    round for a CI outage, CI down said once); today.cfg breaks NoMergeWithoutGreenCheck and pr817.cfg breaks NoBuildRoundForCIOutage
    (tests/test_model_red_twins.py runs the red twins of every rule);
  - (a) every function that writes the modelled state (the check's read and its hand-back, CI down, the owner's answer, the baseline
    commit, the merge) is an action's handler, and every handler exists;
  - (b) every path of the proposed config's paths.json replays through bin/dispatch, the fake gh answering the head's status rollup and
    GitHub's jobs API: one model step is one real event (the check runs, stalls, is cancelled, a tick, the owner's click, the worker's
    push), and the code must end where the model does, or a few dispatcher steps further on;
  - a mutation of bin/dispatch (the merge ignores a non-green verdict) turns a replay red, so the replays can fail.
TLC needs Java and tla2tools.jar (~/.dsh/tools on the Mac and brother-vm; JAVA and TLA2TOOLS override them)."""

import json
import os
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
from dispatcher import askpage, ledger  # noqa: E402
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_required_check import CHECK, check, outage  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402
from test_lifecycle_model import STATECHART, tools  # noqa: E402

MODEL = ROOT / 'docs' / 'models' / 'required-check'
WRITES = (r"merge\.required_check\(|merge\.down_since\(|merge\.promote_baseline\(|merge\.run\(|ledger\.CHECKS_FAILED_NOTE|ci_down_key\("
          r"|unchecked_key\(|baseline_key\(")
DISPATCHER_STEPS = ('TickSeesFailed', 'TickSeesDown', 'Promote', 'TryMerge', 'Done')     # what one tick of the code may run several of
PHASE = {'merge-gate': 'waiting', 'build': 'fixing', 'verify': 'fixing', 'done': 'merged'}
SEEN = ('phase', 'approved', 'said', 'promoted', 'unchecked')
MUTANT = ("            if checks != 'green' and not (checks == 'down' and task.artifacts.get(unchecked_key(task.head))):",
          "            if checks == 'wait':")


def checked(cfg):
    """Run the statechart command once per config; (exit code, out folder, printed)."""
    cache = checked.__dict__.setdefault('runs', {})
    if cfg not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the required-check model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix=f'required-check-{cfg}-')) / 'chart'
        env = dict(os.environ, TLA2TOOLS=str(jar), JAVA=java)
        done = subprocess.run([str(STATECHART), str(MODEL / 'RequiredCheck.tla'), '--config', str(MODEL / f'{cfg}.cfg'), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        cache[cfg] = (done.returncode, out, done.stdout + done.stderr)
    return cache[cfg]


class RequiredCheckModel(unittest.TestCase):
    def test_the_rules_hold_as_proposed_and_break_today_and_as_pr_817_built_them(self):
        for cfg in ('proposed', 'proposed-noui'):
            code, _, printed = checked(cfg)
            self.assertEqual(code, 0, printed)
            held = printed.split('## Rules that hold')[1]
            for rule in ('NoMergeWithoutGreenCheck', 'MergedOnlyOnMerge', 'NoBuildRoundForCIOutage', 'CIDownSaidOnce'):
                self.assertIn(rule, held, cfg)
        self.assertIn('## NoMergeWithoutGreenCheck breaks', checked('today')[2])
        self.assertIn('## NoBuildRoundForCIOutage breaks', checked('pr817')[2])

    def test_a_every_function_that_moves_the_merge_gate_s_check_is_in_the_model(self):
        _, out, printed = checked('proposed')
        done = subprocess.run([str(STATECHART), 'handlers', str(out / 'model.json'), '--root', str(ROOT), '--writes', WRITES,
                               'bin/dispatch', 'dispatcher/merge.py'], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class Replay(Dispatch):
    """One model path through the real dispatcher. The world: the issue's labels, the PR's head and its status rollup."""

    @classmethod
    def setUpClass(cls):
        code, out, printed = checked('proposed')
        assert code == 0, printed
        cls.model = json.loads((out / 'model.json').read_text())
        cls.paths = json.loads((out / 'paths.json').read_text())

    def setUp(self):
        super().setUp()
        import yaml
        data = yaml.safe_load(self.config.read_text())
        data['required_checks'] = {REPO: CHECK}
        self.config.write_text(yaml.safe_dump(data))

    def start(self):
        """The model's start: a UI PR at the merge gate (proposed.cfg: UI = TRUE), its prototype approved, its check running."""
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:prototype'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page',
                                                                     'design-check': 'validate=ok look=3 widths'})]),
                  prs={'12': {**pr(files=('src/Export.tsx',)), 'checks': [check('IN_PROGRESS')]}})
        self.heads = 0

    def update(self, **pr_fields):
        db = self.db()
        db['prs']['12'].update(pr_fields)
        self.state_file.write_text(json.dumps(db))

    def head(self):
        return self.db()['prs']['12']['head']

    def tick(self):
        """One dispatcher run; a baseline it pushes is a new head whose check starts running (the model's Promote)."""
        self.heads += 1
        db = self.db()
        db.update(baseline_head=f'{self.heads:x}'.rjust(40, 'c'), checks_on_new_head=[check('IN_PROGRESS')])
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def world(self, ci):
        """The check on the PR's current head as the model's `ci` says."""
        if ci == 'running':
            self.update(checks=[check('IN_PROGRESS')])
        elif ci == 'green':
            self.update(checks=[check('COMPLETED', 'SUCCESS')])
        elif ci == 'failed':
            self.update(checks=[check('COMPLETED', 'FAILURE', name='Lint ratchet', job=905), check('COMPLETED', 'FAILURE')])
        elif ci == 'down':       # queued five hours: CI down, and long enough for the 4-hour ask
            self.update(checks=[check('QUEUED', minutes_ago=5 * 60, name='Typecheck and changed tests'), check('QUEUED', minutes_ago=5 * 60)])
        elif ci == 'outage':     # carehub #1241: GitHub cancelled the queued jobs, the summing check says failure
            self.update(checks=outage())
            db = self.db()
            db['job_steps'] = {'147222058413': 3}
            self.state_file.write_text(json.dumps(db))

    def code_state(self):
        labels = self.labels()
        arts = ledger.parse_block(self.db()['issues'][0]['comments'])[1]
        head = self.head()[:12]
        return {'phase': PHASE[next(l[5:] for l in labels if l.startswith('step:'))], 'approved': 'approved:merge' in labels,
                'said': 1 if arts.get(f'ci-down-{head}') else 0, 'promoted': bool(arts.get(f'baseline-{head}')),
                'unchecked': bool(arts.get(f'ci-unchecked-{head}'))}

    def answer_unchecked(self):
        asks = [a for a in askpage.open_asks(self.home) if a.get('kind') == 'ci-unchecked']
        if not asks:            # the page opens on a tick once CI has been down four hours (the model's step is the owner's answer)
            self.tick()
            asks = [a for a in askpage.open_asks(self.home) if a.get('kind') == 'ci-unchecked']
        self.assertEqual(len(asks), 1, asks)
        from test_dispatch_tick_now import load_dispatch
        mod = load_dispatch()
        env = {'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file), 'GOD_STATE_DIR': str(self.root / 'godstate')}
        with mock.patch.dict(os.environ, env):
            got = mod.answer_ask(mod.steps.load_config(str(self.config)), self.home, asks[0]['id'], 'Merge without the check', '')
        self.assertTrue(got.get('ok'), got)

    def act(self, action, state):
        if action in ('CIEnds', 'CIStalls', 'CICancels', 'CIRecovers'):
            self.world(state['ci'])
        elif action == 'OwnerMerge':
            done = self.run_cli('review-answer', f'{REPO}#7', '--head', self.head(), '--choice', 'merge', '--note', '')
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        elif action == 'OwnerMergesUnchecked':
            self.answer_unchecked()
        elif action == 'WorkerFixes':       # the build worker fixes the cause and pushes; the new head's check runs
            self.heads += 1
            self.update(head=f'{self.heads:x}'.rjust(40, 'f'), diff=pr()['diff'].replace('x = 2', f'x = {self.heads + 2}'),
                        checks=[check('IN_PROGRESS')])
            self.critic_decided()
            self.evidenced()
            done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
            self.assertEqual(done.returncode, 0, done.stderr)
            self.tick()                     # the dispatcher reads the report: build -> verify -> merge-gate
        elif action in DISPATCHER_STEPS and action != 'Done':
            self.tick()

    def reach(self, state):
        """The model states a few dispatcher steps lead to from `state` (one tick of the code may run several)."""
        ids = [k for k, v in self.model['states'].items() if v == state]
        seen, todo = set(ids), list(ids)
        while todo:
            sid = todo.pop()
            for s in self.model['steps']:
                if s['from'] == sid and s['action'] in DISPATCHER_STEPS and s['to'] not in seen:
                    seen.add(s['to'])
                    todo.append(s['to'])
        return [{k: self.model['states'][i][k] for k in SEEN} for i in seen]

    def replay(self, path):
        self.start()
        for step in path['steps'][1:]:
            self.act(step['action'], step['state'])
            self.assertIn(self.code_state(), self.reach(step['state']), f'after {step["action"]} on the path to {path["covers"]}')

    def test_b_every_path_of_the_model_replays_through_the_code(self):
        self.assertEqual({p['covers'] for p in self.paths if p['kind'] == 'action'}, set(self.model['actions']), 'one path per action')
        for path in self.paths:
            with self.subTest(path=path['covers']):
                self.replay(path)

    def test_b_a_mutation_that_merges_on_a_non_green_check_turns_a_replay_red(self):
        source = (ROOT / 'bin' / 'dispatch').read_text()
        self.assertEqual(source.count(MUTANT[0]), 1, 'the mutated line moved: update MUTANT')
        mutant = Path(tempfile.mkdtemp(prefix='required-check-mutant-'))
        self.addCleanup(subprocess.run, ['rm', '-rf', str(mutant)])
        for entry in ROOT.iterdir():
            if entry.name != 'bin':
                (mutant / entry.name).symlink_to(entry)
        (mutant / 'bin').mkdir()
        (mutant / 'bin' / 'dispatch').write_text(source.replace(*MUTANT))
        path = next(p for p in self.paths if p['covers'] == 'OwnerMergesUnchecked')
        with mock.patch.object(test_dispatch_tracer, 'ROOT', mutant):
            with self.assertRaises(AssertionError):
                self.replay(path)


if __name__ == '__main__':
    unittest.main()
