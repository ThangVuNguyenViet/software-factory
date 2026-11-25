"""One code review per head (owner, 2026-11-12; libexec/ship_review.py, with pi/ao-role-tools/worker-gate.mjs refusing --rerun).
`bin/ship --pr N --page FILE` starts AO's native review once a head's gate passed,
records it in the signed receipt and shows it on the page. Each rule has its test:
  - a second run on the same head makes no `ao review trigger` call;
  - a change of only docs (or lock or generated files, ship.json review.skip) makes no review call and the receipt says skipped;
  - a new head reviews again;
  - the effort comes from ship.json review.effort, medium by default, and no call ever passes --rerun."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIP = ROOT / 'bin' / 'ship'
URL = 'https://github.com/acme/widgets/pull/7'

# A stand-in ao: logs each call as JSON, prints $AO_STUB_DIR/review-ls.json for `review ls`, and for `review trigger` writes a running
# run on the head it was asked about into that file, as AO would.
AO = """#!/usr/bin/env python3
import json, os, subprocess, sys
args = sys.argv[1:]
open(os.environ['AO_LOG'], 'a').write(json.dumps(args) + '\\n')
listing = os.path.join(os.environ['AO_STUB_DIR'], 'review-ls.json')
if args[:2] == ['review', 'ls']:
    print(open(listing).read() if os.path.exists(listing) else '{"reviews": []}')
elif args[:2] == ['review', 'trigger']:
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    url = args[args.index('--pr') + 1]
    run = {'id': 'run-' + head[:7], 'targetSha': head, 'status': 'running', 'verdict': ''}
    json.dump({'reviews': [{'prUrl': url, 'latestRun': run}]}, open(listing, 'w'))
    print('pi reviewing ' + url + ' at ' + head[:12])
"""


class OneReviewPerHead(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo = root / 'repo'
        self.repo.mkdir()
        self.state = root / 'state'
        self.stub = root / 'stub'
        self.stub.mkdir()
        self.log = root / 'ao.log'
        ao = root / 'ao'
        ao.write_text(AO)
        ao.chmod(0o755)
        self.env = {
            **os.environ,
            'SHIP_AO': str(ao),
            'AO_LOG': str(self.log),
            'AO_STUB_DIR': str(self.stub),
            'AO_SESSION_ID': 'acme-4',
            'SHIP_PAGE_KEY': str(self.state / 'key'),
            'SHIP_LEDGER_DIR': str(self.state / 'ledger'),
            'SHIP_GATE_LOCK': str(self.state / 'gate.lock'),
            'PANE_SESSION_ID': '',
            'SHIP_SYSCTL': 'true',
            'MERGE_BUTTON_PORT': '1',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.git('init', '-q', '-b', 'main')
        self.git('remote', 'add', 'origin', 'git@github.com:acme/widgets.git')
        self.config({})
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('switch', '-qc', 'work')
        self.page = root / 'artifacts' / 'review.html'
        self.page.parent.mkdir()
        self.page.write_text('<html><head></head><body><h1>Adds a</h1></body></html>')

    def config(self, review):
        (self.repo / 'ship.json').write_text(
            json.dumps({'steps': [{'name': 'tests', 'run': 'true'}], **({'review': review} if review else {})})
        )

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git('add', '.')
        self.git('commit', '-qm', f'change {name}')
        return self.git('rev-parse', 'HEAD')

    def ship(self):
        done = subprocess.run(
            [sys.executable, str(SHIP), '--pr', '7', '--page', str(self.page), '--base', 'main'],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def calls(self, *first):
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [call for call in map(json.loads, lines) if call[: len(first)] == list(first)]

    def receipt(self, head):
        return json.loads((self.state / 'ledger' / 'receipts' / f'acme__widgets#7@{head}.json').read_text())

    def finish(self, head, verdict):
        run = {'id': 'run-' + head[:7], 'targetSha': head, 'status': 'complete', 'verdict': verdict}
        (self.stub / 'review-ls.json').write_text(json.dumps({'reviews': [{'prUrl': URL, 'latestRun': run}]}))

    def test_a_code_change_starts_one_native_review_at_medium_effort(self):
        head = self.commit('a.py', 'a = 1\n')
        self.ship()
        self.assertEqual(self.calls('review', 'trigger'), [['review', 'trigger', '--pr', URL, '--effort', 'medium']])
        review = self.receipt(head)['review']
        self.assertEqual((review['state'], review['head'], review['effort']), ('running', head, 'medium'))
        self.assertIn('data-review="running"', self.page.read_text())

    def test_a_second_run_on_the_same_head_makes_no_review_call(self):
        head = self.commit('a.py', 'a = 1\n')
        self.ship()
        self.finish(head, 'changes_requested')
        self.ship()
        self.ship()
        self.assertEqual(len(self.calls('review', 'trigger')), 1, self.calls())
        self.assertEqual(self.receipt(head)['review']['state'], 'changes_requested')
        self.assertIn('data-review="changes_requested"', self.page.read_text())

    def test_a_review_ao_already_has_for_the_head_is_taken_without_a_new_run(self):
        head = self.commit('a.py', 'a = 1\n')
        self.finish(head, 'approved')
        self.ship()
        self.assertEqual(self.calls('review', 'trigger'), [])
        self.assertEqual(self.receipt(head)['review']['state'], 'approved')

    def test_a_docs_only_change_skips_the_review(self):
        head = self.commit('docs/guide.md', '# Guide\n')
        self.commit('README.md', 'Read me.\n')
        head = self.git('rev-parse', 'HEAD')
        self.ship()
        self.assertEqual(self.calls('review'), [], 'a docs-only change reached the reviewer')
        review = self.receipt(head)['review']
        self.assertEqual(review['state'], 'skipped')
        self.assertIn('README.md', review['reason'])
        self.assertIn('data-review="skipped"', self.page.read_text())

    def test_lock_and_generated_files_skip_too_but_one_code_file_does_not(self):
        self.commit('pnpm-lock.yaml', 'lockfileVersion: 9\n')
        head = self.commit('lib/model.g.dart', '// generated\n')
        self.ship()
        self.assertEqual(self.receipt(head)['review']['state'], 'skipped')
        head = self.commit('lib/model.dart', 'class Model {}\n')
        self.ship()
        self.assertEqual(len(self.calls('review', 'trigger')), 1)
        self.assertEqual(self.receipt(head)['review']['state'], 'running')

    def test_a_new_head_reviews_again(self):
        first = self.commit('a.py', 'a = 1\n')
        self.ship()
        self.finish(first, 'changes_requested')
        second = self.commit('a.py', 'a = 2\n')
        self.ship()
        triggers = self.calls('review', 'trigger')
        self.assertEqual(len(triggers), 2, triggers)
        self.assertEqual(self.receipt(second)['review']['head'], second)
        self.assertEqual(self.receipt(first)['review']['head'], first, "the old head's receipt stays its own")

    def test_effort_and_skip_list_come_from_ship_json(self):
        self.config({'effort': 'high', 'skip': ['*.md']})
        self.git('commit', '-qam', 'review settings')
        self.commit('a.py', 'a = 1\n')
        self.ship()
        self.assertEqual(self.calls('review', 'trigger')[0][-2:], ['--effort', 'high'])

    def test_no_review_call_ever_passes_rerun(self):
        head = self.commit('a.py', 'a = 1\n')
        self.ship()
        self.finish(head, 'changes_requested')
        self.ship()
        self.assertFalse([call for call in self.calls() if '--rerun' in call])

    def test_a_failed_gate_starts_no_review(self):
        self.config({})
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': 'tests', 'run': 'false'}]}))
        self.git('commit', '-qam', 'failing gate')
        head = self.commit('a.py', 'a = 1\n')
        done = subprocess.run(
            [sys.executable, str(SHIP), '--pr', '7', '--page', str(self.page), '--base', 'main'],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 1)
        self.assertEqual(self.calls('review'), [])
        self.assertIsNone(self.receipt(head)['review'])

    def test_a_misspelt_review_setting_fails(self):
        self.config({'efort': 'low'})
        self.git('commit', '-qam', 'typo')
        self.commit('a.py', 'a = 1\n')
        done = subprocess.run(
            [sys.executable, str(SHIP), '--pr', '7', '--page', str(self.page), '--base', 'main'],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('review.efort is not a ship setting', done.stdout + done.stderr)


if __name__ == '__main__':
    unittest.main()
