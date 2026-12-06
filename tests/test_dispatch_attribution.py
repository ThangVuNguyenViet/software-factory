"""#662: owner-vs-agent commit attribution for Autonomy. An agent session's commits carry an `Agent:` trailer (hooks/prepare-commit-msg,
installed in every clone by bin/sf-install); a merged PR with a commit of the owner's own (no agent mark) does not count as autonomous.
The hook is run by real git in a temp repo; the counts are worked by hand from gh's commit list."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import metrics  # noqa: E402
from test_dispatch_metrics import A, A_STARTS, B, B_STARTS, GATES, T0  # noqa: E402

AGENT_ENV = ('AI_AGENT', 'CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'PI_CODING_AGENT', 'PI_SESSION_ID', 'ORCA_AGENT_LAUNCH')


def commit(headline, body=''):
    return {'oid': headline[:7], 'messageHeadline': headline, 'messageBody': body}


class Hook(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'o@x')
        self.git('config', 'user.name', 'o')
        self.git('config', 'core.hooksPath', str(ROOT / 'hooks'))

    def git(self, *args, env=None):
        base = {k: v for k, v in os.environ.items() if k not in AGENT_ENV}
        return subprocess.run(['git', '-C', str(self.repo), *args], capture_output=True, text=True, check=True, env={**base, **(env or {})}).stdout

    def message(self, env, name):
        (self.repo / name).write_text(name)
        self.git('add', name)
        self.git('commit', '-q', '-m', f'add {name}', env=env)
        return self.git('log', '-1', '--format=%B').strip()

    def test_an_agent_sessions_commit_carries_its_harness_and_session(self):
        self.assertEqual(self.message({'AI_AGENT': 'pi', 'PI_SESSION_ID': 'p1'}, 'a'), 'add a\n\nAgent: pi p1')
        self.assertEqual(self.message({'CLAUDECODE': '1', 'AI_AGENT': 'claude-code', 'CLAUDE_CODE_SESSION_ID': 'c1'}, 'b'),
                         'add b\n\nAgent: claude-code c1')
        self.assertEqual(self.message({'ORCA_AGENT_LAUNCH': 'l1'}, 'c'), 'add c\n\nAgent: orca l1')    # an Orca agent with no harness variable

    def test_the_owners_own_commit_has_no_mark(self):
        self.assertEqual(self.message({}, 'd'), 'add d')

    def test_an_agent_replaying_the_owners_commit_does_not_mark_it(self):
        # critic, PR #669: an agent's rebase or cherry-pick re-ran the hook on the owner's commit and stamped it as the agent's
        self.message({}, 'base')
        self.git('checkout', '-q', '-b', 'side')
        self.message({}, 'owner')
        self.git('checkout', '-q', '-')
        self.message({}, 'main-only')
        agent = {'AI_AGENT': 'pi', 'PI_SESSION_ID': 's9'}
        self.git('rebase', '-q', 'HEAD', 'side', env=agent)
        self.assertEqual(self.git('log', '-1', '--format=%B').strip(), 'add owner')
        self.git('checkout', '-q', '-b', 'pick', 'HEAD~1')
        self.git('cherry-pick', 'side', env=agent)
        self.assertEqual(self.git('log', '-1', '--format=%B').strip(), 'add owner')

    def test_the_owner_amending_an_agents_commit_makes_it_his(self):
        self.message({'AI_AGENT': 'pi', 'PI_SESSION_ID': 's9'}, 'e')
        self.git('commit', '-q', '--amend', '--no-edit')
        self.assertEqual(self.git('log', '-1', '--format=%B').strip(), 'add e')

    def test_an_agents_merge_keeps_its_subject_line(self):
        self.message({}, 'base')
        self.git('checkout', '-q', '-b', 'feat')
        self.message({}, 'f')
        self.git('checkout', '-q', '-')
        self.message({}, 'g')
        self.git('merge', '-q', '--no-edit', 'feat', env={'AI_AGENT': 'pi', 'PI_SESSION_ID': 's9'})
        self.assertEqual(self.git('log', '-1', '--format=%s').strip(), self.git('log', '-1', '--format=%B').strip().splitlines()[0])
        self.assertNotIn('Agent:', self.git('log', '-1', '--format=%s'))

    def test_an_agents_squash_is_marked(self):
        self.message({}, 'base')
        self.git('checkout', '-q', '-b', 'sq')
        self.message({}, 'owner-sq')
        self.git('checkout', '-q', '-')
        self.git('merge', '-q', '--squash', 'sq')
        self.git('commit', '-q', '--no-edit', env={'AI_AGENT': 'pi', 'PI_SESSION_ID': 's9'})
        self.assertIn('Agent: pi s9', self.git('log', '-1', '--format=%B'))

    def test_an_empty_message_still_aborts_the_commit(self):
        (self.repo / 'h').write_text('h')
        self.git('add', 'h')
        base = {k: v for k, v in os.environ.items() if k not in AGENT_ENV}
        done = subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '-m', ''], capture_output=True, text=True,
                              env={**base, 'AI_AGENT': 'pi', 'PI_SESSION_ID': 's9'})
        self.assertNotEqual(done.returncode, 0)


class OwnerCommits(unittest.TestCase):
    def test_commits_without_an_agent_mark_are_the_owners(self):
        commits = [commit('Red: a test', 'Agent: pi p1'),
                   commit('Fix the copy'),                                                       # the owner's, from his terminal
                   commit('Merge origin/main'),                                                  # a merge brings no change of its own
                   commit('Build it', 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>'),  # Claude Code's own mark
                   commit('Tidy', 'Agent: claude-code c1')]
        self.assertEqual(metrics.owner_commits(commits), 1)

    def test_a_pr_with_no_marked_commit_cannot_be_attributed(self):
        # before the hook was installed every commit looks the same; such a PR keeps today's rule instead of counting as the owner's
        self.assertIsNone(metrics.owner_commits([commit('Build it'), commit('Fix it')]))
        self.assertIsNone(metrics.owner_commits([]))

    def test_a_merge_is_never_the_owners_whatever_its_message(self):
        # critic, PR #669 head a49ee004: an agent's `git merge -m "merge main"` has no mark and no "Merge " headline; its two parents
        # (GitHub's pulls/<n>/commits) say it is a merge
        self.assertEqual(metrics.owner_commits([commit('Red: a test', 'Agent: pi p1'),
                                                {**commit('merge main'), 'parents': [{'sha': 'a'}, {'sha': 'b'}]}]), 0)

    def test_a_claude_co_author_line_alone_does_not_turn_attribution_on(self):
        # critic, PR #669: in a clone where the hook never runs (core.hooksPath elsewhere), Claude Code's own line marked one commit and
        # every other agent commit then counted as the owner's
        self.assertIsNone(metrics.owner_commits([commit('Build it', 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>'),
                                                 commit('Pi commit, no hook here')]))


class Autonomy(unittest.TestCase):
    def test_a_merge_with_an_owner_commit_is_not_autonomous(self):
        a = metrics.task_facts({**A, 'repo': 'a/b'}, GATES, A_STARTS)
        b = metrics.task_facts({**B, 'repo': 'a/b'}, GATES, B_STARTS)
        self.assertEqual(metrics.repo_table([a, b], T0, T0 + 86400)['a/b']['autonomy'], 0.5)    # A was sent back, B was not
        b['owner_commits'] = 0
        self.assertEqual(metrics.repo_table([a, b], T0, T0 + 86400)['a/b']['autonomy'], 0.5)
        b['owner_commits'] = 2                                      # the owner pushed two commits to B's PR himself
        row = metrics.repo_table([a, b], T0, T0 + 86400)['a/b']
        self.assertEqual(row['autonomy'], 0.0)
        self.assertEqual(row['owner_commits'], 2)


if __name__ == '__main__':
    unittest.main()
