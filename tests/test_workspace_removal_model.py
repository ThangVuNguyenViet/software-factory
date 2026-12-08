"""A task's workspace, worker and owner page, models/workspace/Workspace.tla (sf#691, ADR 0030), checked with the statechart skill
(TLA+ and TLC) and tied to the removal code (sf#701):

  - Workspace.cfg (the proposed flow) holds the owner's three rules; today.cfg breaks WorkspaceKeptWhileOpen by the path sf#656 took;
  - (a) every function that removes a worktree (`'worktree', 'rm'` / `'worktree', 'remove'`) is an action's handler or an `outside`
    line, and every handler exists;
  - (b) the code decides what the model does, in every model state: the cleanup (libexec/wt-cap#judge) removes the workspace exactly
    where the model has a WtCapRemoves step, and the hand-sweep hook (hooks/claude/git-guardrail, through wt-cap --open-task) lets a
    removal run exactly where the model has a SweepRemoves step. Every path of paths.json replays its removal steps through the code,
    and today's bug path for WorkspaceKeptWhileOpen is refused by it.
The page keeper's and resume's actions (sf#691 tickets 1 and 3) are replayed by their own tickets. A real clean, pushed worktree per
model state; gh is a fake that answers the issue's state and the branch's merged PR."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from test_lifecycle_model import STATECHART, tools  # noqa: E402

MODEL = ROOT / 'models' / 'workspace'
WT_CAP = ROOT / 'libexec' / 'wt-cap'
GUARDRAIL = ROOT / 'hooks' / 'claude' / 'git-guardrail'
WRITES = r"'worktree', '(rm|remove)'"
FAKE_GH = '''#!/bin/sh
if [ "$1" = issue ]; then
  for n in $OPEN_ISSUES; do [ "$n" = "$3" ] && { echo '{"state":"OPEN"}'; exit 0; }; done
  echo '{"state":"CLOSED"}'; exit 0
fi
case "$*" in *"--head $MERGED_BRANCH "*) echo '[{"number":1}]';; *) echo "[]";; esac
'''


def check(config):
    """Run the statechart command on one config, once per test run; (exit code, out folder, printed)."""
    if config not in check.runs:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the workspace model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix='workspace-')) / config
        env = dict(os.environ, TLA2TOOLS=str(jar), JAVA=java, STATECHART_MAX_STATES='5000')
        done = subprocess.run([str(STATECHART), str(MODEL / 'Workspace.tla'), '--config', str(MODEL / f'{config}.cfg'), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        check.runs[config] = (done.returncode, out, done.stdout + done.stderr)
    return check.runs[config]


check.runs = {}


def git(cwd, *a):
    subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a], cwd=cwd, check=True, capture_output=True)


class WorkspaceModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.out, cls.printed = check('Workspace')
        cls.model = json.loads((cls.out / 'model.json').read_text()) if (cls.out / 'model.json').exists() else None
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(os.path.realpath(cls.tmp.name))
        remote, repo = t / 'o' / 'remote.git', t / 'repo'      # origin .../o/remote.git: its tasks are o/remote#<n>
        git(t, 'init', '--bare', '-b', 'main', str(remote))
        git(t, 'clone', str(remote), str(repo))
        git(repo, 'checkout', '-b', 'main')
        (repo / 'a').write_text('a')
        git(repo, 'add', '.')
        git(repo, 'commit', '-m', 'init')
        git(repo, 'push', '-u', 'origin', 'main')
        cls.repo, cls.wt = repo, t / 'remote-7-grill'          # the task's workspace: clean and pushed, so only its task decides
        git(repo, 'worktree', 'add', '-b', 'remote-7-grill', str(cls.wt))
        git(cls.wt, 'push', '-u', 'origin', 'remote-7-grill')
        gh = t / 'gh'
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        cls.gh = gh
        cls.wtcap = SourceFileLoader('wt_cap', str(WT_CAP)).load_module()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.assertEqual(self.code, 0, self.printed)
        self.assertIsNotNone(self.model, self.printed)

    def env(self, v):
        """The fake GitHub for model state v: issue #7 open while the task is, the branch's PR merged once the doc PR is."""
        return {'WT_CAP_GH': str(self.gh), 'WT_CAP_ORCA': shutil.which('false'), 'OPEN_ISSUES': '7' if v['task'] == 'open' else '',
                'MERGED_BRANCH': 'remote-7-grill' if v['docpr'] == 'merged' else ''}

    def cleanup_removes(self, v):
        """What the cleanup decides for a workspace in model state v: True when libexec/wt-cap#judge lets it go."""
        saved = dict(os.environ)
        os.environ.update(self.env(v))
        self.wtcap.STATES.clear()
        try:
            return self.wtcap.judge(str(self.repo), str(self.wt), 'remote-7-grill', 'origin/main', repos=['o/remote']) is None
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def sweep_runs(self, v):
        """What the hook decides for an agent's `orca worktree rm` of the workspace in model state v: True when it lets it run."""
        payload = json.dumps({'tool_input': {'command': f'orca worktree rm --worktree path:{self.wt}'}, 'cwd': str(self.repo)})
        env = {k: val for k, val in os.environ.items() if k != 'GUARDRAIL_WT_CAP'}
        done = subprocess.run([str(GUARDRAIL)], input=payload, capture_output=True, text=True, env={**env, **self.env(v)})
        self.assertIn(done.returncode, (0, 2), done.stderr)
        return done.returncode == 0

    def enabled(self, sid, action):
        return any(s['from'] == sid and s['action'] == action for s in self.model['steps'])

    def test_the_owners_rules_hold_on_the_proposed_flow(self):
        held = self.printed.split('## Rules that hold')[1]
        for rule in ('WorkspaceKeptWhileOpen', 'PageComesBack', 'AnswerIsHeard', 'NoDeadlock'):
            self.assertIn(rule, held)
        self.assertTrue(self.model['complete'], 'model.json holds every state, so the checks below see all of it')

    def test_todays_flow_removes_an_open_tasks_workspace_after_its_doc_pr_merges(self):
        code, out, printed = check('today')
        self.assertIn('## WorkspaceKeptWhileOpen breaks', printed)
        bug = next(p for p in json.loads((out / 'paths.json').read_text()) if p['kind'] == 'rule' and p['covers'] == 'WorkspaceKeptWhileOpen')
        self.assertEqual([s['action'] for s in bug['steps'][1:]], ['DocMerges', 'WtCapRemoves'])
        before = bug['steps'][-2]['state']        # sf#656: task open, its design doc PR merged
        self.assertFalse(self.cleanup_removes(before), 'the code refuses the step that broke the rule')

    def test_a_every_function_that_removes_a_worktree_is_in_the_model(self):
        done = subprocess.run([str(STATECHART), 'handlers', str(self.out / 'model.json'), '--root', str(ROOT), '--spec',
                               str(MODEL / 'Workspace.tla'), '--writes', WRITES, 'libexec/wt-cap', 'libexec/ui_baseline.py',
                               'loop/scripts/after_merge.py', 'bin/dispatch', 'dispatcher'], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_b_the_cleanup_removes_exactly_where_the_model_does(self):
        seen = {}
        for sid, v in self.model['states'].items():
            if v['ws'] != 'present':
                continue
            key = (v['task'], v['docpr'])
            if key not in seen:
                seen[key] = self.cleanup_removes(v)
            with self.subTest(state=v):
                self.assertEqual(seen[key], self.enabled(sid, 'WtCapRemoves'))
        self.assertEqual(len(seen), 4, 'the decision is replayed for open and closed tasks, with and without a merged PR')

    def test_b_the_hook_lets_a_hand_sweep_run_exactly_where_the_model_does(self):
        seen = {}
        for sid, v in self.model['states'].items():
            if v['ws'] != 'present' or v['worker'] != 'gone':
                continue
            if v['task'] not in seen:
                seen[v['task']] = self.sweep_runs(v)
            with self.subTest(state=v):
                self.assertEqual(seen[v['task']], self.enabled(sid, 'SweepRemoves'))
        self.assertEqual(set(seen), {'open', 'closed'})

    def test_b_every_path_of_the_model_replays_its_removals_through_the_code(self):
        paths = json.loads((self.out / 'paths.json').read_text())
        self.assertEqual({p['covers'] for p in paths if p['kind'] == 'action'}, set(self.model['actions']), 'one path per action')
        replayed = 0
        for path in paths:
            for before, after in zip(path['steps'], path['steps'][1:]):
                decide = {'WtCapRemoves': self.cleanup_removes, 'SweepRemoves': self.sweep_runs}.get(after['action'])
                if decide:
                    with self.subTest(path=path['covers'], action=after['action']):
                        self.assertTrue(decide(before['state']))
                        self.assertEqual(after['state']['ws'], 'removed')
                    replayed += 1
        self.assertGreaterEqual(replayed, 2)


if __name__ == '__main__':
    unittest.main()
