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
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': tmp.name, 'SHIP_ORCA_DB': os.path.join(tmp.name, 'no-orca.db'),
                                           'LOCAL_CI_DIR': str(self.state), 'LOCAL_CI_SESSION': ''})  # fmt: skip
        env.start()
        self.addCleanup(env.stop)
        import ledger

        quiet = mock.patch.object(
            ship_merge.ui_baseline, 'promote', lambda *args, **kwargs: {'head': None, 'note': None}
        )  # promotion has its own tests
        quiet.start()
        self.addCleanup(quiet.stop)
        # the person's Merge for this head (fix 8, sf#412)
        ledger.record_decision('o/r', 7, HEAD, 'Merge', page='/p/review.html', via='card', by='you')

    def notes(self):
        import ledger

        return {note['kind']: note for note in ledger.notes()}

    def assertNoComment(self, gh):
        self.assertFalse([c for c in gh.calls if c[1].endswith('/comments')], 'no script posts a PR comment (owner, 2026-11-17)')

    def ship(self, gh, notes=(), commit=None, ready=None, update=None, promote=None):
        self.fired, self.said = [], []

        def fire(repo, pr, wait=False):
            self.fired.append((repo, pr, wait))
            return {'fired': 'merge', 'log': 'merge-events.log'}

        return ship_merge.ship('o/r', 7, commit, gh=gh, notes_of=lambda repo, pr: list(notes), fire=fire, ready=ready, out=self.said.append,
                               update=update, checkout='/checkout', sleep=lambda seconds: None, promote=promote)  # fmt: skip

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

    def test_a_promoted_baseline_is_merged_as_the_new_head_and_noted(self):
        gh, asked = FakeGitHub(), []
        new = 'c' * 40

        def promote(repo, pr, branch, base, head, checkout):
            asked.append((repo, pr, branch, base, head, checkout))
            gh.pull['head']['sha'] = new  # GitHub sees the pushed commit
            return {'head': new, 'note': 'promoted the reviewed UI baseline (pairing-default-1440) in ccccccccc on feature'}

        done = self.ship(gh, promote=promote)
        self.assertEqual(asked, [('o/r', 7, 'feature', 'main', HEAD, '/checkout')])
        self.assertEqual([c[2] for c in gh.calls if c[1].endswith('/merge')], [{'sha': new, 'merge_method': 'merge'}])
        self.assertEqual(done['merged'], new)
        self.assertIn('Promoted the reviewed UI baseline', self.notes()['ship-merge']['text'])

    def test_a_note_from_promotion_is_printed_and_the_merge_goes_on_at_the_same_head(self):
        gh = FakeGitHub()
        done = self.ship(gh, promote=lambda *args: {'head': None, 'note': 'no baseline (docs/ui/journeys.json is not in this repository)'})
        self.assertEqual(done['merged'], HEAD)
        self.assertIn('Note: no baseline (docs/ui/journeys.json is not in this repository)', self.said)

    def test_a_missing_stage_is_a_printed_note_not_a_refusal_or_a_comment(self):
        gh = FakeGitHub()
        self.ship(gh, notes=['missing: research (Research checked and saved)'])
        self.assertNoComment(gh)
        self.assertIn('Advisory notes (none stopped the merge): missing: research', self.notes()['ship-merge']['text'])
        self.assertIn('Note: missing: research (Research checked and saved)', self.said)
        self.assertEqual(len(self.fired), 1)

    def test_a_head_that_moved_after_the_page_is_a_note_and_the_current_head_merges(self):
        # Advisory since 2026-12-03 (owner): the owner's command merges; the moved head is said, not refused.
        gh = FakeGitHub()
        done = self.ship(gh, commit='b' * 40)
        self.assertEqual(done['merged'], HEAD)
        self.assertEqual([c[0] for c in gh.calls], ['GET', 'PUT'])
        self.assertTrue(any('moved on to aaaaaaaaa after the page the owner saw' in note for note in done['notes']))
        self.assertEqual(len(self.fired), 1)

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
        done = run()  # advisory since 2026-12-03 (owner): a Send back is a note, the merge goes on
        self.assertEqual(done['merged'], HEAD)
        self.assertTrue(any('decided Send back, not Merge' in note for note in done['notes']))

    def test_a_changed_diff_or_red_checks_after_the_approval_are_notes_and_it_merges(self):
        changed = self.DIFF.replace('+b', '+c')
        for diff, checks, why in ((changed, self.GREEN, 'content changed'), (self.REBASED, [{'name': 'tests', 'status': 'COMPLETED',
                                  'conclusion': 'FAILURE'}], 'not green: tests failure')):  # fmt: skip
            with self.subTest(why=why):
                gh, run = self.rebased(diff, checks)
                done = run()
                self.assertTrue(any(why in note for note in done['notes']), done['notes'])
                self.assertEqual([c[2]['sha'] for c in gh.calls if c[1].endswith('/merge')], [HEAD])
                self.assertEqual(len(self.fired), 1)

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
        update = lambda *a: {'head': new}
        self.ship(gh, commit=HEAD[:9], update=update)
        self.assertEqual(self.progress(), ['rebasing #7', f'merged #7 at {new[:9]}'])

    def test_a_pr_that_conflicts_with_main_is_brought_up_to_date_then_its_new_head_merges(self):
        gh, asked = FakeGitHub(mergeable=False, mergeable_state='dirty'), []
        new = 'b' * 40

        def update(repo, pr, branch, base, old):
            asked.append((repo, pr, branch, base, old))
            return {'head': new}

        done = self.ship(gh, commit=HEAD[:9], update=update)
        self.assertEqual(asked, [('o/r', 7, 'feature', 'main', HEAD)])
        self.assertEqual((done['merged'], done['reviewed']), (new, HEAD))
        self.assertEqual([c[2] for c in gh.calls if c[1].endswith('/merge')], [{'sha': new, 'merge_method': 'merge'}])
        self.assertNoComment(gh)
        said = self.notes()['ship-merge update']
        self.assertEqual(said['head'], new)
        self.assertIn(f'https://github.com/o/r/compare/{HEAD}...{new}', said['text'])
        self.assertIn('cleanly', said['text'])
        self.assertIn(said['text'], self.said)
        self.assertEqual(len(self.fired), 1)

    def test_a_merge_github_refuses_as_not_mergeable_is_updated_and_merged(self):
        gh, new = FakeGitHub(), 'c' * 40
        gh.merge_answers = [(False, 'HTTP 405: Pull Request is not mergeable')] * 3
        done = self.ship(gh, update=lambda *a: {'head': new})
        self.assertEqual(done['merged'], new)
        self.assertEqual([c[2]['sha'] for c in gh.calls if c[1].endswith('/merge')], [HEAD, HEAD, HEAD, new])
        self.assertNoComment(gh)
        self.assertIn('cleanly', self.notes()['ship-merge update']['text'])

    # fix 8 (owner, 2026-11-26): baron #96-#98, fix PRs after a send-back, merged with no page or card anyone saw.

    def test_a_send_back_fix_pr_without_a_decision_merges_with_a_note(self):
        # Advisory since 2026-12-03 (owner): no Merge answer is a note on the merge, not a refusal.
        import ledger

        gh = FakeGitHub(number=8)
        done = ship_merge.ship(
            'o/r', 8, HEAD, gh=gh, notes_of=lambda repo, pr: [], fire=lambda *a, **k: {}, out=print, sleep=lambda s: None
        )
        self.assertEqual(done['merged'], HEAD)
        self.assertTrue(any('o/r#8 has no Merge answer for head aaaaaaaaaaaa' in note for note in done['notes']))
        ledger.record_decision('o/r', 8, HEAD, 'Merge', via='card', by='you')
        gh = FakeGitHub(number=8)
        done = ship_merge.ship(
            'o/r', 8, HEAD, gh=gh, notes_of=lambda repo, pr: [], fire=lambda *a, **k: {}, out=print, sleep=lambda s: None
        )
        self.assertEqual(done['merged'], HEAD)
        self.assertEqual(done['notes'], [])

    def test_a_new_head_after_a_decision_is_noted_and_merges(self):
        import ledger

        moved = 'b' * 40  # the send-back's fix pushed to the same PR
        gh = FakeGitHub(head={'sha': moved, 'ref': 'feature'})
        done = self.ship(gh, commit=moved)
        self.assertTrue(any('no Merge answer for head bbbbbbbbbbbb' in note for note in done['notes']))
        ledger.record_decision('o/r', 7, moved, 'Send back', via='card')
        done = self.ship(gh, commit=moved)
        self.assertTrue(any('was decided Send back, not Merge' in note for note in done['notes']))
        self.assertEqual(done['merged'], moved)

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
            self.assertEqual(ship_merge.sdlc_notes('o/r', 7), ['the merge checks could not run (GitHub could not be read)'])
        finally:
            ship_merge.run = original


def git(*args, cwd):
    done = subprocess.run(['git', *args], cwd=cwd, text=True, capture_output=True, check=False)
    if done.returncode:
        raise AssertionError(f'git {args}: {done.stderr}')
    return done.stdout.strip()


class UpdateInAWorktree(unittest.TestCase):
    """Update against real git: a bare origin, main moved after the review, and a fake gate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': str(root / 'ledger')})
        env.start()
        self.addCleanup(env.stop)
        self.origin, self.checkout = root / 'origin.git', root / 'checkout'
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

    def update(self, gate='true'):
        return ship_merge.Update(self.checkout, env={'SHIP_MERGE_GATE': gate})

    def notes(self):
        import ledger

        return ledger.notes()

    def remote_head(self):
        return git('rev-parse', 'refs/heads/feature', cwd=self.origin)

    def worktrees(self):
        return git('worktree', 'list', cwd=self.checkout).count('\n') + 1

    def test_a_clean_main_merge_is_pushed_pinned_without_an_agent(self):
        old = self.branch_change('a.txt', 'two\n')
        self.main_change('b.txt', 'base moved\n')
        done = self.update()('o/r', 7, 'feature', 'main', old)
        self.assertEqual(self.remote_head(), done['head'])
        self.assertEqual(git('show', f'{done["head"]}:b.txt', cwd=self.checkout), 'base moved')
        self.assertEqual(self.worktrees(), 1, 'the temporary worktree is gone')

    def test_a_real_conflict_stops_clean_with_a_note_naming_the_files_and_starts_no_agent(self):
        old = self.branch_change('a.txt', 'feature\n')
        self.main_change('a.txt', 'main\n')
        spawn = mock.patch.object(ship_merge.subprocess, 'run', wraps=ship_merge.subprocess.run)
        refused = self.assertRaisesRegex(ship_merge.Refused, 'conflicts with feature in a.txt.*no agent started')
        with spawn as spawned, refused:
            self.update()('o/r', 7, 'feature', 'main', old)
        self.assertFalse([c for c in spawned.call_args_list if 'claude' in ' '.join(map(str, c.args[0]))])
        self.assertEqual(self.remote_head(), old)
        self.assertEqual(self.worktrees(), 1)
        note = next(n for n in self.notes() if n['kind'] == 'ship-merge conflict')
        self.assertIn('a.txt', note['text'])
        self.assertEqual((note['repo'], note['pr'], note['head']), ('o/r', 7, old))
        self.assertEqual(git('status', '--porcelain', cwd=self.checkout), '')

    def test_a_failing_gate_is_a_note_and_the_update_is_still_pushed(self):
        # Advisory since 2026-12-03 (owner): the gate after the base merge no longer decides whether the PR merges.
        old = self.branch_change('a.txt', 'two\n')
        self.main_change('b.txt', 'base moved\n')
        done = self.update(gate='false')('o/r', 7, 'feature', 'main', old)
        self.assertEqual(self.remote_head(), done['head'])
        self.assertTrue(done['gateFailed'] is not None)
        self.assertIn('FAILED (advisory, merged anyway)', ship_merge.update_note('o/r', old, 'main', done))
        self.assertEqual(self.worktrees(), 1)


if __name__ == '__main__':
    unittest.main()


class PromoteBaseline(unittest.TestCase):
    """libexec/ui_baseline.promote against real git: a bare origin, a PR branch, the author's worktree with its after images, and stand-ins
    for the project's two node scripts (baron has the real ones)."""

    AFFECTED = "console.log(JSON.stringify({affected: process.env.AFFECTED.split(',')}))"
    PROMOTE = """
import fs from 'node:fs'; import path from 'node:path';
const a = process.argv.slice(2), dir = a[0], pr = a[a.indexOf('--pr') + 1], commit = a[a.indexOf('--commit') + 1];
const manifest = fs.existsSync('docs/ui/baseline/manifest.json') ? JSON.parse(fs.readFileSync('docs/ui/baseline/manifest.json')) : {images: {}};
for (const f of fs.readdirSync(dir, {recursive: true}).filter((f) => f.endsWith('-actual.png'))) {
  const [testDir, screen, file] = f.split('/');
  const name = `${screen}/${file.replace('-actual.png', '')}-${testDir.split('-').pop()}.png`;
  fs.mkdirSync(path.join('docs/ui/baseline', screen), {recursive: true});
  fs.copyFileSync(path.join(dir, f), path.join('docs/ui/baseline', name));
  manifest.images[name] = {pr, commit};
}
fs.writeFileSync('docs/ui/baseline/manifest.json', JSON.stringify(manifest, null, 2));
"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.origin, self.checkout, self.author = root / 'origin.git', root / 'checkout', root / 'author'
        git('init', '-q', '--bare', '-b', 'main', str(self.origin), cwd=root)
        git('clone', '-q', str(self.origin), str(self.checkout), cwd=root)
        for key, value in (('user.name', 't'), ('user.email', 't@t'), ('commit.gpgsign', 'false')):
            git('config', key, value, cwd=self.checkout)
        (self.checkout / 'docs/ui/baseline/pairing').mkdir(parents=True)
        (self.checkout / 'docs/ui/baseline/home').mkdir(parents=True)
        (self.checkout / 'scripts/ui').mkdir(parents=True)
        (self.checkout / 'docs/ui/journeys.json').write_text(json.dumps({'screens': [{'id': 'pairing'}, {'id': 'home'}]}))
        (self.checkout / 'docs/ui/baseline/pairing/default-1440.png').write_text('old pairing')
        (self.checkout / 'docs/ui/baseline/home/default-1440.png').write_text('old home')
        (self.checkout / 'scripts/ui/affected-screens.mjs').write_text(self.AFFECTED)
        (self.checkout / 'scripts/ui/promote-baseline.mjs').write_text(self.PROMOTE)
        git('add', '.', cwd=self.checkout)
        git('commit', '-qm', 'start', cwd=self.checkout)
        git('push', '-q', 'origin', 'main', cwd=self.checkout)
        git('switch', '-qc', 'feature', cwd=self.checkout)
        (self.checkout / 'change.txt').write_text('a screen change\n')
        git('add', '.', cwd=self.checkout)
        git('commit', '-qm', 'feature', cwd=self.checkout)
        git('push', '-q', 'origin', 'feature', cwd=self.checkout)
        self.head = git('rev-parse', 'HEAD', cwd=self.checkout)
        git('switch', '-q', 'main', cwd=self.checkout)
        git('worktree', 'add', '-q', str(self.author), 'feature', cwd=self.checkout)
        results = self.author / 'test-results'
        for test_dir, screen, text in (
            ('pairing-default-1440', 'pairing', 'new pairing'),
            ('screens--home-default-1440', 'home', 'new home'),
        ):
            (results / test_dir / screen).mkdir(parents=True)
            (results / test_dir / screen / 'default-actual.png').write_text(text)
            (results / test_dir / screen / 'default-expected.png').write_text('the baseline')

    def promote(self, affected):
        with mock.patch.dict(os.environ, {'AFFECTED': affected}):
            return ship_merge.ui_baseline.promote('o/r', 7, 'feature', 'main', self.head, self.checkout)

    def on_remote(self, path):
        return git('show', f'refs/heads/feature:{path}', cwd=self.origin)

    def test_only_the_images_of_touched_screens_are_promoted_and_pushed_to_the_pr_branch(self):
        done = self.promote('pairing')
        self.assertEqual(done['head'], git('rev-parse', 'refs/heads/feature', cwd=self.origin))
        self.assertEqual(self.on_remote('docs/ui/baseline/pairing/default-1440.png'), 'new pairing')
        self.assertEqual(self.on_remote('docs/ui/baseline/home/default-1440.png'), 'old home', 'an untouched screen keeps its bytes')
        manifest = json.loads(self.on_remote('docs/ui/baseline/manifest.json'))
        self.assertEqual(manifest['images'], {'pairing/default-1440.png': {'pr': '7', 'commit': self.head}})
        self.assertIn('left alone', done['note'])
        self.assertEqual(git('worktree', 'list', cwd=self.checkout).count('\n'), 1, 'only the author worktree remains besides the checkout')

    def test_a_repository_without_a_journey_map_prints_no_baseline(self):
        # the PR branch has no map
        (self.author / 'docs/ui/journeys.json').unlink()
        git('commit', '-qam', 'no map', cwd=self.author)
        git('push', '-q', 'origin', 'feature', cwd=self.author)
        head = git('rev-parse', 'HEAD', cwd=self.author)
        done = ship_merge.ui_baseline.promote('o/r', 7, 'feature', 'main', head, self.checkout)
        self.assertEqual(done, {'head': None, 'note': 'no baseline (docs/ui/journeys.json is not in this repository)'})

    def test_no_after_images_or_no_touched_screen_changes_nothing(self):
        done = self.promote('')
        self.assertIsNone(done['head'])
        self.assertIn('touches no screen', done['note'])
        for image in (self.author / 'test-results').rglob('*-actual.png'):
            image.unlink()
        self.assertIn('no actual images', self.promote('pairing')['note'])

    def test_a_failing_script_is_a_note_not_an_exception(self):
        done = ship_merge.ui_baseline.promote('o/r', 7, 'feature', 'main', self.head, None)
        self.assertEqual(done, {'head': None, 'note': 'no baseline: no checkout of the repository on this machine'})
        done = ship_merge.ui_baseline.promote('o/r', 7, 'feature', 'main', 'f' * 40, self.checkout)
        self.assertIsNone(done['head'])
        self.assertIn('not promoted', done['note'])
