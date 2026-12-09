"""The workspace guard, models/guard/Guard.tla (sf#744), checked with the statechart skill (TLA+ and TLC) and tied to the code:

  - Guard.cfg (the fix) holds WorkspaceKeptWhileOpen and CleanupKeepsUnpushed; today.cfg (main after sf#701) breaks both;
  - (a) every function that removes a worktree (`'worktree', 'rm'` / `'worktree', 'remove'`, and the hooks' readers of those commands)
    is an action's handler or an `outside` line, and every handler exists;
  - (b) the code decides what the model does, in every model state: the hook (hooks/claude/git-guardrail, through the real
    libexec/wt-cap --open-task and a fake Orca) lets a removal run exactly where the model has a HookAllows step, and the cleanup
    (libexec/wt-cap --save-leftovers) removes a closed task's workspace exactly where the model has a Cleanup step. Every path of
    paths.json replays its hook and cleanup steps through the code, and today's two bug paths are refused by it.
TLC needs Java and tla2tools.jar (see tests/test_lifecycle_model.py)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from test_lifecycle_model import STATECHART, tools  # noqa: E402

MODEL = ROOT / 'models' / 'guard'
WT_CAP = ROOT / 'libexec' / 'wt-cap'
GUARDRAIL = ROOT / 'hooks' / 'claude' / 'git-guardrail'
WRITES = r"""'worktree', '(rm|remove)'|\["worktree", "rm"\]|"worktree" \|\| rest\[1\] !== "remove\""""
FAKE_GH = '''#!/bin/sh
if [ "$1" = issue ]; then
  for n in $OPEN_ISSUES; do [ "$n" = "$3" ] && { echo '{"state":"OPEN"}'; exit 0; }; done
  echo '{"state":"CLOSED"}'; exit 0
fi
echo "[]"
'''
# `orca worktree show --json` for the task's workspace on another machine: it resolves (Orca up) or Orca answers an error (down)
# (`worktree ps` and `orchestration worker-list`: no agent or worker runs anywhere, which the cleanup reads before it removes anything)
FAKE_ORCA = '''#!/bin/sh
if [ "$1 $2" = "worktree ps" ]; then
  echo '{"ok":true,"result":{"worktrees":[],"truncated":false,"hostScope":{"hostIds":["local"],"omittedHostIds":[]}}}'; exit 0
fi
if [ "$1 $2" = "orchestration worker-list" ]; then echo '{"ok":true,"result":{"workers":[],"scope":{"source":"all"}}}'; exit 0; fi
if [ "$ORCA_UP" = 1 ]; then
  echo '{"ok":true,"result":{"worktree":{"path":"/home/u/Workspace/remote/worktrees/remote/remote-7-build","branch":"refs/heads/o/remote-7-build","projectId":"github:o/remote"}}}'
  exit 0
fi
echo '{"ok":false,"error":{"code":"runtime_unavailable","message":"Orca is not running"}}'; exit 1
'''


def check(config):
    """Run the statechart command on one config, once per test run; (exit code, out folder, printed)."""
    if config not in check.runs:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the guard model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix='guard-')) / config
        env = dict(os.environ, TLA2TOOLS=str(jar), JAVA=java, STATECHART_MAX_STATES='5000')
        done = subprocess.run([str(STATECHART), str(MODEL / 'Guard.tla'), '--config', str(MODEL / f'{config}.cfg'), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        check.runs[config] = (done.returncode, out, done.stdout + done.stderr)
    return check.runs[config]


check.runs = {}


def git(cwd, *a):
    subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a], cwd=cwd, check=True, capture_output=True)


class GuardModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.out, cls.printed = check('Guard')
        cls.model = json.loads((cls.out / 'model.json').read_text()) if (cls.out / 'model.json').exists() else None
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(os.path.realpath(cls.tmp.name))
        for name, text in (('gh', FAKE_GH), ('orca', FAKE_ORCA)):
            (cls.root / name).write_text(text)
            (cls.root / name).chmod(0o755)
        cls.cleanups = {}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.assertEqual(self.code, 0, self.printed)
        self.assertIsNotNone(self.model, self.printed)

    def env(self, **more):
        return dict(os.environ, WT_CAP_GH=str(self.root / 'gh'), WT_CAP_ORCA=str(self.root / 'orca'), WT_CAP_REPOS='o/remote',
                    DISPATCH_STATE=str(self.root / 'no-state'), **more)

    def hook_runs(self, v):
        """What the hook decides for an agent's `orca worktree rm --worktree issue:7` on another machine once the check has answered as in
        model state v (open, notopen, or fails: Orca gives no answer; the task may close after the check answered, so the answer, not
        the task, sets GitHub's): True when it lets the removal run."""
        payload = json.dumps({'tool_input': {'command': 'orca worktree rm --worktree issue:7 --environment brother-vm'}, 'cwd': str(self.root)})
        env = {k: val for k, val in self.env(ORCA_UP='0' if v['check'] == 'fails' else '1',
                                             OPEN_ISSUES='7' if v['check'] == 'open' else '').items() if k != 'GUARDRAIL_WT_CAP'}
        done = subprocess.run([str(GUARDRAIL)], input=payload, capture_output=True, text=True, env=env)
        self.assertIn(done.returncode, (0, 2), done.stderr)
        return done.returncode == 0

    def cleanup_removes(self, v):
        """What the dispatcher's cleanup (wt-cap --save-leftovers, as dispatcher/wtcap.py runs it) does to a closed task's workspace that is
        dirty or not and whose branch is on the remote or only here (no upstream, commits not in main): True when it removes it."""
        key = (v['dirty'], v['local'])
        if key not in self.cleanups:
            base = self.root / f'case-{int(v["dirty"])}{int(v["local"])}'
            remote, repo, ws = base / 'o' / 'remote.git', base / 'repo', base / 'remote-7-build'
            base.mkdir()
            git(base, 'init', '--bare', '-b', 'main', str(remote))
            git(base, 'clone', str(remote), str(repo))
            git(repo, 'checkout', '-b', 'main')
            (repo / 'a').write_text('a')
            git(repo, 'add', '.')
            git(repo, 'commit', '-m', 'init')
            git(repo, 'push', '-u', 'origin', 'main')
            git(repo, 'worktree', 'add', '-b', 'remote-7-build', str(ws))
            (ws / 'b').write_text('b')
            git(ws, 'add', '.')
            git(ws, 'commit', '-m', 'work')
            if not v['local']:
                git(ws, 'push', '-u', 'origin', 'remote-7-build')
            if v['dirty']:
                (ws / 'a').write_text('changed')
            subprocess.run([sys.executable, str(WT_CAP), '--repo', str(repo), '--save-leftovers', str(base / 'leftovers')],
                           capture_output=True, text=True, env=self.env(OPEN_ISSUES=''))
            self.cleanups[key] = not ws.exists()
        return self.cleanups[key]

    def enabled(self, sid, action):
        return any(s['from'] == sid and s['action'] == action for s in self.model['steps'])

    def test_the_rules_hold_with_the_fix(self):
        held = self.printed.split('## Rules that hold')[1]
        for rule in ('WorkspaceKeptWhileOpen', 'CleanupKeepsUnpushed', 'NoDeadlock'):
            self.assertIn(rule, held)
        self.assertTrue(self.model['complete'], 'model.json holds every state, so the checks below see all of it')

    def test_todays_bug_paths_are_refused_by_the_code(self):
        code, out, printed = check('today')
        paths = json.loads((out / 'paths.json').read_text())
        for rule, action, decide in (('WorkspaceKeptWhileOpen', 'HookAllows', self.hook_runs),
                                     ('CleanupKeepsUnpushed', 'Cleanup', self.cleanup_removes)):
            with self.subTest(rule=rule):
                self.assertIn(f'## {rule} breaks', printed)
                bug = next(p for p in paths if p['kind'] == 'rule' and p['covers'] == rule)
                self.assertEqual(bug['steps'][-1]['action'], action)
                self.assertFalse(decide(bug['steps'][-2]['state']), 'the code refuses the step that broke the rule')

    def test_a_every_function_that_removes_a_worktree_is_in_the_model(self):
        done = subprocess.run([str(STATECHART), 'handlers', str(self.out / 'model.json'), '--root', str(ROOT), '--spec', str(MODEL / 'Guard.tla'),
                               '--writes', WRITES, 'libexec', 'hooks', 'loop/scripts/after_merge.py', 'bin/dispatch', 'dispatcher'],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_b_the_hook_lets_a_removal_run_exactly_where_the_model_does(self):
        seen = {}
        for sid, v in self.model['states'].items():
            if v['ws'] != 'present' or v['check'] == 'idle':
                continue
            if v['check'] not in seen:
                seen[v['check']] = self.hook_runs(v)
            with self.subTest(state=v):
                self.assertEqual(seen[v['check']], self.enabled(sid, 'HookAllows'))
        self.assertEqual(set(seen), {'open', 'notopen', 'fails'})

    def test_b_the_cleanup_removes_exactly_where_the_model_does(self):
        seen = set()
        for sid, v in self.model['states'].items():
            if v['ws'] != 'present' or v['task'] != 'closed':
                continue
            seen.add((v['dirty'], v['local']))
            with self.subTest(state=v):
                self.assertEqual(self.cleanup_removes(v), self.enabled(sid, 'Cleanup'))
        self.assertEqual(len(seen), 4, 'dirty or clean, pushed or only here')

    def test_b_every_path_of_the_model_replays_through_the_code(self):
        paths = json.loads((self.out / 'paths.json').read_text())
        self.assertEqual({p['covers'] for p in paths if p['kind'] == 'action'}, set(self.model['actions']), 'one path per action')
        replayed = 0
        for path in paths:
            for before, after in zip(path['steps'], path['steps'][1:]):
                decide = {'HookAllows': self.hook_runs, 'Cleanup': self.cleanup_removes}.get(after['action'])
                if after['action'] == 'HookBlocks':
                    decide = lambda v: not self.hook_runs(v)  # noqa: E731
                if decide:
                    with self.subTest(path=path['covers'], action=after['action']):
                        self.assertTrue(decide(before['state']))
                    replayed += 1
        self.assertGreaterEqual(replayed, 3)


if __name__ == '__main__':
    unittest.main()
