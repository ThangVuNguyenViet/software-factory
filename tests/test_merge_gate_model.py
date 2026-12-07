"""#709 (ADR 0031): the merge gate while main moves, docs/models/merge-gate/MergeGate.tla, checked with the statechart skill and tied to
the code.

  - TLC: with the pre-merge check and GitHub's branch update (proposed.cfg) "no Merge click lands on a conflict a tick has already
    seen" and "no build round without a real overlap" (#758, ADR 0035) hold; without the check (today.cfg) the first breaks in 4 steps,
    without the branch update (before-update.cfg) the second breaks in 3;
  - (a) every function that writes the merge gate's modelled state (the owner's Merge, a conflict hand-back, the merge, the page's
    Merge off and back on, GitHub's mergeable read) is an action's handler or an `outside` line, and every handler exists;
  - (b) every path of paths.json, and today's bug path, replays through bin/dispatch with the fake gh answering MERGEABLE or
    CONFLICTING: one model step is one real event (main moves, a tick, the owner's click on the page, the worker's push), and the code
    must end where the model does, or a few dispatcher steps further on (one tick runs several), and never take a Merge click on a
    conflict a tick has seen.
TLC needs Java and tla2tools.jar (~/.dsh/tools on the Mac and brother-vm; JAVA and TLA2TOOLS override them)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_merge import DIFF, block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402
from test_lifecycle_model import STATECHART, tools  # noqa: E402

MODEL = ROOT / 'docs' / 'models' / 'merge-gate'
WRITES = (r"ledger\.record_approval\(task, 'merge'|CONFLICT_NOTE|merge\.run\(|merge\.mergeable\(|merge\.update_branch\("
          r"|reviewsession\.(hold|repin)\(|ledger\.finish\(")
DISPATCHER_STEPS = ('Verified', 'GitHubUpdates', 'TickSeesConflict', 'TryMerge', 'Done')      # what one tick of the code may run several of
PHASE = {'verify': 'verifying', 'merge-gate': 'waiting', 'build': 'updating', 'done': 'merged'}


def checked(cfg):
    """Run the statechart command once per config; (exit code, out folder, printed)."""
    cache = checked.__dict__.setdefault('runs', {})
    if cfg not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the merge-gate model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix=f'merge-gate-{cfg}-')) / 'chart'
        env = dict(os.environ, TLA2TOOLS=str(jar), JAVA=java)
        done = subprocess.run([str(STATECHART), str(MODEL / 'MergeGate.tla'), '--config', str(MODEL / f'{cfg}.cfg'), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        cache[cfg] = (done.returncode, out, done.stdout + done.stderr)
    return cache[cfg]


class MergeGateModel(unittest.TestCase):
    def test_the_rule_holds_with_the_check_and_breaks_without_it(self):
        code, _, printed = checked('proposed')
        self.assertEqual(code, 0, printed)
        self.assertIn('NoMergeClickOnKnownConflict', printed.split('## Rules that hold')[1])
        code, _, printed = checked('today')
        self.assertIn('## NoMergeClickOnKnownConflict breaks', printed)
        self.assertIn('The shortest path has 4 steps', printed)
        code, _, printed = checked('before-update')
        self.assertIn('## NoBuildRoundWithoutOverlap breaks', printed)
        self.assertIn('The shortest path has 3 steps', printed)
        self.assertIn('NoBuildRoundWithoutOverlap', checked('proposed')[2].split('## Rules that hold')[1])

    def test_a_every_function_that_moves_the_merge_gate_is_in_the_model(self):
        _, out, printed = checked('proposed')
        done = subprocess.run([str(STATECHART), 'handlers', str(out / 'model.json'), '--root', str(ROOT), '--writes', WRITES,
                               'bin/dispatch', 'dispatcher/merge.py', 'dispatcher/reviewsession.py'], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class Replay(Dispatch):
    """One model path through the real dispatcher. The world: the issue's labels, the PR's head and GitHub's mergeable answer."""

    @classmethod
    def setUpClass(cls):
        code, out, printed = checked('proposed')
        assert code == 0, printed
        cls.model = json.loads((out / 'model.json').read_text())
        cls.paths = json.loads((out / 'paths.json').read_text())
        _, today, _ = checked('today')
        cls.bug = [p for p in json.loads((today / 'paths.json').read_text()) if p['kind'] != 'action']

    def start(self):
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})]),
                  prs={'12': pr()})
        self.critic_decided()           # small: verify passes on the critic decision (the model's Verified)
        self.heads, self.seen = 0, False

    def set_pr(self, **fields):
        db = self.db()
        db['prs']['12'].update(fields)
        self.state_file.write_text(json.dumps(db))

    def code_state(self):
        step = next(l[5:] for l in self.labels() if l.startswith('step:'))
        return {'phase': PHASE[step], 'approved': 'approved:merge' in self.labels()}

    def ticked(self):
        """A dispatcher run happened: from now on, a conflict GitHub reports is one a tick has seen."""
        if self.db()['prs']['12'].get('mergeable') == 'CONFLICTING':
            self.seen = True

    def act(self, action, state=None):
        if action == 'MainMoves':       # GitHub's branch update conflicts exactly when the model says the overlap is real
            self.set_pr(mergeable='CONFLICTING', update='conflict' if state and state['overlap'] else 'ok')
            self.seen = False
        elif action in DISPATCHER_STEPS and action != 'Done':
            self.assertEqual(self.run_cli('tick').returncode, 0)
            self.ticked()
        elif action == 'OwnerMerge':
            known = self.seen
            done = self.run_cli('review-answer', f'{REPO}#7', '--head', self.db()['prs']['12']['head'], '--choice', 'merge', '--note', '')
            if done.returncode == 0:      # NoMergeClickOnKnownConflict, on the code: no click is taken on a conflict a tick has seen
                self.assertFalse(known, 'the page took a Merge click on a conflict a tick had already seen')
            self.ticked()
        elif action == 'WorkerUpdates':     # the build worker merges main, resolves and pushes; the PR's own change is the same
            self.heads += 1
            self.set_pr(head=f'{self.heads:x}' * 40, diff=DIFF, mergeable='MERGEABLE')
            self.seen = False
            self.evidenced()
            done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(self.run_cli('tick').returncode, 0)     # the dispatcher reads the report: build -> verify
            self.ticked()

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
        return [{'phase': self.model['states'][i]['phase'], 'approved': self.model['states'][i]['approved']} for i in seen]

    def replay(self, path, check_states=True):
        self.start()
        ahead = False
        for step in path['steps'][1:]:
            if ahead and step['action'] in ('OwnerMerge',) + DISPATCHER_STEPS:
                if step['action'] == 'OwnerMerge':
                    self.act('OwnerMerge')        # the code is past the model here: the click must be refused or harmless
                continue
            self.act(step['action'], step['state'])
            got = self.code_state()
            if check_states:
                self.assertIn(got, self.reach(step['state']), f'after {step["action"]}')
            ahead = got['phase'] != step['state']['phase']

    def test_b_every_path_of_the_model_replays_through_the_code(self):
        self.assertEqual({p['covers'] for p in self.paths if p['kind'] == 'action'}, set(self.model['actions']), 'one path per action')
        for path in self.paths:
            with self.subTest(path=path['covers']):
                self.replay(path)

    def test_b_todays_bug_path_cannot_happen_in_the_code(self):
        # today.cfg: another PR merges, the head is verified, a tick runs, the owner clicks Merge on a conflict the tick has seen
        self.assertEqual(len(self.bug), 1)
        self.assertEqual([s['action'] for s in self.bug[0]['steps'][1:]], ['MainMoves', 'Verified', 'TickSeesConflict', 'OwnerMerge'])
        for overlap in (True, False):
            with self.subTest(overlap=overlap):
                path = {**self.bug[0], 'steps': [{**s, 'state': {**s['state'], 'overlap': overlap}} for s in self.bug[0]['steps']]}
                self.replay(path, check_states=False)
                if overlap:
                    self.assertIn('step:build', self.labels())        # the tick handed it back; the click was refused
                    self.assertNotIn('approved:merge', self.labels())
                    self.assertEqual(self.calls('ship'), [])
                else:       # #758: GitHub updated the branch first; the click lands on the updated head, which has no conflict
                    self.assertEqual(self.calls('ship'), [['ship', 'merge', '12', '--commit', 'e' * 40, '--repo', REPO]])
                    self.assertEqual(self.calls('orca', 'orchestration', 'send'), [])


if __name__ == '__main__':
    unittest.main()
