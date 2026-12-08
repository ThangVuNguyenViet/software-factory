"""#664 (folded into #661): a critic's Should-Fix list is recorded on the task's issue by the implementor (`dispatch should-fix`) and the
dispatcher files each one as an issue with its P0-P3 label, linked to the PR, once the PR merges. Runs bin/dispatch with the fakes of
test_dispatch_tracer."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_merge import HEAD1, block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

# the shouldFix list of a review-manifest.json as the critic writes it (Braise-Lab/recsys PR 21's shape: where, what, priority)
MANIFEST = {'pr': f'{REPO}#12', 'head': HEAD1, 'verdict': 'approve', 'mustFix': [], 'shouldFix': [
    {'where': 'bin/critic-decide:145', 'what': 'A fix push that merged main is judged on main\'s files too. Compare base...head.', 'priority': 'P2'},
    {'where': 'dispatcher/ui.py:40', 'what': 'ui.DOCS excludes only docs folders, so src/billing/README.md counts.', 'priority': 'P3'},
]}


class ShouldFix(Dispatch):
    def merge_ready(self):
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})]), prs={'12': pr()})

    def filed(self):
        return [i for i in self.db()['issues'] if i['number'] != 7]

    def test_each_should_fix_is_filed_after_the_merge_with_its_priority_and_the_pr(self):
        self.merge_ready()
        manifest = self.root / 'review-manifest.json'
        manifest.write_text(json.dumps(MANIFEST))
        done = self.run_cli('should-fix', f'{REPO}#7', '--pr', '12', '--manifest', str(manifest))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.filed(), [])                  # nothing is filed before the merge
        tick = self.run_cli('tick')
        self.assertIn('merge', [a['action'] for a in self.actions(tick)], tick.stderr)
        got = sorted((i['title'], [l['name'] for l in i['labels']]) for i in self.filed())
        self.assertEqual(got, [("A fix push that merged main is judged on main's files too (P2)", ['P2']),
                               ('ui.DOCS excludes only docs folders, so src/billing/README.md counts (P3)', ['P3'])])
        body = next(i['body'] for i in self.filed() if 'P2' in i['title'])
        self.assertIn('PR #12', body)
        self.assertIn(f'{REPO}#7', body)
        self.assertIn('bin/critic-decide:145', body)

    def test_the_same_list_recorded_twice_is_filed_once(self):
        self.merge_ready()
        for _ in range(2):
            self.run_cli('should-fix', f'{REPO}#7', '--pr', '12', '--item', 'P1 | The approval author is trusted by convention. | bin/dispatch:830')
        self.run_cli('tick')
        self.assertEqual([i['title'] for i in self.filed()], ['The approval author is trusted by convention (P1)'])

    def test_the_critics_must_fix_count_is_recorded_from_its_manifest_and_is_the_only_must_fix_friction(self):
        # sf#918: the retro read "critic Must-Fix" from any comment that says must-fix, "no Must-Fix" included; the count comes from
        # the critic's manifest now, recorded with the list (none of its findings were Should-Fix here)
        from dispatcher import retro
        self.merge_ready()
        manifest = self.root / 'review-manifest.json'
        manifest.write_text(json.dumps({**MANIFEST, 'mustFix': [{'where': 'a.py:1', 'what': 'x'}, {'where': 'b.py:2', 'what': 'y'}],
                                        'shouldFix': []}))
        done = self.run_cli('should-fix', f'{REPO}#7', '--pr', '12', '--manifest', str(manifest))
        self.assertEqual(done.returncode, 0, done.stderr)
        comments = next(i for i in self.db()['issues'] if i['number'] == 7)['comments']
        self.assertEqual(retro.friction(comments), ['critic Must-Fix'])

    def test_a_priority_outside_p0_to_p3_is_refused(self):
        self.merge_ready()
        done = self.run_cli('should-fix', f'{REPO}#7', '--pr', '12', '--item', 'High | Something. | a.py:1')
        self.assertEqual(done.returncode, 2)
        self.assertIn('P0 to P3', done.stderr)


if __name__ == '__main__':
    unittest.main()
