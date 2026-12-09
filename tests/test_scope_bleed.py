"""Scope bleed (sf#873, ADR 0044, docs/stacked-pr-own-change-design.md): a stacked PR's diff against its base shows only its own change.

Real git: a bare origin and a clone, built the way #688 happened (its base #663 lagged main; the implementor ran `git merge origin/main`,
WORKFLOW step 8, and main's commits showed in the PR's diff). GitHub is a fake that answers the PR's base and head and the open PR list."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import scope_bleed  # noqa: E402

REPO = 'acme/app'
ENV = {**{k: v for k, v in os.environ.items() if not k.startswith('GIT_')}, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
       'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t', 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}


class Repo:
    """A bare origin at <root>/acme/app.git and a working clone."""

    def __init__(self, root: Path):
        self.origin = root / 'acme' / 'app.git'
        self.origin.parent.mkdir(parents=True)
        self.dir = root / 'work'
        self.git_at(root, 'init', '-q', '--bare', '-b', 'main', str(self.origin))
        self.git_at(root, 'clone', '-q', str(self.origin), str(self.dir))
        self.git('checkout', '-q', '-b', 'main')
        self.commit('README.md')
        self.git('push', '-q', 'origin', 'main')

    @staticmethod
    def git_at(where, *args):
        done = subprocess.run(['git', '-C', str(where), *args], capture_output=True, text=True, env=ENV)
        if done.returncode:
            raise AssertionError(f'git {" ".join(args)}: {done.stderr}')
        return done.stdout.strip()

    def git(self, *args):
        return self.git_at(self.dir, *args)

    def commit(self, *files):
        for f in files:
            with open(self.dir / f, 'a') as out:
                out.write(f'{f}\n')
        self.git('add', *files)
        self.git('commit', '-q', '-m', f'change {" ".join(files)}')

    def branch(self, name, start):
        self.git('checkout', '-q', '-b', name, start)

    def merge(self, ref, message=None):
        self.git('merge', '-q', '--no-ff', '--no-edit', *(['-m', message] if message else []), ref)

    def push(self, *names):
        self.git('push', '-q', '-f', 'origin', *names)
        self.git('fetch', '-q', 'origin')

    def head(self):
        return self.git('rev-parse', 'HEAD')

    def main_moves(self, pr, *files):
        """Another PR merges into main, as GitHub merges it: its branch, then a merge commit 'Merge pull request #<pr> from ...'."""
        self.branch(f'feature-{pr}', 'origin/main')
        self.commit(*files)
        self.git('checkout', '-q', 'main')
        self.git('merge', '-q', 'origin/main')
        self.merge(f'feature-{pr}', f'Merge pull request #{pr} from acme/feature-{pr}')
        self.push('main')


class FakeGh:
    """GitHub's answers about the PRs: `prs` maps a number to (base branch, head branch); the head oid is read from the origin."""

    def __init__(self, repo: Repo, prs: dict, open_prs=()):
        self.repo, self.prs, self.open = repo, prs, open_prs

    def oid(self, branch):
        return Repo.git_at(self.repo.origin, 'rev-parse', branch)

    def __call__(self, *args):
        if args[:2] == ('pr', 'view'):
            base, branch = self.prs[str(args[2])]
            return json.dumps({'baseRefName': base, 'headRefName': branch, 'headRefOid': self.oid(branch)})
        if args[:2] == ('pr', 'list'):
            return json.dumps([{'number': int(n), 'headRefName': self.prs[n][1], 'headRefOid': self.oid(self.prs[n][1])} for n in self.open])
        raise AssertionError(args)


class ScopeBleed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='bleed-')
        self.addCleanup(tmp.cleanup)
        self.r = Repo(Path(tmp.name))
        r = self.r
        r.branch('base', 'origin/main')         # #663: a task's open PR on main
        r.commit('base.py')
        r.push('base')
        r.main_moves(680, 'week.py', 'week_test.py')     # main moves on; the base does not take it
        r.main_moves(684, 'cost.py')

    def check(self, pr, prs, open_prs=()):
        return scope_bleed.check(str(self.r.dir), REPO, pr, gh=FakeGh(self.r, prs, open_prs))

    def test_688_a_top_that_merged_main_over_a_lagging_base_shows_mains_files(self):
        r = self.r
        r.branch('top', 'origin/base')          # #679 stacked on #663
        r.commit('page.py')
        r.merge('origin/main')                  # WORKFLOW step 8: git merge origin/main
        r.push('top')
        got = self.check(688, {'688': ('base', 'top'), '663': ('main', 'base')}, open_prs=('663', '688'))
        self.assertTrue(got)
        self.assertEqual(sorted(got.files), ['cost.py', 'week.py', 'week_test.py'])
        self.assertEqual(got.foreign, [])
        self.assertEqual(got.behind, 4)         # two PRs: each a commit and its merge commit
        self.assertIn('merge origin/base', got.message())
        self.assertIn('week.py', got.message())

    def test_a_clean_stack_that_merged_its_base_only_shows_its_own_change(self):
        r = self.r
        r.branch('top', 'origin/base')
        r.commit('page.py')
        r.git('checkout', '-q', 'base')
        r.commit('base_more.py')                 # the base's implementor pushes again
        r.push('base')
        r.git('checkout', '-q', 'top')
        r.merge('origin/base')
        r.push('top')
        got = self.check(688, {'688': ('base', 'top'), '663': ('main', 'base')}, open_prs=('663', '688'))
        self.assertFalse(got, got)
        self.assertEqual(got.behind, 4)

    def test_a_pr_on_main_that_merged_main_shows_its_own_change(self):
        r = self.r
        r.branch('solo', 'origin/main~2')
        r.commit('solo.py')
        r.merge('origin/main')
        r.push('solo')
        got = self.check(700, {'700': ('main', 'solo')}, open_prs=('700',))
        self.assertFalse(got, got)
        self.assertEqual(got.behind, 0)

    def test_a_merged_sibling_open_pr_branch_is_named(self):
        r = self.r
        r.branch('sibling', 'origin/main')       # #680's neighbour, still open
        r.commit('sibling.py')
        r.push('sibling')
        r.branch('top', 'origin/base')
        r.commit('page.py')
        r.merge('origin/sibling')
        r.push('top')
        got = self.check(688, {'688': ('base', 'top'), '663': ('main', 'base'), '690': ('main', 'sibling')},
                         open_prs=('663', '688', '690'))
        self.assertTrue(got)
        self.assertEqual(got.foreign, ['PR #690 (branch sibling)'])
        self.assertIn('PR #690', got.message())

    def test_a_merged_branch_that_is_not_an_open_pr_is_not_foreign(self):
        r = self.r
        r.branch('scratch', 'origin/base')
        r.commit('helper.py')
        r.push('scratch')
        r.branch('top', 'origin/base')
        r.commit('page.py')
        r.merge('origin/scratch')
        r.push('top')
        got = self.check(688, {'688': ('base', 'top'), '663': ('main', 'base')}, open_prs=('663', '688'))
        self.assertFalse(got, got)


if __name__ == '__main__':
    unittest.main()
