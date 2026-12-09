"""sf#948 (carehub#1135 design, Q7 B): a CareHub merge not past staging 30 minutes after it lands is one line on the owner's waiting list,
read from the commit status "CareHub release" the Mac's release writes (carehub ADR-0024: no GitHub Actions run). Driven with a fake gh that
answers the two GitHub reads the check makes (main's history, a commit's statuses); the line goes through askpage and needsyou the way the
tick sends it."""

import datetime
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, needsyou, releasecheck  # noqa: E402

REPO = 'Braise-Lab/carehub'
NOW = datetime.datetime(2026, 12, 9, 12, 0, tzinfo=datetime.timezone.utc).timestamp()
MIN = 60


def iso(t: float) -> str:
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


class Main:
    """main's first-parent chain, newest first: (sha, minutes ago, status or None). Each merge also brings in a branch commit, which
    is never a merge on main and has no status."""

    def __init__(self, *merges):
        self.merges = merges
        self.reads = []

    def __call__(self, *args):
        assert args[0] == 'api', args
        path = args[1]
        self.reads.append(path)
        if path.startswith(f'repos/{REPO}/commits?'):
            rows = []
            for i, (sha, ago, _) in enumerate(self.merges):
                parent = self.merges[i + 1][0] if i + 1 < len(self.merges) else 'root'
                rows.append({'sha': sha, 'commit': {'committer': {'date': iso(NOW - ago * MIN)}},
                             'parents': [{'sha': parent}, {'sha': f'branch-{sha}'}]})
                rows.append({'sha': f'branch-{sha}', 'commit': {'committer': {'date': iso(NOW - ago * MIN - 5)}}, 'parents': [{'sha': parent}]})
            return json.dumps(rows)
        sha = path.split('/commits/')[1].split('/')[0]
        got = next((s for m, _, s in self.merges if m == sha), None)
        statuses = [{'context': 'ci/other', 'state': 'success', 'description': 'not ours'}]
        if got:
            statuses.insert(0, {'context': 'CareHub release', 'state': got[0], 'description': got[1]})
        return json.dumps({'state': 'pending', 'statuses': statuses})


def sha(n: int) -> str:
    return f'{n:040x}'


class CheckRelease(unittest.TestCase):
    """check_release(repo, sha, age) for the states the design names: queued (nothing started), running, failed, cancelled, passed."""

    def check(self, state, age_minutes):
        gh = Main((sha(1), age_minutes, state))
        return releasecheck.check_release(REPO, sha(1), age_minutes * MIN, gh)

    def test_a_merge_whose_release_passed_staging_is_not_stuck(self):
        self.assertIsNone(self.check(('success', 'staging passed'), 45))
        self.assertIsNone(self.check(('success', 'nothing CareHub builds from changed since 0123'), 200))

    def test_a_merge_younger_than_30_minutes_is_never_stuck(self):
        self.assertIsNone(self.check(None, 29))
        self.assertIsNone(self.check(('failure', 'the checks: failed: web build'), 10))

    def test_no_release_started_is_stuck_and_says_what_to_look_at(self):
        why = self.check(None, 31)
        self.assertIn('no release started after 30 minutes', why)
        self.assertIn('LaunchAgent', why)
        self.assertIn('after 3 hours', self.check(None, 181))

    def test_a_release_still_running_is_stuck_at_each_look(self):
        self.assertEqual(self.check(('pending', 'checks, build, then staging on the Mac (started 11:20)'), 40),
                         'not past staging after 30 minutes: checks, build, then staging on the Mac (started 11:20)')
        self.assertIn('after 3 hours', self.check(('pending', 'checks'), 190))

    def test_a_failed_or_cancelled_release_says_its_reason(self):
        self.assertEqual(self.check(('failure', 'staging (exit 1): disk: 6 GB free, need 10'), 35),
                         'failure: staging (exit 1): disk: 6 GB free, need 10')
        self.assertEqual(self.check(('error', 'cancelled'), 35), 'error: cancelled')


class WaitingLine(unittest.TestCase):

    def lines(self, *merges):
        return releasecheck.lines([REPO, 'Braise-Lab/paino'], NOW, Main(*merges))

    def test_a_later_merge_that_passed_staging_covers_the_earlier_ones(self):
        # the Mac releases main's head each run: a merge it skipped over is on staging inside the later one
        self.assertEqual(self.lines((sha(3), 40, ('success', 'staging passed')), (sha(2), 50, None), (sha(1), 300, ('failure', 'x'))), [])

    def test_the_newest_due_merge_is_one_line_naming_the_earlier_ones(self):
        got = self.lines((sha(4), 10, None), (sha(3), 45, ('failure', 'the checks: failed: browser journey')), (sha(2), 200, None),
                         (sha(1), 400, ('success', 'staging passed')))
        self.assertEqual(len(got), 1)
        line = got[0]
        self.assertEqual(line['kind'], 'stuck')
        self.assertEqual(line['what'], f'CareHub release {sha(3)[:12]} stuck: failure: the checks: failed: browser journey '
                                       '(1 earlier merge not on staging either)')
        self.assertEqual(line['url'], f'https://github.com/{REPO}/commit/{sha(3)}')

    def test_only_merges_on_main_count_not_the_commits_a_merge_brought_in(self):
        gh = Main((sha(2), 40, None), (sha(1), 90, ('success', 'staging passed')))
        releasecheck.lines([REPO], NOW, gh)
        self.assertFalse([p for p in gh.reads if 'branch-' in p])

    def test_a_repo_without_a_release_status_is_never_read(self):
        gh = Main((sha(1), 400, None))
        self.assertEqual(releasecheck.lines(['Braise-Lab/paino'], NOW, gh), [])
        self.assertEqual(gh.reads, [])

    def test_the_line_reaches_needs_you_as_a_stuck_item_and_leaves_once_staging_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            askpage.write_waiting(state, self.lines((sha(2), 50, None), (sha(1), 400, ('success', 'staging passed'))), now=NOW)
            ops = [o for o in needsyou.plan(state) if o['op'] == 'open']
            self.assertEqual(len(ops), 1)
            self.assertTrue(ops[0]['line'].startswith(f'Stuck: "CareHub release". CareHub release {sha(2)[:12]} stuck: no release started'))
            needsyou.applied(state, [{**o, 'item': '77', 'ok': True} for o in ops])
            askpage.write_waiting(state, self.lines((sha(2), 60, ('success', 'staging passed'))), now=NOW)
            self.assertEqual([o['op'] for o in needsyou.plan(state) if o['op'] in ('open', 'close')], ['close'])


class Invariant(unittest.TestCase):
    """Over random histories: there is a line exactly when some merge 30 minutes old or more is newer than the newest merge whose
    release passed staging, and the line names the newest such merge."""

    def test_random_histories(self):
        rng = random.Random(948)
        states = [None, ('success', 'ok'), ('pending', 'running'), ('failure', 'red'), ('error', 'cancelled')]
        for _ in range(500):
            n = rng.randint(1, 12)
            ages = sorted(rng.sample(range(0, 600), n))
            merges = [(sha(100 + i), ages[i], rng.choice(states)) for i in range(n)]
            got = releasecheck.lines([REPO], NOW, Main(*merges))
            passed = next((i for i, m in enumerate(merges) if m[2] and m[2][0] == 'success'), n)
            due = [m for m in merges[:min(passed, releasecheck.LOOK)] if m[1] >= 30]
            if due:
                self.assertEqual(len(got), 1, merges)
                self.assertIn(due[0][0][:12], got[0]['what'])
            else:
                self.assertEqual(got, [], merges)


if __name__ == '__main__':
    unittest.main()
