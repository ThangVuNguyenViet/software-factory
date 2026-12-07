"""The git guards (sf#336): hooks/claude/git-guardrail blocks git reset --hard and git branch -D (owner,
2026-12-03) and only notices the rest, read at command positions; hooks/pre-push no longer blocks a push to main from inside an agent session (owner, 4 Dec 2026)
(told apart from the owner's typed commands by PI_SESSION_ID in Pi) and runs the fast checks once per tree."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARDRAIL = ROOT / 'hooks' / 'claude' / 'git-guardrail'
PRE_PUSH = ROOT / 'hooks' / 'pre-push'


def guard(command):
    payload = json.dumps({'tool_input': {'command': command}})
    return subprocess.run([str(GUARDRAIL)], input=payload, capture_output=True, text=True, check=False).returncode


class GitGuardrail(unittest.TestCase):
    def test_reset_hard_and_branch_D_are_blocked(self):
        for command in ('git reset --hard', 'cd a && git -C /tmp/r reset --hard HEAD', 'git branch -D x', 'git branch --delete --force x',
                        'git status; git reset --hard'):  # fmt: skip
            self.assertEqual(guard(command), 2, command)

    def test_the_block_says_how_to_proceed(self):
        payload = json.dumps({'tool_input': {'command': 'git reset --hard'}})
        done = subprocess.run([str(GUARDRAIL)], input=payload, capture_output=True, text=True, check=False)
        self.assertIn('Blocked: git reset --hard', done.stderr)
        self.assertIn('outside the agent', done.stderr)

    def test_the_other_checks_stay_advisory(self):
        for command in ('git clean -xdf', 'git checkout -- .', 'FOO=1 git restore .', 'git push --force origin x', 'git push -f',
                        'git push origin +x'):  # fmt: skip
            self.assertEqual(guard(command), 0, command)

    def test_everyday_git_and_mentions_pass(self):
        for command in ('git push -u origin HEAD', 'git push --force-with-lease origin feat/x', 'git clean -n', 'git branch -d x',
                        'git checkout main', 'git commit -m "never git reset --hard && git push --force"',
                        'git commit -F - <<EOF\nreset --hard\nEOF', 'echo git push --force'):  # fmt: skip
            self.assertEqual(guard(command), 0, command)


# A stand-in for `libexec/wt-cap --open-task SELECTOR [--environment E]` (its own tests are in tests/test_wt_cap.py): any selector naming
# r-5-<role> is the workspace of the open task o/r#5; it logs its arguments.
FAKE_WT_CAP = """#!/bin/sh
echo "$@" >> "$FAKE_WT_CAP_LOG"
case "$2" in *r-5*) printf 'o/r#5\t~/Workspace/r\n'; exit 0;; esac
exit 1
"""


class OpenTaskWorkspace(unittest.TestCase):
    """ADR 0030 (sf#701): a hand removal of an open dispatcher task's workspace is refused, naming the task and the cleanup command."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake = Path(tmp.name) / 'wt-cap'
        fake.write_text(FAKE_WT_CAP)
        fake.chmod(0o755)
        self.log = Path(tmp.name) / 'log'
        self.log.write_text('')
        self.env = dict(os.environ, GUARDRAIL_WT_CAP=str(fake), FAKE_WT_CAP_LOG=str(self.log))

    def run_hook(self, command, cwd='/work'):
        payload = json.dumps({'tool_input': {'command': command}, 'cwd': cwd})
        return subprocess.run([str(GUARDRAIL)], input=payload, capture_output=True, text=True, check=False, env=self.env)

    def test_removing_an_open_tasks_workspace_is_refused_with_the_task_and_the_cleanup(self):
        for command in ('orca worktree rm --worktree path:/w/r-5-build', 'orca worktree rm --environment brother-vm --worktree path:/w/r-5-grill --force',
                        'orca worktree rm --worktree=name:r-5-build --json', 'git worktree remove /w/r-5-build',
                        'git -C /repo worktree remove --force r-5-build', 'cd /w && git worktree remove r-5-build',
                        'ls; /opt/bin/orca worktree rm --worktree path:/w/r-5-build', 'cd /w/r-5-build && git worktree remove .',
                        'orca worktree rm --worktree issue:r-5 --environment brother-vm'):  # fmt: skip
            done = self.run_hook(command)
            self.assertEqual(done.returncode, 2, command)
            self.assertIn('workspace of open task o/r#5', done.stderr)
            self.assertIn('libexec/wt-cap --repo ~/Workspace/r --orca', done.stderr)

    def test_the_check_gets_the_selector_the_machine_and_an_absolute_path(self):
        self.run_hook('orca worktree rm --environment brother-vm --worktree path:/w/r-5-grill')
        self.run_hook('git -C /repo worktree remove --force r-5-build')
        self.run_hook('git worktree remove r-5-build', cwd='/here')
        self.assertEqual(self.log.read_text().splitlines(), ['--open-task path:/w/r-5-grill --environment brother-vm',
                                                             '--open-task path:/repo/r-5-build', '--open-task path:/here/r-5-build'])

    def test_the_pi_guardrail_tests_pass(self):
        # hooks/pi/git-guardrail.test.mjs: the Pi twin, and its parity with this hook on every command
        done = subprocess.run(['node', '--test', str(ROOT / 'hooks' / 'pi' / 'git-guardrail.test.mjs')], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])

    def test_a_closed_tasks_workspace_an_unrelated_path_and_mentions_pass(self):
        for command in ('orca worktree rm --worktree path:/w/r-6-build', 'git worktree remove /tmp/other', 'orca worktree ps',
                        'git worktree list', 'echo orca worktree rm --worktree path:/w/r-5-build',
                        'git commit -m "orca worktree rm --worktree path:/w/r-5-build"'):  # fmt: skip
            self.assertEqual(self.run_hook(command).returncode, 0, command)


class PrePush(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.remote, self.repo = root / 'remote.git', root / 'repo'
        self.git(root, 'init', '-q', '--bare', str(self.remote))
        self.git(root, 'init', '-q', '-b', 'main', str(self.repo))
        steps = [{'name': 'count', 'run': 'echo run >> "$(git rev-parse --absolute-git-dir)/runs"', 'static': True}]
        (self.repo / 'ship.json').write_text(json.dumps({'steps': steps}))
        self.git(self.repo, 'add', 'ship.json')
        self.git(self.repo, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'first')
        self.git(self.repo, 'remote', 'add', 'origin', str(self.remote))
        hook = self.repo / '.git' / 'hooks' / 'pre-push'
        hook.write_text(f'#!/bin/sh\nexec "{PRE_PUSH}" "$@"\n')
        hook.chmod(0o755)

    AGENT_VARS = ('PI_SESSION_ID', 'PI_CODING_AGENT', 'ORCA_AGENT_SESSION_ID', 'CLAUDECODE')

    def git(self, cwd, *args, agent=False, env=None):
        """agent=True: the model's bash tool in Pi (PI_SESSION_ID, as Pi sets it there); env adds exactly those variables instead."""
        base = {k: v for k, v in os.environ.items() if k not in self.AGENT_VARS}
        extra = {'PI_CODING_AGENT': 'true', 'PI_SESSION_ID': 's1'} if agent else env or {}
        return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, check=False,
                              env={**base, **extra, 'SOFTWARE_FACTORY': str(ROOT)})  # fmt: skip

    def runs(self):
        path = self.repo / '.git' / 'runs'
        return len(path.read_text().splitlines()) if path.exists() else 0

    def test_a_push_to_main_from_the_owners_terminal_is_allowed(self):
        done = self.git(self.repo, 'push', 'origin', 'main')
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_push_to_main_from_an_agent_session_is_allowed(self):
        done = self.git(self.repo, 'push', 'origin', 'main', agent=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_owners_typed_commands_are_never_blocked_even_inside_pi(self):
        # Pi sets PI_CODING_AGENT in every Pi process, and Orca's variables in a native chat; the owner's typed `!git push` carries no PI_SESSION_ID.
        for env in ({'PI_CODING_AGENT': 'true'}, {'PI_CODING_AGENT': 'true', 'ORCA_AGENT_SESSION_ID': 'x', 'ORCA_STRUCTURED_SESSION': '1'}):
            done = self.git(self.repo, 'push', 'origin', 'main', env=env)
            self.assertEqual(done.returncode, 0, f'{env}: {done.stderr}')
            self.git(self.repo, 'push', '-q', '--delete', 'origin', 'main')

    def test_other_agent_harnesses_can_push_to_main(self):
        for env in ({'CLAUDECODE': '1'}, {'ORCA_AGENT_SESSION_ID': 'x'}, {'PI_SESSION_ID': 's', 'ORCA_AGENT_SESSION_ID': 'x'}):
            done = self.git(self.repo, 'push', 'origin', 'main', env=env)
            self.assertEqual(done.returncode, 0, f'{env}: {done.stderr}')
            self.git(self.repo, 'push', '-q', '--delete', 'origin', 'main')

    def test_an_agent_can_push_its_branch(self):
        self.git(self.repo, 'switch', '-q', '-c', 'feat/a')
        done = self.git(self.repo, 'push', 'origin', 'feat/a', agent=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_branch_push_runs_the_fast_checks_once_per_tree(self):
        self.git(self.repo, 'switch', '-q', '-c', 'feat/x')
        self.assertEqual(self.git(self.repo, 'push', '-q', 'origin', 'feat/x').returncode, 0)
        self.assertEqual(self.runs(), 1)
        done = self.git(self.repo, 'push', 'origin', 'feat/x:feat/y')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('already passed', done.stderr)
        self.assertEqual(self.runs(), 1)

    def test_a_failing_check_warns_and_the_push_goes_ahead(self):
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': 'lint', 'run': 'exit 4', 'static': True}]}))
        self.git(self.repo, 'switch', '-q', '-c', 'feat/z')
        self.git(self.repo, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qam', 'break')
        done = self.git(self.repo, 'push', 'origin', 'feat/z')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('WARNING "lint" failed', done.stderr)


if __name__ == '__main__':
    unittest.main()
