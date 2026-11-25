"""bin/ship request-approval draws the design diff into the approval page and the PR description, and never fails for it."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import node_deps

SHIP = Path(__file__).resolve().parent.parent / 'bin' / 'ship'
LAYERS = [{'name': 'Procedures', 'kind': 'procedure', 'files': ['*.procedure.yaml']}]


def steps(extra=''):
    return (
        f'name: release\nnodes:\n  - {{ id: gate, kind: command, title: Gate }}\n{extra}  - {{ id: done, kind: end, depends_on: [gate] }}\n'
    )


class ShipDesignDiff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node_deps.ensure('design')  # design/design-diff.mjs imports typescript, yaml and dependency-cruiser

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = root / 'repo'
        self.report = root / 'report'
        self.repo.mkdir()
        sysctl = root / 'sysctl'
        sysctl.write_text('#!/bin/sh\necho 1\n')
        sysctl.chmod(0o755)
        # A stand-in gh for the REST calls: GET pulls/7 returns body.md as the PR's body and its URL; PATCH with {"body"} replaces it.
        # Anything else (GraphQL, `gh pr view`) is logged to graphql.log, which the tests require to stay empty.
        self.body = root / 'body.md'
        self.body.write_text('What this PR does.\n')
        self.graphql = root / 'graphql.log'
        gh = root / 'gh'
        gh.write_text(
            f'#!{sys.executable}\n'
            'import json, sys\n'
            f'body = {str(self.body)!r}\n'
            'args = sys.argv[1:]\n'
            "if args[:3] == ['api', '-X', 'GET'] and args[3].endswith('/pulls/7'):\n"
            "    print(json.dumps({'body': open(body).read(), 'html_url': 'https://github.com/o/r/pull/7'}))\n"
            "elif args[:3] == ['api', '-X', 'PATCH'] and args[3].endswith('/pulls/7'):\n"
            "    open(body, 'w').write(json.load(sys.stdin)['body'])\n"
            'else:\n'
            f'    open({str(self.graphql)!r}, "a").write(" ".join(args) + "\\n")\n'
        )
        gh.chmod(0o755)
        # A stand-in bin/ship pr-ready: prints and exits with what the test writes to ready.txt (first line the exit code).
        self.ready = root / 'ready.txt'
        self.ready.write_text('0\nPR 7 is ready: CLEAN\n')
        ready = root / 'pr-ready'
        ready.write_text(f'#!/bin/sh\necho "$@" >> {root / "ready.log"}\ntail -n +2 {self.ready} >&2\nexit $(head -1 {self.ready})\n')
        ready.chmod(0o755)
        self.ready_log = root / 'ready.log'
        self.env = {
            **os.environ,
            'SHIP_SYSCTL': str(sysctl),
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'PANE_SESSION_ID': '',
            'SHIP_GH': str(gh),
            'SHIP_PR_READY': str(ready),
            'SHIP_REPO': 'o/r',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.git('init', '-q', '-b', 'main')
        self.write('ship.json', json.dumps({'steps': [{'name': 'tests', 'run': 'true'}], 'design': {'layers': LAYERS}}))
        self.write('flows/release.procedure.yaml', steps())
        self.commit('base')
        self.git('switch', '-qc', 'work')
        self.write('flows/release.procedure.yaml', steps('  - { id: review, kind: human, title: Review, depends_on: [gate] }\n'))
        self.commit('add a review step')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def write(self, name, text):
        (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / name).write_text(text)

    def commit(self, message):
        self.git('add', '-A')
        self.git('commit', '-qm', message)

    def ship(self, *args):
        return subprocess.run([str(SHIP), *args], cwd=self.repo, env=self.env, check=False, text=True, capture_output=True)

    def request(self, *extra):
        gate = self.ship('gate', '--report', str(self.report), '--base', 'main')
        self.assertEqual(gate.returncode, 0, gate.stderr)
        (self.report / 'review.md').write_text('# Review\n\n**Blocking**\n\n- None.\n')
        return self.ship('request-approval', '--report', str(self.report), '--summary', 'Adds a review step', *extra)

    def test_the_approval_page_shows_the_design_diff_and_it_counts_as_evidence(self):
        done = self.request()
        self.assertEqual(done.returncode, 0, done.stderr)
        approval = (self.report / 'approval.md').read_text()
        self.assertIn('## Design diff', approval)
        self.assertIn('["release: Review"]:::added', approval)
        self.assertLess(approval.index('## Design diff'), approval.index('## Review findings'))

    def test_the_pr_description_gets_one_design_diff_section_replaced_on_each_request(self):
        self.assertEqual(self.request('--pr', '7').returncode, 0)
        self.assertEqual(self.request('--pr', '7').returncode, 0)
        body = self.body.read_text()
        self.assertTrue(body.startswith('What this PR does.'))
        self.assertEqual(body.count('<!-- design-diff:start -->'), 1)
        self.assertEqual(body.count('<!-- design-diff:end -->'), 1)
        self.assertIn(':::added', body)

    def test_a_pr_that_conflicts_with_its_base_gets_no_page(self):
        self.ready.write_text("1\nPR 7 is DIRTY: it conflicts with its base; babysit-pr in the PR's Pane rebases it\n")
        done = self.request('--pr', '7')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('PR 7 is DIRTY', done.stderr)
        self.assertNotIn('Review needed', done.stdout)
        self.assertFalse((self.report / 'approval.md').exists())
        self.assertFalse((self.report / 'request.json').exists())
        self.assertEqual(self.body.read_text(), 'What this PR does.\n')
        self.assertEqual(self.ready_log.read_text().split(), ['o/r', '7'])

    def test_a_clean_pr_is_asked_of_pr_ready_before_its_page_is_written(self):
        self.assertEqual(self.request('--pr', '7').returncode, 0)
        self.assertEqual(self.ready_log.read_text().split(), ['o/r', '7'])

    def test_a_generator_that_fails_leaves_a_note_and_never_stops_the_request(self):
        self.write('ship.json', json.dumps({'steps': [{'name': 'tests', 'run': 'true'}], 'design': {'layers': [{'kind': 'procedure'}]}}))
        self.commit('a layer without a name')
        (self.report).mkdir(parents=True, exist_ok=True)
        (self.report / 'system.md').write_text('## System\n\n```mermaid\nflowchart LR\n  a --> b\n```\n')
        done = self.request()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('Not drawn: design-diff:', (self.report / 'approval.md').read_text())
        self.assertIn('needs a name and a kind', (self.report / 'design.md').read_text())

    def test_the_page_ends_with_the_local_merge_link_and_the_ledger_records_its_commit(self):
        ledger_dir = Path(self.tmp.name) / 'ledger'
        gh = Path(self.env['SHIP_GH'])
        self.env.update(SHIP_GH=str(gh), SHIP_LEDGER_DIR=str(ledger_dir), MERGE_BUTTON_PORT='8765')
        done = self.request('--pr', '7')
        self.assertEqual(done.returncode, 0, done.stderr)
        commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=self.repo, text=True, capture_output=True, check=True).stdout.strip()
        approval = (self.report / 'approval.md').read_text()
        self.assertIn(f'Commit `{commit}`. [Merge this commit](http://127.0.0.1:8765/merge?repo=o%2Fr&pr=7&sha={commit}', approval)
        self.assertEqual(json.loads((ledger_dir / 'reviewed' / 'o__r#7.json').read_text())['sha'], commit)
        self.assertIn('Merge: http://127.0.0.1:8765/merge?', done.stdout)

    def test_a_page_stamped_after_request_approval_passes_and_a_hand_written_one_names_the_missing_merge_link(self):
        # End to end with this repository's bin/ship (PR #82: a hand-written page with no Merge link was shown to the owner).
        root = Path(self.tmp.name)
        gh = Path(self.env['SHIP_GH'])
        self.env.update(SHIP_GH=str(gh), SHIP_LEDGER_DIR=str(root / 'ledger'), MERGE_BUTTON_PORT='1', SHIP_PAGE_KEY=str(root / 'key'))
        self.assertEqual(self.request('--pr', '7').returncode, 0)
        commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=self.repo, text=True, capture_output=True, check=True).stdout.strip()
        tools = SHIP.parent.parent / 'ship'
        page, hand = root / 'review.html', root / 'hand.html'
        page.write_text('<html><head></head><body><h1>Adds a review step</h1></body></html>')
        hand.write_text(f'<html><body><p>Commit {commit}</p><p>https://github.com/o/r/pull/7</p><p>Gate passed.</p></body></html>')
        stamped = subprocess.run(
            ['node', str(tools / 'stamp.mjs'), '--report', str(self.report), '--page', str(page)],
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(stamped.returncode, 0, stamped.stderr)
        check = (
            f"import('{tools / 'stamp.mjs'}').then((m) => console.log(JSON.stringify([m.pageProblem('{page}', '{commit}', {{ repo: 'o/r', pr: 7 }}),"
            f" m.pageProblem('{hand}', '{commit}', {{ repo: 'o/r', pr: 7 }})])))"
        )
        built, written = json.loads(subprocess.run(['node', '-e', check], env=self.env, text=True, capture_output=True, check=True).stdout)
        self.assertIsNone(built)
        self.assertIn(f'lacks the Merge link for {commit[:9]}', written)

    def test_the_pr_description_and_merge_link_use_rest_only(self):
        self.env.update(SHIP_LEDGER_DIR=str(Path(self.tmp.name) / 'ledger'), MERGE_BUTTON_PORT='8765')
        done = self.request('--pr', '7')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('<!-- design-diff:start -->', self.body.read_text())
        self.assertIn('Merge: http://127.0.0.1:8765/merge?', done.stdout)
        self.assertFalse(
            self.graphql.exists() and self.graphql.read_text().strip(), self.graphql.read_text() if self.graphql.exists() else ''
        )

    def test_a_project_without_design_layers_gets_no_section(self):
        self.write('ship.json', json.dumps({'steps': [{'name': 'tests', 'run': 'true'}]}))
        self.commit('no layers')
        (self.report).mkdir(parents=True, exist_ok=True)
        (self.report / 'system.md').write_text('```mermaid\nflowchart LR\n  a --> b\n```\n')
        self.assertEqual(self.request('--pr', '7').returncode, 0)
        self.assertNotIn('Design diff', (self.report / 'approval.md').read_text())
        self.assertFalse((self.report / 'design.md').exists())
        self.assertEqual(self.body.read_text(), 'What this PR does.\n')


if __name__ == '__main__':
    unittest.main()
