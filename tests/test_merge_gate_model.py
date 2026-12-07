"""#709 (ADR 0031): the merge gate while main moves, docs/models/merge-gate/MergeGate.tla, checked with the statechart skill and tied to
the code.

  - TLC: with the pre-merge check (proposed.cfg) "no merge is tried on a conflicting head" and "only the owner's Merge merges" hold;
    without it (today.cfg) the first breaks. The owner's Merge is taken at any time and stands through every update (owner, 7 Dec 2026).
    With GitHub's branch update before the implementor (#758, ADR 0035) "no build round without a real overlap" holds too; without the
    update (before-update.cfg) it breaks in 3 steps;
  - (a) every function that writes the merge gate's modelled state (the owner's Merge, a conflict hand-back, the merge, the page's
    Merge off and back on, GitHub's mergeable read) is an action's handler or an `outside` line, and every handler exists;
  - (b) every path of paths.json, and today's bug path, replays through bin/dispatch with the fake gh answering MERGEABLE or
    CONFLICTING: one model step is one real event (main moves, a tick, the owner's click on the page, the worker's push), and the code
    must end where the model does, or a few dispatcher steps further on (one tick runs several), and never take a Merge click on a
    conflict a tick has seen.
  - sf#805: the merge reads the repo's required check on the head (CHECKS): "no merge without a green check" holds with it and breaks
    without it (before-checks.cfg) in 3 steps, carehub PR #1199's path; the replays drive the fake gh's status rollup through the
    model's ci (running, green, failed, down).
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
from dispatcher import merge  # noqa: E402
from test_dispatch_merge import CHECK, DIFF, block, check, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402
from test_lifecycle_model import STATECHART, tools  # noqa: E402

MODEL = ROOT / 'docs' / 'models' / 'merge-gate'
WRITES = (r"ledger\.record_approval\(task, 'merge'|CONFLICT_NOTE|merge\.run\(|merge\.mergeable\(|merge\.update_branch\("
          r"|reviewsession\.(hold|repin)\(|ledger\.finish\(|merge\.CHECKS_FAILED_NOTE|merge\.required_check\(|'ci-down'")
DISPATCHER_STEPS = ('Verified', 'GitHubUpdates', 'TickSeesConflict', 'TryMerge', 'TickSeesFailedCheck', 'TickSeesCIDown', 'Done')   # what one tick of the code may run several of
PHASE = {'verify': 'verifying', 'merge-gate': 'waiting', 'build': 'updating', 'done': 'merged'}
CI = {'running': [check('IN_PROGRESS')], 'green': [check('COMPLETED', 'SUCCESS')], 'failed': [check('COMPLETED', 'FAILURE')],
      'down': [check('QUEUED', minutes_ago=45)]}         # the fake gh's status rollup for each value of the model's ci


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
        held = printed.split('## Rules that hold')[1]
        self.assertIn('NoMergeTriedOnConflict', held)
        self.assertIn('MergedOnlyOnMerge', held)
        code, _, printed = checked('today')
        self.assertIn('## NoMergeTriedOnConflict breaks', printed)
        self.assertIn('NoBuildRoundWithoutOverlap', held)
        code, _, printed = checked('before-update')
        self.assertIn('## NoBuildRoundWithoutOverlap breaks', printed)
        self.assertIn('The shortest path has 3 steps', printed)

    def test_no_merge_without_a_green_check_holds_with_the_read_and_breaks_without_it(self):
        code, _, printed = checked('proposed')
        self.assertIn('NoMergeWithoutGreenCheck', printed.split('## Rules that hold')[1])
        code, _, printed = checked('before-checks')
        broke = printed.split('## NoMergeWithoutGreenCheck breaks')[1].split('## Rules that hold')[0]
        self.assertIn('The shortest path has 3 steps', broke)      # carehub PR #1199: verified, the owner's Merge, merged on queued checks
        self.assertIn('the merge runs', broke)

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
        cls.bug = [p for p in json.loads((today / 'paths.json').read_text()) if p['kind'] != 'action']   # unused: kept for the chart

    def setUp(self):
        super().setUp()
        import yaml
        data = yaml.safe_load(self.config.read_text())
        data['required_checks'] = {REPO: CHECK}
        self.config.write_text(yaml.safe_dump(data))

    def start(self):
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})]),
                  prs={'12': {**pr(), 'checks': CI['running'], 'checks_on_new_head': CI['running']}})
        self.critic_decided()           # small: verify passes on the critic decision (the model's Verified)
        self.heads, self.seen = 0, False

    def set_pr(self, **fields):
        db = self.db()
        db['prs']['12'].update(fields)
        self.state_file.write_text(json.dumps(db))

    def code_state(self):
        step = next(l[5:] for l in self.labels() if l.startswith('step:'))
        phase = PHASE[step]
        if step == 'build':     # back at build for a failed required check (sf#805), not for main
            moves = [c['body'] for c in self.db()['issues'][0]['comments'] if c['body'].startswith('dispatch: ') and '-> build' in c['body']]
            phase = 'fixing' if moves and merge.CHECKS_FAILED_NOTE in moves[-1] else phase
        return {'phase': phase, 'approved': 'approved:merge' in self.labels()}

    def ticked(self):
        """A dispatcher run happened: from now on, a conflict GitHub reports is one a tick has seen."""
        if self.db()['prs']['12'].get('mergeable') == 'CONFLICTING':
            self.seen = True

    def act(self, action, state=None):
        state = state or {'ci': 'running'}
        if action == 'MainMoves':       # GitHub's branch update conflicts exactly when the model says the overlap is real (#758)
            self.set_pr(mergeable='CONFLICTING', update='conflict' if state.get('overlap', True) else 'ok')
            self.seen = False
        elif action in DISPATCHER_STEPS and action != 'Done':
            self.assertEqual(self.run_cli('tick').returncode, 0)
            self.ticked()
        elif action == 'OwnerMerge':
            known = self.seen
            ships = len(self.calls('gh', 'pr', 'merge'))
            done = self.run_cli('review-answer', f'{REPO}#7', '--head', self.db()['prs']['12']['head'], '--choice', 'merge', '--note', '')
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)     # Merge is always taken (owner, 7 Dec 2026)
            self.assertIn('approved:merge', self.labels())
            if known:                     # NoMergeTriedOnConflict on the code: a click on a known conflict merges nothing yet
                self.assertEqual(len(self.calls('gh', 'pr', 'merge')), ships)
            self.ticked()
        elif action in ('CIEnds', 'CIStalls', 'CIRecovers'):     # GitHub's runner: the head's rollup becomes the model's ci
            self.set_pr(checks=CI[state['ci']])
        elif action in ('WorkerUpdates', 'WorkerFixes'):    # the build worker pushes a new head: main merged, or the failed check fixed
            self.heads += 1
            self.set_pr(head=f'{self.heads:x}' * 40, diff=DIFF, mergeable='MERGEABLE', checks=CI['running'])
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

    def test_b_a_merge_on_a_known_conflict_is_kept_and_merges_after_the_update(self):
        # owner, 7 Dec 2026: Merge stays on while the PR is updated with main and merges once the update lands
        self.start()
        self.act('Verified')
        self.set_pr(mergeable='CONFLICTING')
        self.act('TickSeesConflict')
        self.assertIn('step:build', self.labels())
        self.act('OwnerMerge')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.act('WorkerUpdates')
        self.set_pr(checks=CI['green'])     # sf#805: the new head's required check passes
        for _ in range(3):
            self.run_cli('tick')
        self.assertIn('step:done', self.labels())

if __name__ == '__main__':
    unittest.main()
