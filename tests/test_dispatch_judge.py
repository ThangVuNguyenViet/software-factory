"""#660 (Warp's scorers, owner 6 Dec 2026): on merge about one task in five gets the judge, a grader that reads the session transcript
and records two categorical labels (efficiency, spec fit); a worst label is an outlier and starts a retro, once; the labels are
summed per repo."""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import judge, retro  # noqa: E402
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

SENT_BACK = {'body': 'dispatch: merge-gate -> build: sent back', 'url': 'https://x/issues/7#issuecomment-9'}
JUDGED = 6      # crc32("judge:acme/app#6") % 5 == 0 and crc32("acme/app#6") % 5 != 0: the judge's pick, not the retro's
CLEAN = 7       # in neither pick


class Judge(Dispatch):
    def merge(self, number=JUDGED, extra=(), built=True):
        workers = [worker('grill', 'grill')] + ([{**worker('build', 'build'), 'dispatch': 'ctx_bbbbbbbbbbbb'}] if built else [])
        comments = [block(workers, {'pr': '12', 'review-page': '/tmp/page'}), *extra]
        self.seed(issue(number=number, step='merge-gate', labels=['approved:grill'], comments=comments), prs={'12': pr()})
        self.run_cli('approve', f'{REPO}#{number}', 'merge', '--answer', 'Merge')
        return self.run_cli('tick')

    def record(self, number=JUDGED, efficiency='efficient', fit='fit'):
        return self.run_cli('judge-record', f'{REPO}#{number}', '--efficiency', efficiency, '--spec-fit', fit,
                            '--efficiency-why', 'turn 40: read app.py 9 times', '--spec-fit-why', 'the CSV button the spec named')

    def named(self, role):
        return [n for n in self.started_names() if n.endswith('-' + role)]

    def test_a_task_in_the_judges_sample_gets_a_judge_on_merge(self):
        done = self.merge()
        acts = [a for a in self.actions(done) if a['action'] == 'start-judge']
        self.assertEqual(len(acts), 1, done.stdout + done.stderr)
        self.assertEqual(self.named('judge'), [f'app-{JUDGED}-judge'])
        self.assertEqual(self.named('retro'), [])

    def test_a_task_outside_the_sample_gets_no_judge(self):
        self.merge(number=CLEAN)
        self.assertEqual(self.named('judge'), [])

    def test_a_task_with_no_implementor_session_gets_no_judge(self):
        self.merge(built=False)         # no transcript to read: an efficiency label would be a guess, and a guessed outlier starts a retro
        self.assertEqual(self.named('judge'), [])

    def test_an_outlier_starts_one_retro_with_the_judges_reason(self):
        self.merge()
        done = self.record(efficiency='wasteful')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = [a for a in self.actions(done) if a['action'] == 'start-retro']
        self.assertEqual(len(acts), 1, done.stdout + done.stderr)
        self.assertIn('wasteful', acts[0]['why'])
        self.assertIn('read app.py 9 times', acts[0]['why'])
        again = self.record(fit='off-spec')
        self.assertEqual([a for a in self.actions(again) if a['action'] == 'start-retro'], [])    # once per task
        self.assertEqual(self.named('retro'), [f'app-{JUDGED}-retro'])

    def test_good_labels_start_no_retro(self):
        self.merge()
        done = self.record(efficiency='some-waste', fit='partial')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.named('retro'), [])

    def test_an_outlier_on_a_task_that_already_had_a_retro_starts_none(self):
        self.merge(extra=[SENT_BACK])
        self.assertEqual(len(self.named('retro')), 1)
        done = self.record(fit='off-spec')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.named('retro')), 1)

    def test_a_label_outside_the_set_is_refused_and_nothing_is_kept(self):
        self.merge()
        done = self.record(efficiency='great')
        self.assertEqual(done.returncode, 2)
        self.assertIn('efficiency', done.stderr)
        self.assertEqual(judge.rows(self.home), [])

    def test_the_summary_counts_labels_per_repo_and_lists_the_outliers(self):
        self.merge()
        self.record(efficiency='wasteful')
        self.merge(number=CLEAN)
        self.record(number=CLEAN)
        got = json.loads(self.run_cli('judge-summary', '--since', '7d').stdout).get(REPO, {})
        self.assertEqual((got.get('judged'), got.get('efficiency'), got.get('spec-fit'), [o['task'] for o in got.get('outliers', [])]),
                         (2, {'efficient': 1, 'some-waste': 0, 'wasteful': 1}, {'fit': 2, 'partial': 0, 'off-spec': 0}, [f'{REPO}#{JUDGED}']))


class Sample(unittest.TestCase):
    def test_about_one_in_five_and_not_the_retros_pick(self):
        ids = [f'acme/app#{n}' for n in range(1, 1001)]
        picked = {i for i in ids if judge.sampled(i, 5)}
        self.assertTrue(150 <= len(picked) <= 250, len(picked))         # inside Warp's 10-25%
        both = picked & {i for i in ids if retro.sampled(i, 5)}
        self.assertLess(len(both), len(picked) / 2)                      # a different sample from the retro's
        self.assertFalse(any(judge.sampled(i, 0) for i in ids))

    def test_the_summary_leaves_out_rows_older_than_since(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = datetime.now(timezone.utc).isoformat(timespec='seconds')  # noqa: UP017 (3.9 has no datetime.UTC)
            rows = [{'task': f'acme/app#{n}', 'repo': 'acme/app', 'labels': {'efficiency': 'wasteful', 'spec-fit': 'fit'},
                     'why': {'efficiency': 'x', 'spec-fit': 'y'}, 'outlier': ['efficiency'], 'at': at}
                    for n, at in ((1, '2020-01-01T00:00:00+00:00'), (2, now))]
            (Path(tmp) / 'judge.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
            got = judge.summary(Path(tmp), 7 * 86400).get('acme/app', {})
            self.assertEqual((got.get('judged'), [o['task'] for o in got.get('outliers', [])]), (1, ['acme/app#2']))


if __name__ == '__main__':
    unittest.main()
