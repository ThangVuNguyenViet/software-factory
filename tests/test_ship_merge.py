"""bin/ship merge, the terminal ship command (sf#165): pinned to the reviewed head, through the SDLC merge gate, then the loop's merge
event. GitHub, the gate and the loop are fakes; nothing runs for real."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))


def load():
    loader = importlib.machinery.SourceFileLoader('ship_merge', str(ROOT / 'libexec' / 'ship-merge'))
    spec = importlib.util.spec_from_loader('ship_merge', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


ship_merge = load()
HEAD = 'a' * 40


class FakeGitHub:
    def __init__(self, **pull):
        self.pull = {'state': 'open', 'merged': False, 'draft': False, 'mergeable': True, 'mergeable_state': 'clean',
                     'head': {'sha': HEAD, 'ref': 'feature'}, 'base': {'ref': 'main'}, **pull}  # fmt: skip
        self.calls = []
        self.merge_answers = []
        self.merge_answer = (True, {'merged': True, 'sha': 'm' * 40})

    def __call__(self, *args, stdin=None):
        self.calls.append((args[1], args[2], json.loads(stdin) if stdin else None))
        if args[1] == 'GET':
            return True, self.pull
        if args[2].endswith('/merge'):
            return self.merge_answers.pop(0) if self.merge_answers else self.merge_answer
        return True, {}


class ShipMerge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / 'local-ci'
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': tmp.name, 'PANE_SESSIONS_DB': os.path.join(tmp.name, 'no-pane.db'),
                                           'LOCAL_CI_DIR': str(self.state), 'LOCAL_CI_SESSION': ''})  # fmt: skip
        env.start()
        self.addCleanup(env.stop)
        import ledger

        # the person's Merge for this head (fix 8, sf#412)
        ledger.record_decision('o/r', 7, HEAD, 'Merge', page='/p/review.html', via='card', by='you')

    def notes(self):
        import ledger

        return {note['kind']: note for note in ledger.notes()}

    def assertNoComment(self, gh):
        self.assertFalse([c for c in gh.calls if c[1].endswith('/comments')], 'no script posts a PR comment (owner, 2026-11-17)')

    def ship(self, gh, notes=(), commit=None, ready=None, update=None):
        self.fired, self.said = [], []

        def fire(repo, pr, wait=False):
            self.fired.append((repo, pr, wait))
            return {'fired': 'merge', 'log': 'merge-events.log'}

        return ship_merge.ship('o/r', 7, commit, gh=gh, notes_of=lambda repo, pr: list(notes), fire=fire, ready=ready, out=self.said.append,
                               update=update, checkout='/checkout', sleep=lambda seconds: None)  # fmt: skip

    def test_merges_the_head_pinned_and_fires_the_loop(self):
        gh = FakeGitHub()
        done = self.ship(gh, commit=HEAD[:9])
        self.assertEqual(done['merged'], HEAD)
        merge = [c for c in gh.calls if c[1].endswith('/merge')]
        self.assertEqual(merge, [('PUT', 'repos/o/r/pulls/7/merge', {'sha': HEAD, 'merge_method': 'merge'})])
        self.assertEqual(self.fired, [('o/r', 7, False)])
        self.assertNoComment(gh)
        self.assertEqual(
            self.notes()['ship-merge']['text'], f"Merged at `{HEAD}` with the terminal ship command, on the owner's run of it."
        )
        self.assertTrue(self.notes()['ship-merge']['merged'])

    def test_a_missing_stage_is_a_printed_note_not_a_refusal_or_a_comment(self):
        gh = FakeGitHub()
        self.ship(gh, notes=['missing: research (Research checked and saved)'])
        self.assertNoComment(gh)
        self.assertIn('The SDLC merge gate said: missing: research', self.notes()['ship-merge']['text'])
        self.assertIn('Note: missing: research (Research checked and saved)', self.said)
        self.assertEqual(len(self.fired), 1)

    def test_a_head_that_moved_after_the_page_is_refused_and_nothing_merges(self):
        gh = FakeGitHub()
        with self.assertRaisesRegex(ship_merge.Refused, 'moved on to aaaaaaaaa after the page you saw'):
            self.ship(gh, commit='b' * 40)
        self.assertEqual([c[0] for c in gh.calls], ['GET'])
        self.assertEqual(self.fired, [])

    DIFF = 'diff --git a/f.py b/f.py\n--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-a\n+b\n'
    REBASED = 'diff --git a/f.py b/f.py\n--- a/f.py\n+++ b/f.py\n@@ -9 +9 @@\n-a\n+b\n'
    GREEN = ({'name': 'local/gate', 'state': 'SUCCESS', '__typename': 'StatusContext'},)

    def rebased(self, diff, checks):
        """Approved at bbbb with the patch-id of DIFF; the PR is now at aaaa (HEAD) with `diff` and `checks`."""
        gh = FakeGitHub()
        self.fired, self.said = [], []
        approved = ship_merge.same_change.patch_id(self.DIFF)
        run = lambda: ship_merge.ship('o/r', 7, 'b' * 40, gh=gh, notes_of=lambda repo, pr: [], out=self.said.append,
                                      fire=lambda repo, pr, wait=False: self.fired.append(pr) or {}, checkout='/checkout',
                                      sleep=lambda seconds: None, patch_id=approved, diff_of=lambda repo, pr: diff,
                                      checks_of=lambda repo, pr: checks)  # fmt: skip
        return gh, run

    def test_a_same_content_rebase_with_green_checks_merges_at_the_new_head(self):
        gh, run = self.rebased(self.REBASED, self.GREEN)
        done = run()
        self.assertEqual(done['merged'], HEAD)
        self.assertEqual([c[2]['sha'] for c in gh.calls if c[1].endswith('/merge')], [HEAD])
        line = next(said for said in self.said if 'only rebased' in said)
        self.assertRegex(
            line, r'^Merged at aaaaaaaaaaaa: same content as approved at bbbbbbbbbbbb, only rebased \(patch-id [0-9a-f]{12}\)\.$'
        )
        self.assertIn('only rebased', self.notes()['ship-merge']['text'])
        self.assertNoComment(gh)

    def test_a_same_content_rebase_merges_on_the_merge_kept_for_the_approved_head(self):
        # fix 8 with token retro 1: the person answered Merge on the page for bbbb; the rebased head aaaa has no card of its own.
        import ledger

        ledger.decision_path('o/r', 7, HEAD).unlink()
        ledger.record_decision('o/r', 7, 'b' * 40, 'Merge', via='card', by='you')
        _, run = self.rebased(self.REBASED, self.GREEN)
        self.assertEqual(run()['merged'], HEAD)
        ledger.record_decision('o/r', 7, 'b' * 40, 'Send back', via='card')
        _, run = self.rebased(self.REBASED, self.GREEN)
        with self.assertRaisesRegex(ship_merge.Refused, 'decided Send back, not Merge'):
            run()

    def test_a_changed_diff_or_red_checks_after_the_approval_are_refused(self):
        changed = self.DIFF.replace('+b', '+c')
        for diff, checks, why in ((changed, self.GREEN, 'content changed'), (self.REBASED, [{'name': 'tests', 'status': 'COMPLETED',
                                  'conclusion': 'FAILURE'}], 'not green: tests failure')):  # fmt: skip
            with self.subTest(why=why):
                gh, run = self.rebased(diff, checks)
                with self.assertRaises(ship_merge.Refused) as refused:
                    run()
                self.assertIn(why, str(refused.exception))
                self.assertFalse([c for c in gh.calls if c[1].endswith('/merge')])
                self.assertEqual(self.fired, [])

    def test_a_closed_pr_is_refused_and_a_merged_one_only_fires_the_loop(self):
        with self.assertRaisesRegex(ship_merge.Refused, 'the PR is closed'):
            self.ship(FakeGitHub(state='closed'))
        gh = FakeGitHub(state='closed', merged=True, merge_commit_sha='c' * 40)
        done = self.ship(gh)
        self.assertTrue(done['already'])
        self.assertEqual([c[0] for c in gh.calls], ['GET'])
        self.assertEqual(self.fired, [('o/r', 7, False)])

    def test_a_draft_is_marked_ready_first(self):
        readied = []
        self.ship(FakeGitHub(draft=True), ready=lambda: readied.append(1) or subprocess.CompletedProcess([], 0, '', ''))
        self.assertEqual(readied, [1])
        self.assertIn('Note: the PR was a draft; it is marked ready to merge.', self.said)

    def test_a_refused_merge_says_why_and_fires_nothing(self):
        gh = FakeGitHub()
        gh.merge_answer = (False, 'HTTP 409: Head branch was modified')
        with self.assertRaisesRegex(ship_merge.Refused, 'Head branch was modified. Nothing merged'):
            self.ship(gh)
        self.assertEqual(self.fired, [])
        self.assertTrue(self.progress()[-1].startswith('stopped #7: '), self.progress())

    def progress(self):
        path = self.state / 'trains' / 'o__r' / 'progress.txt'
        return [line.split(' ', 1)[1] for line in path.read_text().splitlines()] if path.exists() else []

    def test_each_stage_of_the_merge_is_a_progress_line(self):
        gh, new = FakeGitHub(mergeable=False, mergeable_state='dirty'), 'b' * 40
        update = lambda *a: {'head': new, 'files': [], 'log': '/l', 'rounds': 0, 'clean': True}
        self.ship(gh, commit=HEAD[:9], update=update)
        self.assertEqual(self.progress(), ['rebasing #7', f'merged #7 at {new[:9]}'])

    def test_a_pr_that_conflicts_with_main_is_brought_up_to_date_then_its_new_head_merges(self):
        gh, asked = FakeGitHub(mergeable=False, mergeable_state='dirty'), []
        new = 'b' * 40

        def update(repo, pr, branch, base, old):
            asked.append((repo, pr, branch, base, old))
            return {'head': new, 'files': ['a.py'], 'log': '/l/o__r#7.log', 'rounds': 1, 'clean': False}

        done = self.ship(gh, commit=HEAD[:9], update=update)
        self.assertEqual(asked, [('o/r', 7, 'feature', 'main', HEAD)])
        self.assertEqual((done['merged'], done['reviewed']), (new, HEAD))
        self.assertEqual([c[2] for c in gh.calls if c[1].endswith('/merge')], [{'sha': new, 'merge_method': 'merge'}])
        self.assertNoComment(gh)
        said = self.notes()['ship-merge update']
        self.assertEqual(said['head'], new)
        self.assertIn(f'https://github.com/o/r/compare/{HEAD}...{new}', said['text'])
        self.assertIn('`a.py` resolved by the agent', said['text'])
        self.assertIn(said['text'], self.said)
        self.assertEqual(len(self.fired), 1)

    def test_a_merge_github_refuses_as_not_mergeable_is_updated_and_merged(self):
        gh, new = FakeGitHub(), 'c' * 40
        gh.merge_answers = [(False, 'HTTP 405: Pull Request is not mergeable')] * 3
        done = self.ship(gh, update=lambda *a: {'head': new, 'files': [], 'log': None, 'rounds': 0, 'clean': True})
        self.assertEqual(done['merged'], new)
        self.assertEqual([c[2]['sha'] for c in gh.calls if c[1].endswith('/merge')], [HEAD, HEAD, HEAD, new])
        self.assertNoComment(gh)
        self.assertIn('cleanly', self.notes()['ship-merge update']['text'])

    # fix 8 (owner, 2026-11-26): baron #96-#98, fix PRs after a send-back, merged with no page or card anyone saw.

    def test_a_send_back_fix_pr_without_a_decision_cannot_merge(self):
        import ledger

        gh = FakeGitHub(number=8)
        with self.assertRaisesRegex(ship_merge.Refused, 'o/r#8 has no decision for head aaaaaaaaaaaa'):
            ship_merge.ship('o/r', 8, HEAD, gh=gh, notes_of=lambda repo, pr: [], fire=lambda *a, **k: {}, out=print, sleep=lambda s: None)
        self.assertFalse([c for c in gh.calls if str(c[2]).endswith('/merge')], 'nothing merged')
        ledger.record_decision('o/r', 8, HEAD, 'Merge', via='card', by='you')
        done = ship_merge.ship(
            'o/r', 8, HEAD, gh=gh, notes_of=lambda repo, pr: [], fire=lambda *a, **k: {}, out=print, sleep=lambda s: None
        )
        self.assertEqual(done['merged'], HEAD)

    def test_a_new_head_after_a_decision_needs_its_own_decision(self):
        import ledger

        moved = 'b' * 40  # the send-back's fix pushed to the same PR
        gh = FakeGitHub(head={'sha': moved, 'ref': 'feature'})
        with self.assertRaisesRegex(ship_merge.Refused, 'no decision for head bbbbbbbbbbbb'):
            self.ship(gh, commit=moved)
        ledger.record_decision('o/r', 7, moved, 'Send back', via='card')
        with self.assertRaisesRegex(ship_merge.Refused, 'was decided Send back, not Merge'):
            self.ship(gh, commit=moved)
        self.assertFalse([c for c in gh.calls if str(c[2]).endswith('/merge')])

    def test_the_gate_result_reads_as_notes(self):
        def fake(code, out):
            return lambda *a, **k: subprocess.CompletedProcess(a, code, out, '')

        original = ship_merge.run
        try:
            ship_merge.run = fake(0, 'ok')
            self.assertEqual(ship_merge.sdlc_notes('o/r', 7), [])
            ship_merge.run = fake(1, 'o/r#7 may not merge:\n  missing: ticket\n')
            self.assertEqual(ship_merge.sdlc_notes('o/r', 7), ['o/r#7 may not merge:', 'missing: ticket'])
            ship_merge.run = fake(2, 'GitHub could not be read')
            self.assertEqual(ship_merge.sdlc_notes('o/r', 7), ['the SDLC merge gate could not run (GitHub could not be read)'])
        finally:
            ship_merge.run = original


def git(*args, cwd):
    done = subprocess.run(['git', *args], cwd=cwd, text=True, capture_output=True, check=False)
    if done.returncode:
        raise AssertionError(f'git {args}: {done.stderr}')
    return done.stdout.strip()


class UpdateInAWorktree(unittest.TestCase):
    """Update against real git: a bare origin, main moved after the review, a fake resolver and a fake gate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.origin, self.checkout, self.logs = root / 'origin.git', root / 'checkout', root / 'logs'
        git('init', '-q', '--bare', '-b', 'main', str(self.origin), cwd=root)
        git('clone', '-q', str(self.origin), str(self.checkout), cwd=root)
        for key, value in (('user.name', 't'), ('user.email', 't@t'), ('commit.gpgsign', 'false')):
            git('config', key, value, cwd=self.checkout)
        (self.checkout / 'a.txt').write_text('one\n')
        (self.checkout / 'b.txt').write_text('base\n')
        git('add', '.', cwd=self.checkout)
        git('commit', '-qm', 'start', cwd=self.checkout)
        git('push', '-q', 'origin', 'main', cwd=self.checkout)
        git('switch', '-qc', 'feature', cwd=self.checkout)

    def branch_change(self, name, text):
        (self.checkout / name).write_text(text)
        git('commit', '-qam', f'feature {name}', cwd=self.checkout)
        git('push', '-q', 'origin', 'feature', cwd=self.checkout)
        return git('rev-parse', 'HEAD', cwd=self.checkout)

    def main_change(self, name, text):
        git('switch', '-q', 'main', cwd=self.checkout)
        (self.checkout / name).write_text(text)
        git('commit', '-qam', f'main {name}', cwd=self.checkout)
        git('push', '-q', 'origin', 'main', cwd=self.checkout)
        git('switch', '-q', 'feature', cwd=self.checkout)

    def update(self, resolver='true', gate='true'):
        env = {'SHIP_MERGE_RESOLVER': resolver, 'SHIP_MERGE_GATE': gate}
        return ship_merge.Update(self.checkout, env=env, log_dir=self.logs)

    def remote_head(self):
        return git('rev-parse', 'refs/heads/feature', cwd=self.origin)

    def worktrees(self):
        return git('worktree', 'list', cwd=self.checkout).count('\n') + 1

    def test_a_clean_main_merge_is_pushed_pinned_without_an_agent(self):
        old = self.branch_change('a.txt', 'two\n')
        self.main_change('b.txt', 'base moved\n')
        done = self.update(resolver='false')('o/r', 7, 'feature', 'main', old)
        self.assertTrue(done['clean'])
        self.assertEqual((done['rounds'], done['log']), (0, None))
        self.assertEqual(self.remote_head(), done['head'])
        self.assertEqual(git('show', f'{done["head"]}:b.txt', cwd=self.checkout), 'base moved')
        self.assertEqual(self.worktrees(), 1, 'the temporary worktree is gone')

    def test_a_real_conflict_is_resolved_by_the_agent_then_gated_and_pushed(self):
        old = self.branch_change('a.txt', 'feature\n')
        self.main_change('a.txt', 'main\n')
        resolver = 'sh -c \'printf "main\\nfeature\\n" > a.txt; echo resolved a.txt\' resolver'
        done = self.update(resolver=resolver)('o/r', 7, 'feature', 'main', old)
        self.assertEqual(done['files'], ['a.txt'])
        self.assertFalse(done['clean'])
        self.assertEqual(git('show', f'{done["head"]}:a.txt', cwd=self.checkout), 'main\nfeature')
        self.assertEqual(self.remote_head(), done['head'])
        self.assertIn('resolved a.txt', Path(done['log']).read_text())
        self.assertEqual(self.worktrees(), 1)

    def test_a_conflict_the_agent_leaves_is_refused_and_nothing_is_pushed(self):
        old = self.branch_change('a.txt', 'feature\n')
        self.main_change('a.txt', 'main\n')
        with self.assertRaisesRegex(ship_merge.Refused, 'left conflicts in a.txt'):
            self.update(resolver='true')('o/r', 7, 'feature', 'main', old)
        self.assertEqual(self.remote_head(), old)
        self.assertEqual(self.worktrees(), 1)

    def test_a_gate_that_fails_gets_one_agent_round_then_refuses(self):
        old = self.branch_change('a.txt', 'two\n')
        self.main_change('b.txt', 'base moved\n')
        with self.assertRaisesRegex(ship_merge.Refused, 'still fails after merging main and one fix round'):
            self.update(resolver='true', gate='false')('o/r', 7, 'feature', 'main', old)
        self.assertEqual(self.remote_head(), old)

    def test_the_agent_fixes_a_failing_gate_and_its_fix_is_committed(self):
        old = self.branch_change('a.txt', 'two\n')
        self.main_change('b.txt', 'base moved\n')
        fix = "sh -c 'echo ok > fixed.txt' fixer"
        done = self.update(resolver=fix, gate='test -f fixed.txt')('o/r', 7, 'feature', 'main', old)
        self.assertEqual(done['rounds'], 1)
        self.assertEqual(git('show', f'{done["head"]}:fixed.txt', cwd=self.checkout), 'ok')
        self.assertEqual(self.remote_head(), done['head'])


if __name__ == '__main__':
    unittest.main()
