"""pane/steps/sf-step `merge` is rerun-safe (sf#408): Pane relaunches an ended step tab and reruns its command, so the `ship` step can
run again after it merged. The rerun exits 0 and merges nothing: no `bin/ship merge` call, even with the PR's branch deleted after
the merge. A fixture software-factory's bin/ship logs each call; runpane is the pr-watch test's fake."""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_sf_step_pr_watch as pr_watch

STEP, git = pr_watch.STEP, pr_watch.git

SHIP = 'import json, os, sys\nopen(os.environ["SHIP_LOG"], "a").write(json.dumps(sys.argv[1:]) + "\\n")\nprint("merged")\n'


class MergeRerun(unittest.TestCase):
    def setUp(self):
        pr_watch.PageWatchesThePr.setUp(self)  # its fixture software-factory, worktree and scratch; not its tests
        (self.sf / 'bin').mkdir()
        (self.sf / 'bin' / 'ship').write_text(SHIP)
        self.ship_log = self.root / 'ship.log'
        origin = self.root / 'origin.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(origin)], check=True)
        git(self.work, 'remote', 'add', 'origin', str(origin))
        git(self.work, 'push', '-q', 'origin', 'HEAD:refs/heads/t-7')
        page = self.scratch / 'review-page' / 'page.html'
        page.parent.mkdir()
        page.write_text('<p>the page</p>')
        sys.path.insert(0, str(self.sf / 'pane'))
        import page_opened

        page_opened.open_page(
            lambda *a: ({'ok': True, 'panelId': 'panel-7'}, subprocess.CompletedProcess(a, 0, '', '')), page, self.scratch
        )
        state = json.loads((self.scratch / 'sf-round.json').read_text())
        state.update(pr=13, branch='t-7', reviewed_head=self.head, shown_page=str(page))
        (self.scratch / 'sf-round.json').write_text(json.dumps(state))

    def merge(self):
        env = {**os.environ, 'FAKE_LOG': str(self.log), 'PANE_RUNPANE_BIN': str(self.bin / 'runpane'), 'PANE_SESSION_ID': 'pane-1',
               'PANE_SCRATCH_DIR': str(self.scratch), 'PANE_SESSION_DIR': str(self.root / 'session'), 'SHIP_LOG': str(self.ship_log),
               'PANE_WORKSPACE_PATH': str(self.work), 'SOFTWARE_FACTORY': str(self.sf), 'SHIP_LEDGER_DIR': str(self.root / 'ledger'),
               'SF_PANE_LEDGER': str(self.root / 'none.db')}  # fmt: skip
        return subprocess.run([sys.executable, str(STEP), 'merge'], env=env, capture_output=True, text=True, check=False)

    def ship_calls(self):
        return self.ship_log.read_text().splitlines() if self.ship_log.exists() else []

    def test_a_rerun_after_the_merge_exits_0_and_merges_nothing(self):
        first = self.merge()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(len(self.ship_calls()), 1)
        git(self.work, 'push', '-q', 'origin', ':refs/heads/t-7')  # GitHub deleted the branch after the merge
        again = self.merge()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(len(self.ship_calls()), 1, 'the rerun called ship merge again')
        self.assertIn(f'already merged at {self.head[:12]}', again.stdout)
        self.assertEqual(json.loads((self.root / 'session' / 'sf-runs' / 'run-1' / 'outcome.json').read_text())['merged'], self.head)


if __name__ == '__main__':
    unittest.main()
