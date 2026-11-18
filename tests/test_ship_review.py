"""bin/ship's old merge through AO (`ao pr merge <n> --url --expected-head-sha <approved commit>`), and `ship review`, removed: the one
code review is AO's native review once per head (tests/test_ship_one_review.py). Stand-in `ao` and `gh` log their calls and answer from
files."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SHIP = Path(__file__).resolve().parent.parent / 'bin' / 'ship'
URL = 'https://github.com/o/r/pull/7'

# A stand-in that appends its arguments to $STUB_LOG and prints $STUB_DIR/<tool>-<first two args>.json, or nothing.
STUB = """#!/usr/bin/env python3
import json, os, sys
tool = os.path.basename(sys.argv[0])
open(os.environ['STUB_LOG'], 'a').write(json.dumps([tool, *sys.argv[1:]]) + '\\n')
answer = os.path.join(os.environ['STUB_DIR'], tool + '-' + '-'.join(sys.argv[1:3]) + '.out')
if os.path.exists(answer):
    print(open(answer).read())
code = os.path.join(os.environ['STUB_DIR'], tool + '-' + '-'.join(sys.argv[1:3]) + '.code')
sys.exit(int(open(code).read()) if os.path.exists(code) else 0)
"""


class ShipThroughAO(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = root / 'repo'
        self.report = root / 'report'
        self.stubs = root / 'stubs'
        self.log = root / 'calls.jsonl'
        self.repo.mkdir()
        self.stubs.mkdir()
        for tool in ('ao', 'gh'):
            (self.stubs / tool).write_text(STUB)
            (self.stubs / tool).chmod(0o755)
        self.env = {
            **os.environ,
            'SHIP_AO': str(self.stubs / 'ao'),
            'SF_HARNESS': 'ao',
            'SHIP_RUNS_DIR': str(self.stubs.parent / 'ship-runs'),
            'SHIP_GH': str(self.stubs / 'gh'),
            'STUB_LOG': str(self.log),
            'SHIP_REPO': 'o/r',
            'STUB_DIR': str(self.stubs),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.git('init', '-q', '-b', 'main')
        self.commit('a.py', 'a = 1\n', 'base')
        self.git('switch', '-qc', 'work')
        self.commit('b.py', 'b = 2\n', 'first change')
        self.pull()

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text, message):
        (self.repo / name).write_text(text)
        self.git('add', '.')
        self.git('commit', '-qm', message)

    def pull(self, base='main'):
        """GitHub's REST answer for PR 7 (`gh api -X GET repos/o/r/pulls/7`): its URL and its base."""
        self.answer('gh', 'api -X', json.dumps({'html_url': URL, 'number': 7, 'base': {'ref': base}}))

    def answer(self, tool, first_two, text, code=0):
        stem = self.stubs / f'{tool}-{first_two.replace(" ", "-")}'
        stem.with_suffix('.out').write_text(text)
        stem.with_suffix('.code').write_text(str(code))

    def ship(self, *args):
        return subprocess.run([str(SHIP), *args], cwd=self.repo, env=self.env, check=False, text=True, capture_output=True)

    def calls(self, tool):
        return [call[1:] for call in map(json.loads, self.log.read_text().splitlines()) if call[0] == tool] if self.log.exists() else []

    def test_ship_review_is_removed_and_says_what_replaced_it(self):
        done = self.ship('review', 'trigger', '--report', str(self.report), '--pr', '7')
        self.assertEqual(done.returncode, 1)
        self.assertIn("the one code review is the harness's own, started at most once per head", done.stderr)
        self.assertEqual(self.calls('ao'), [], 'a removed step reaches AO')

    def approve(self, commit=None):
        self.report.mkdir(exist_ok=True)
        commit = commit or self.git('rev-parse', 'HEAD')
        (self.report / 'request.json').write_text(json.dumps({'commit': commit, 'pr': '7', 'stackedOn': None}))
        (self.report / 'verdicts.jsonl').write_text(json.dumps({'verdict': 'ship', 'commit': commit}) + '\n')
        return commit

    def test_merge_asks_ao_to_merge_exactly_the_approved_head(self):
        approved = self.approve()
        self.pull('main')
        done = self.ship('merge', '--report', str(self.report), '--pr', URL)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(['pr', 'merge', '7', '--url', URL, '--expected-head-sha', approved], self.calls('ao'))
        self.assertFalse([c for c in self.calls('gh') if c[:2] == ['pr', 'merge']], 'gh never merges')
        self.assertTrue(all(c[:3] == ['api', '-X', 'GET'] for c in self.calls('gh')), 'only REST reads, no GraphQL')
        self.assertEqual(json.loads((self.report / 'merged.json').read_text())['commit'], approved)

    def test_the_old_merge_under_another_harness_merges_nothing_and_never_calls_ao(self):
        self.approve()
        self.pull('main')
        self.env['SF_HARNESS'] = 'claude-project'
        done = self.ship('merge', '--report', str(self.report), '--pr', URL)
        self.assertEqual(done.returncode, 1)
        self.assertIn('nothing merged: the claude-project harness merges nothing', done.stderr)
        self.assertEqual(self.calls('ao'), [])
        self.assertFalse((self.report / 'merged.json').exists())

    def test_merge_refuses_without_the_owners_ship_or_on_a_moved_branch(self):
        self.approve()
        (self.report / 'verdicts.jsonl').write_text(json.dumps({'verdict': 'changes', 'commit': 'x'}) + '\n')
        self.assertIn('not `ship`', self.ship('merge', '--report', str(self.report), '--pr', URL).stderr)
        self.approve()
        self.commit('b.py', 'b = 9\n', 'after approval')
        self.assertIn('not at the commit the owner approved', self.ship('merge', '--report', str(self.report), '--pr', URL).stderr)
        self.assertFalse([c for c in self.calls('ao') if c[:2] == ['pr', 'merge']])

    def test_a_merge_ao_refuses_records_nothing(self):
        self.approve()
        self.pull('main')
        self.answer('ao', 'pr merge', 'head changed', code=1)
        done = self.ship('merge', '--report', str(self.report), '--pr', URL)
        self.assertEqual(done.returncode, 1)
        self.assertFalse((self.report / 'merged.json').exists())

    def test_a_stacked_pr_waits_for_the_one_below(self):
        approved = self.approve()
        request = json.loads((self.report / 'request.json').read_text())
        (self.report / 'request.json').write_text(json.dumps({**request, 'stackedOn': 'below', 'commit': approved}))
        self.pull('below')
        done = self.ship('merge', '--report', str(self.report), '--pr', URL)
        self.assertIn('ship that one first', done.stderr)

    def test_a_pr_below_that_changed_after_this_one_was_built_stops_the_merge(self):
        # The PR below merged (base is now main) at a head this branch does not contain; read through REST, never `gh pr list`.
        approved = self.approve()
        request = json.loads((self.report / 'request.json').read_text())
        (self.report / 'request.json').write_text(json.dumps({**request, 'stackedOn': 'below', 'commit': approved}))
        self.git('switch', '-qc', 'elsewhere', 'main')
        self.commit('c.py', 'c = 3\n', 'not in work')
        foreign = self.git('rev-parse', 'HEAD')
        self.git('switch', '-q', 'work')
        gh = self.stubs / 'gh'
        gh.write_text(
            '#!/usr/bin/env python3\nimport json, os, sys\n'
            "open(os.environ['STUB_LOG'], 'a').write(json.dumps(['gh', *sys.argv[1:]]) + '\\n')\n"
            'path = sys.argv[4]\n'
            "if 'pulls?state=closed' in path:\n"
            f"    print(json.dumps([{{'merged_at': '2026-11-12T00:00:00Z', 'head': {{'sha': '{foreign}'}}}}]))\n"
            'else:\n'
            f"    print(json.dumps({{'html_url': '{URL}', 'base': {{'ref': 'main'}}}}))\n"
        )
        done = self.ship('merge', '--report', str(self.report), '--pr', URL)
        self.assertIn('below changed after this PR was built on it', done.stderr)
        listed = [c for c in self.calls('gh') if 'pulls?state=closed' in ' '.join(c)]
        self.assertEqual(listed[0][:4], ['api', '-X', 'GET', 'repos/o/r/pulls?state=closed&head=o:below&per_page=10'])
        self.assertFalse([c for c in self.calls('gh') if c[:2] in (['pr', 'view'], ['pr', 'list'])], 'no GraphQL')
        self.assertFalse([c for c in self.calls('ao') if c[:2] == ['pr', 'merge']])


if __name__ == '__main__':
    unittest.main()


class NoAO(unittest.TestCase):
    """AO was dropped on 2026-11-13: a Mac without `ao` ships with the review skipped, never a crash after a passed gate."""

    def test_a_harness_without_a_reviewer_skips_the_review_and_says_which(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            'ship_review_other', Path(__file__).resolve().parent.parent / 'libexec' / 'ship_review.py'
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with mock.patch.dict(os.environ, {'SHIP_AO': '/nowhere/ao', 'SF_HARNESS': 'none', 'AO_SESSION_ID': ''}):
            block = module.start('o/r', 7, 'a' * 40)
        self.assertEqual((block['state'], block['reason']), ('skipped', 'the none harness has no code reviewer'))
        self.assertIsNone(module.existing_run('https://github.com/o/r/pull/7', 'a' * 40))

    def test_a_machine_without_ao_skips_the_review(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            'ship_review_noao', Path(__file__).resolve().parent.parent / 'libexec' / 'ship_review.py'
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with mock.patch.dict(os.environ, {'SHIP_AO': '/nowhere/ao', 'SF_HARNESS': 'ao', 'LOOP_AO': ''}):
            block = module.start('o/r', 7, 'a' * 40)
            self.assertEqual(block['state'], 'skipped')
            self.assertIn('no `/nowhere/ao` on this machine', block['reason'])
            self.assertEqual(module.sh(['/nowhere/ao', 'review', 'ls']).returncode, 127)
