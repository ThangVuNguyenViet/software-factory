"""pane/steps/sf-step `page` (sf#343): once the PR exists, Pane watches it, pinned to the reviewed head (`runpane pr watch`), so a
push, a check, a review or a merge made elsewhere reaches the run as a Pane event instead of a poller of ours. runpane is a fake on
PATH that logs what it was asked; the ticket scripts are stand-ins in a fixture software-factory."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'sf-step'

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    args = [a for a in sys.argv[1:] if a != '--json']
    with open(os.environ['FAKE_LOG'], 'a') as log:
        log.write(json.dumps(args) + '\\n')
    if args[:2] == ['profiles', 'runs']:
        print(json.dumps({'ok': True, 'runs': [{'id': 'run-1', 'paneId': 'pane-1', 'state': 'running', 'history': [],
                                                 'updatedAt': '2026-11-21T00:00:00Z'}]}))
    elif args[:2] == ['pr', 'watch']:
        if os.environ.get('FAKE_WATCH_FAILS'):
            sys.exit('runpane: the daemon is not running')
        print(json.dumps({'ok': True, 'registration': {'url': args[args.index('--url') + 1]}}))
    elif args[:2] == ['panels', 'open']:
        if os.environ.get('FAKE_PANELS_FAIL'):
            print(json.dumps({'ok': False, 'error': {'message': 'File path must be inside the Pane worktree'}}))
            sys.exit(1)
        print(json.dumps({'ok': True, 'panelId': 'panel-7', 'filePath': args[args.index('--file') + 1]}))
    else:
        print(json.dumps({'ok': True}))
""")

PAGE = (
    'import json, sys, pathlib\ngiven = json.load(sys.stdin)\npage = pathlib.Path(given["state"]["report"]) / "page.html"\n'
    'page.write_text("<p>the page</p>")\nprint(json.dumps({"pr": 13, "page": str(page), "merge_command": "ship merge 13"}))\n'
)
CLOSE = 'import json, sys\njson.load(sys.stdin)\nprint(json.dumps({"outcome": "reviewed", "next": "Review the page."}))\n'


def git(folder, *args):
    return subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True, text=True).stdout.strip()


class PageWatchesThePr(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        (self.bin / 'runpane').write_text(FAKE_RUNPANE)
        (self.bin / 'runpane').chmod(0o755)
        self.log = self.root / 'runpane.log'

        sf = self.root / 'sf' / 'procedures' / 'ticket'
        (sf / 'assets').mkdir(parents=True)
        (sf / 'scripts').mkdir()
        (sf / 'scripts' / 'page.py').write_text(PAGE)
        (sf / 'scripts' / 'close.py').write_text(CLOSE)
        self.sf = self.root / 'sf'
        # sf-step imports its Pane helpers from the software-factory it runs in.
        (self.sf / 'pane').mkdir()
        for module in (
            'branches.py',
            'page_opened.py',
            'readable.py',
            'worker_contract.py',
            'workers.py',
            'worker_cap.py',  # workers imports it (T-72)
            'pi_only.py',  # workers imports it (sf#415)
            'proposals.py',
            'cards.py',
            'card_dedup.py',  # cards imports it (#417)
            'review_card.py',
            'approvals.py',  # review_card imports it (#412)
            'choices.py',
            'review_graphs.py',  # sf-step names the diff's archify chart types (T-5)
            'archify_graph.py',  # review_graphs imports it
        ):
            (self.sf / 'pane' / module).write_text((ROOT / 'pane' / module).read_text())
        (self.sf / 'libexec').mkdir()
        for module in ('same_change.py', 'carry.py'):  # review_card imports carry (#396)
            (self.sf / 'libexec' / module).write_text((ROOT / 'libexec' / module).read_text())

        self.work = self.root / 'work'
        self.work.mkdir()
        git(self.work, 'init', '-q')
        git(self.work, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '--allow-empty', '-m', 'one')
        self.head = git(self.work, 'rev-parse', 'HEAD')
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir()
        state = {'run': 'run-1', 'repo': 'o/r', 'number': 7, 'gated_head': self.head, 'report': str(self.root)}
        (self.scratch / 'sf-round.json').write_text(json.dumps(state))

    def page(self, **env):
        env = {**os.environ, 'FAKE_LOG': str(self.log), 'PANE_RUNPANE_BIN': str(self.bin / 'runpane'), 'PANE_SESSION_ID': 'pane-1',
               'PANE_SCRATCH_DIR': str(self.scratch), 'PANE_SESSION_DIR': str(self.root / 'session'),
               'PANE_WORKSPACE_PATH': str(self.work), 'SOFTWARE_FACTORY': str(self.sf),
               'SF_MARKDOWN_PAGE': str(ROOT / 'review' / 'markdown-page.mjs'), **env}  # fmt: skip
        return subprocess.run([sys.executable, str(STEP), 'page'], env=env, capture_output=True, text=True, check=False)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def outcome(self):
        return json.loads((self.root / 'session' / 'sf-runs' / 'run-1' / 'outcome.json').read_text())

    def test_page_registers_a_pr_watch_pinned_to_the_reviewed_head(self):
        done = self.page()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        watches = [call for call in self.calls() if call[:2] == ['pr', 'watch']]
        self.assertEqual(watches, [['pr', 'watch', '--pane', 'pane-1', '--url', 'https://github.com/o/r/pull/13', '--head', self.head]])
        record = self.outcome()
        self.assertEqual(record['outcome'], 'reviewed')
        self.assertEqual(record['reviewed_head'], self.head)

    def test_a_watch_pane_refuses_stops_the_round_with_its_error(self):
        done = self.page(FAKE_WATCH_FAILS='1')
        self.assertEqual(done.returncode, 1)
        record = self.outcome()
        self.assertEqual(record['outcome'], 'watch-failed')
        self.assertIn('the daemon is not running', record['next'])

    def test_page_opens_a_copy_beside_the_run_and_records_the_panel(self):
        done = self.page()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        (opened,) = [call for call in self.calls() if call[:2] == ['panels', 'open']]
        shown = self.scratch / 'review-page' / 'page.html'
        self.assertEqual(opened[opened.index('--file') + 1], str(shown))
        record = json.loads((self.scratch / 'page-opened.json').read_text())
        self.assertEqual((record['panelId'], record['page']), ('panel-7', str(shown)))

    def test_a_page_pane_does_not_open_stops_the_round_and_reports_the_run_failed(self):
        done = self.page(FAKE_PANELS_FAIL='1')
        self.assertEqual(done.returncode, 1)
        self.assertEqual(self.outcome()['outcome'], 'page-not-opened')
        (failed,) = [call for call in self.calls() if call[:1] == ['report']]
        self.assertEqual(failed[failed.index('--state') + 1], 'failed')
        self.assertFalse((self.scratch / 'page-opened.json').exists())


if __name__ == '__main__':
    unittest.main()
