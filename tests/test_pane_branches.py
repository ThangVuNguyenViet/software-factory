"""One ticket, one Pane, one branch (sf#342). Pane keeps one Pane per branch (`panes create --branch` refuses a branch another Pane
has checked out, ERR_RUNPANE_BRANCH_HAS_PANE); pane/branches.py finds the Pane that holds a branch, and a second start of a ticket
with an open PR continues in that Pane's branch or is refused by it, never on a second branch.

Real git repositories (an origin, a first Pane's worktree, a second run's worktree) and a fake runpane that lists them."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import branches

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state = json.load(open(os.environ['FAKE_PANES']))
    args = [a for a in sys.argv[1:] if a != '--json']
    if args[:2] == ['panes', 'list']:
        print(json.dumps({'ok': True, 'panes': state['panes']}))
    elif args[:2] == ['profiles', 'runs']:
        print(json.dumps({'ok': True, 'runs': state['runs']}))
    else:
        sys.exit(f'fake runpane: {args}')
""")


def git(folder, *args):
    return subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True, text=True).stdout.strip()


class Repos(unittest.TestCase):
    """An origin with ticket-7 (PR #13's branch), the first run's Pane on it and the second run's Pane on a branch of its own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.origin = self.root / 'origin.git'
        self.main = self.root / 'r'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(self.origin)], check=True)
        subprocess.run(['git', 'clone', '-q', str(self.origin), str(self.main)], check=True, capture_output=True)
        for args in (['config', 'user.email', 't@t'], ['config', 'user.name', 't'], ['commit', '-q', '--allow-empty', '-m', 'init'],
                     ['push', '-q', 'origin', 'HEAD:main'], ['push', '-q', 'origin', 'HEAD:ticket-7']):  # fmt: skip
            git(self.main, *args)
        # The first run's Pane: a worktree on the PR's branch, pushed.
        self.first = self.root / 'wt-first'
        git(self.main, 'fetch', '-q', 'origin')
        git(self.main, 'worktree', 'add', '-q', '-b', 'ticket-7', str(self.first), 'origin/ticket-7')
        git(self.first, 'branch', '-q', '--set-upstream-to', 'origin/ticket-7')
        # The second run's Pane: a new worktree on a branch of its own, as Pane makes it.
        self.second = self.root / 'wt-second'
        git(self.main, 'worktree', 'add', '-q', '-b', 'second-run', str(self.second), 'origin/main')
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'runpane').write_text(FAKE_RUNPANE)
        (bin_dir / 'runpane').chmod(0o755)
        self.state = self.root / 'panes.json'
        self.panes(runs=[{'paneId': 'pane-1', 'state': 'ended'}])
        env = {'SF_RUNPANE': str(bin_dir / 'runpane'), 'FAKE_PANES': str(self.state), 'PANE_SESSION_ID': 'pane-2'}
        old = {key: os.environ.get(key) for key in env}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k) if v is None else os.environ.__setitem__(k, v) for k, v in old.items()])

    def panes(self, runs):
        listed = [
            {'id': 'pane-1', 'name': 'o/r#7: build', 'worktreePath': str(self.first), 'repoId': 4},
            {'id': 'pane-2', 'name': 'o/r#7: build 1', 'worktreePath': str(self.second), 'repoId': 4},
        ]
        self.state.write_text(json.dumps({'panes': listed, 'runs': runs}))

    def branches_out(self):
        listed = git(self.main, 'worktree', 'list', '--porcelain')
        return sorted(line.split('/')[-1] for line in listed.splitlines() if line.startswith('branch '))


class OnePanePerBranch(Repos):
    def test_the_pane_that_holds_a_branch_is_found_by_the_branch_checked_out_in_its_worktree(self):
        self.assertEqual(branches.holder('ticket-7')['id'], 'pane-1')
        self.assertIsNone(branches.holder('ticket-7', skip='pane-1'))
        self.assertIsNone(branches.holder('ticket-8'))

    def test_starting_the_same_ticket_twice_gives_one_pane_on_one_branch(self):
        self.assertIsNone(branches.continue_on('ticket-7', self.second, pr=13))
        self.assertEqual(git(self.second, 'branch', '--show-current'), 'ticket-7')
        self.assertEqual(git(self.first, 'branch', '--show-current'), '', 'the finished Pane hands the branch over')
        self.assertEqual(branches.holder('ticket-7', skip='pane-1')['id'], 'pane-2')
        self.assertEqual(self.branches_out().count('ticket-7'), 1)
        self.assertIsNone(branches.continue_on('ticket-7', self.second, pr=13), 'a run already on the branch stays')

    def test_a_pane_with_a_run_going_keeps_its_branch_and_the_second_start_is_refused_naming_it(self):
        self.panes(runs=[{'paneId': 'pane-1', 'state': 'running'}])
        why = branches.continue_on('ticket-7', self.second, pr=13)
        self.assertIn('already has Pane "o/r#7: build" (pane-1)', why)
        self.assertIn('runpane panels create --pane pane-1', why)
        self.assertIn('a run is still going', why)
        self.assertEqual(git(self.second, 'branch', '--show-current'), 'second-run', 'no second checkout of the branch')
        self.assertEqual(git(self.first, 'branch', '--show-current'), 'ticket-7')

    def test_uncommitted_or_unpushed_work_keeps_the_branch(self):
        (self.first / 'wip.txt').write_text('x')
        self.assertIn('uncommitted changes', branches.continue_on('ticket-7', self.second, pr=13))
        git(self.first, 'add', 'wip.txt')
        git(self.first, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'wip')
        self.assertIn('commits not pushed', branches.continue_on('ticket-7', self.second, pr=13))
        self.assertEqual(git(self.first, 'branch', '--show-current'), 'ticket-7')

    def test_pane_down_finds_no_holder_and_git_still_allows_one_checkout(self):
        self.state.write_text('not json')
        self.assertIsNone(branches.holder('ticket-7'))
        why = branches.continue_on('ticket-7', self.second, pr=13)
        self.assertIn("could not check out PR #13's branch ticket-7", why)
        self.assertEqual(git(self.second, 'branch', '--show-current'), 'second-run')


class StartGate(Repos):
    """bin/sdlc check --gate start reads Pane, never PR text: a ticket whose open PR's branch another Pane keeps may not start."""

    def start(self, pane=None, pulls=None):
        from test_sdlc_check import REPO, TICKET, SdlcCheck

        checker = SdlcCheck()
        answers = checker.base_answers(ticket={**TICKET, 'body': 'Do it.\n\nResearch: research/x.md'})
        answers[f'repos/{REPO}/pulls?state=open&per_page=100'] = pulls if pulls is not None else [
            {'number': 13, 'title': 'x', 'body': 'Closes #10', 'head': {'ref': 'ticket-7'}, 'base': {'ref': 'main'}},
        ]  # fmt: skip
        git(self.first, 'remote', 'set-url', 'origin', f'https://github.com/{REPO}.git')
        args = ['--gate', 'start', '--repo', REPO, '--ticket', '10'] + (['--pane', pane] if pane else [])
        done, _ = checker.run_check(answers, *args)
        return done

    def test_a_start_while_another_pane_works_the_tickets_pr_is_refused_naming_that_pane(self):
        self.panes(runs=[{'paneId': 'pane-1', 'state': 'running'}])
        done = self.start()
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('- PR #13\'s branch ticket-7 already has Pane "o/r#7: build" (pane-1)', done.stdout)

    def test_a_start_in_that_pane_or_after_it_finished_is_not_refused(self):
        self.assertEqual(self.start().returncode, 0, 'a finished, clean Pane blocks nothing')
        self.panes(runs=[{'paneId': 'pane-1', 'state': 'running'}])
        done = self.start(pane='pane-1')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_pr_that_only_mentions_the_ticket_is_not_its_pr(self):
        self.panes(runs=[{'paneId': 'pane-1', 'state': 'running'}])
        pulls = [{'number': 13, 'title': 'x', 'body': 'After #10 lands', 'head': {'ref': 'ticket-7'}, 'base': {'ref': 'main'}}]
        self.assertEqual(self.start(pulls=pulls).returncode, 0)


if __name__ == '__main__':
    unittest.main()
