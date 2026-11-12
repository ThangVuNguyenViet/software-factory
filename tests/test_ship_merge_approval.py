"""The owner approves by pressing Merge on GitHub (owner, 2026-11-12). bin/ship never waits for a typed `ship`: it records only the way
back, ends the approval page with the head sha, the PR link and the GitHub verdict line, and `verify-merge` loudly flags a merge of any
commit other than the one the page showed."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIP = ROOT / 'bin' / 'ship'
VERDICT_LINE = 'Merge on GitHub when this is right; comment or request changes to send it back.'


class ShipMergeApproval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = root / 'repo'
        self.report = root / 'report'
        self.repo.mkdir()
        sysctl = root / 'sysctl'
        sysctl.write_text('#!/bin/sh\necho 1\n')
        sysctl.chmod(0o755)
        # A stand-in gh: `pr view` prints pr.json, `pr comment` keeps its body in comment.md.
        self.pull = root / 'pr.json'
        self.comment = root / 'comment.md'
        gh = root / 'gh'
        gh.write_text(f'#!/bin/sh\nif [ "$2" = view ]; then cat {self.pull}; elif [ "$2" = comment ]; then cat > {self.comment}; fi\n')
        gh.chmod(0o755)
        self.env = {
            **os.environ,
            'SHIP_SYSCTL': str(sysctl),
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'SHIP_GH': str(gh),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
            # The fake github.com remote must fail at once, with no network call.
            'GIT_SSH_COMMAND': 'false',
        }
        self.env.pop('DSH_SUPERAGENT_GITHUB_REPOSITORY', None)
        self.git('init', '-q', '-b', 'main')
        self.write('ship.json', json.dumps({'gate': 'true'}))
        self.write('a.py', 'a = 1\n')
        self.commit('base')
        self.git('switch', '-qc', 'work')
        self.write('b.py', 'b = 2\n')
        self.commit('work')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, name, text):
        (self.repo / name).write_text(text)

    def commit(self, message):
        self.git('add', '-A')
        self.git('commit', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def ship(self, *args):
        return subprocess.run([str(SHIP), *args], cwd=self.repo, env=self.env, check=False, text=True, capture_output=True)

    def request(self):
        """A passed gate, a review and a graph, then request-approval for PR 7: the commit the page shows."""
        self.assertEqual(self.ship('gate', '--report', str(self.report), '--base', 'main').returncode, 0)
        (self.report / 'review.md').write_text('# Review\n\n**Blocking**\n\n- None.\n')
        (self.report / 'system.md').write_text('## Flow\n\n```mermaid\nflowchart TD\n  a --> b\n```\n')
        done = self.ship('request-approval', '--report', str(self.report), '--summary', 'Adds b', '--pr', '7')
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.git('rev-parse', 'HEAD'), done

    def test_the_approval_page_ends_with_the_head_sha_the_pr_and_the_github_verdict_line(self):
        self.git('remote', 'add', 'origin', 'git@github.com:owner/app.git')
        # No branch on this fake remote, so request-approval cannot check what is pushed; a failed ls-remote is skipped.
        commit, done = self.request()
        approval = (self.report / 'approval.md').read_text()
        self.assertIn(f'This page shows commit `{commit}`', approval)
        self.assertTrue(approval.rstrip().endswith(VERDICT_LINE), approval[-300:])
        self.assertIn('https://github.com/owner/app/pull/7', approval)
        self.assertIn(VERDICT_LINE, done.stdout)
        for said in (done.stdout, approval):
            self.assertNotRegex(said, r'(?i)reply `?ship|say ship|changes: <notes>')

    def test_ship_cannot_be_recorded_as_a_verdict_and_merge_needs_the_page_commit(self):
        self.request()
        self.assertNotEqual(self.ship('record', 'ship', '--report', str(self.report)).returncode, 0)
        # The local merge action takes the page's commit, never a recorded word.
        self.assertNotEqual(self.ship('merge', '--report', str(self.report), '--pr', '7').returncode, 0)
        self.assertEqual(self.ship('record', 'changes', '--report', str(self.report), '--notes', 'bigger').returncode, 0)

    def test_a_merge_of_the_reviewed_commit_passes(self):
        commit, _ = self.request()
        done = self.ship('verify-merge', '--report', str(self.report), '--merged-head', commit, '--merge-commit', 'm' * 40)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads((self.report / 'merge-check.json').read_text())['ok'])

    def test_the_same_merge_reported_twice_returns_the_stored_result_and_comments_once(self):
        reviewed, _ = self.request()
        self.write('c.py', 'c = 3\n')
        later = self.commit('pushed after the page')
        args = ('verify-merge', '--report', str(self.report), '--pr', '7', '--merged-head', later, '--comment')
        first = self.ship(*args, '--source', 'event')
        self.comment.unlink()
        second = self.ship(*args, '--source', 'github')
        self.assertEqual((first.returncode, second.returncode), (3, 3))
        self.assertFalse(self.comment.exists(), 'a repeat posts nothing')
        one, two = (json.loads(done.stdout.strip().splitlines()[-1]) for done in (first, second))
        self.assertEqual(one['key'], two['key'])
        self.assertEqual(one['at'], two['at'])
        self.assertTrue(one['key'].endswith(f'#7@{later}'))
        self.assertEqual(two['reviewed'], reviewed)

    def test_a_merge_of_a_later_commit_is_reported_loudly_with_a_revert_proposal_and_nothing_reverted(self):
        reviewed, _ = self.request()
        self.write('c.py', 'c = 3\n')
        later = self.commit('pushed after the page')
        done = self.ship('verify-merge', '--report', str(self.report), '--merged-head', later, '--merge-commit', 'abc1234' * 5, '--comment')
        self.assertEqual(done.returncode, 3)
        self.assertIn('UNREVIEWED MERGE on PR 7', done.stderr)
        self.assertIn(f'it merged {later[:9]}, but the review page showed {reviewed[:9]}', done.stderr)
        self.assertIn('pushed after the page', done.stderr)
        self.assertIn('git revert -m 1 ' + 'abc1234' * 5, done.stderr)
        check = json.loads((self.report / 'merge-check.json').read_text())
        self.assertFalse(check['ok'])
        self.assertEqual((check['reviewed'], check['merged']), (reviewed, later))
        self.assertIn('UNREVIEWED MERGE', self.comment.read_text())
        # The verifier proposes; it never touches the branch.
        self.assertEqual(self.git('rev-parse', 'HEAD'), later)

    def test_without_a_merge_event_it_asks_github(self):
        commit, _ = self.request()
        self.pull.write_text(json.dumps({'state': 'MERGED', 'headRefOid': 'f' * 40, 'mergeCommit': {'oid': 'e' * 40}, 'url': 'u'}))
        done = self.ship('verify-merge', '--report', str(self.report))
        self.assertEqual(done.returncode, 3)
        self.assertIn(f'the review page showed {commit[:9]}', done.stderr)
        self.pull.write_text(json.dumps({'state': 'OPEN', 'headRefOid': commit, 'mergeCommit': None}))
        self.assertEqual(self.ship('verify-merge', '--report', str(self.report)).returncode, 2)

    def test_a_merge_with_no_review_page_at_all_is_flagged(self):
        done = self.ship('verify-merge', '--report', str(self.report), '--pr', '9', '--merged-head', 'a' * 40)
        self.assertEqual(done.returncode, 3)
        self.assertIn('no review page was built', done.stderr)

    def test_a_published_page_stamped_with_another_commit_is_flagged_even_when_the_merge_matches_the_pin(self):
        commit, _ = self.request()
        (self.report / 'review.html').write_text(f'<meta name="ship-review" content="commit={"0" * 40} inputs=ab">')
        done = self.ship('verify-merge', '--report', str(self.report), '--merged-head', commit)
        self.assertEqual(done.returncode, 3)
        self.assertIn('stamped 000000000', done.stderr)


# Owner-facing templates and rules: none may tell the owner to type a verdict word or show a Ship button.
TEMPLATES = [
    ROOT / 'ao' / 'orchestrator-rules.md',
    ROOT / 'ao' / 'worker-rules.md',
    ROOT / 'procedures' / 'ship.procedure.yaml',
    ROOT / 'bin' / 'ship',
    ROOT / 'README.md',
    ROOT / 'loop' / 'scripts' / 'loop.py',
    ROOT / 'loop' / 'loop.yaml',
    *sorted((ROOT / 'skills').rglob('*.md')),
]
FORBIDDEN = re.compile(r'(?i)say ship|ship button|reply `?ship|answer `ship`|changes: <notes>|`ship` or `changes|after the owner.s `ship`')


class NoTypedVerdictWords(unittest.TestCase):
    def test_no_template_or_rule_asks_for_ship_or_shows_a_ship_button(self):
        found = [
            f'{path.relative_to(ROOT)}:{number}: {line.strip()}'
            for path in TEMPLATES
            for number, line in enumerate(path.read_text().splitlines(), 1)
            if FORBIDDEN.search(line)
        ]
        self.assertEqual(found, [], '\n'.join(found))

    def test_the_worker_rules_say_how_the_owner_answers_and_that_workers_never_wait_for_ship(self):
        rules = (ROOT / 'ao' / 'worker-rules.md').read_text()
        self.assertIn(VERDICT_LINE, rules)
        self.assertIn('head sha', rules)
        self.assertIn('ship verify-merge', (ROOT / 'ao' / 'orchestrator-rules.md').read_text())


if __name__ == '__main__':
    unittest.main()
