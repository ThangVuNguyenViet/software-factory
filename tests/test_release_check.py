"""sf#948: the stuck-release check (carehub docs/carehub-auto-deploy-design.md, Q7 B). CareHub releases from the Mac, which writes a
`CareHub release` commit status; a merge that has not reached staging 30 minutes (nothing started, or it failed) or 3 hours after it
landed is one line on the owner's waiting list. Driven through releasecheck.lines with a fake `gh api` that answers like GitHub."""

import json
import random
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import releasecheck  # noqa: E402

REPO = 'Braise-Lab/carehub'
NOW = 1_800_000_000.0
MIN = 60


def iso(t):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t))


class FakeGitHub:
    """main's commits, newest first: (sha, merge?, minutes ago, [statuses newest first as (state, description)])."""

    def __init__(self, commits):
        self.commits = commits
        self.calls = []
        self.down = False

    def __call__(self, *args):
        self.calls.append(args)
        if self.down:
            raise RuntimeError('gh: HTTP 502')
        assert args[0] == 'api'
        path = args[1]
        if path.startswith(f'repos/{REPO}/commits?sha=main'):
            return json.dumps([{'sha': sha, 'parents': [{}, {}] if merge else [{}], 'commit': {'committer': {'date': iso(NOW - ago * MIN)}}}
                               for sha, merge, ago, _ in self.commits])
        sha = path.split('/commits/')[1].split('/')[0]
        statuses = next(s for c, _, _, s in self.commits if c == sha)
        return json.dumps([{'context': 'CareHub required checks', 'state': 'success'}]
                          + [{'context': 'CareHub release', 'state': st, 'description': d} for st, d in statuses])


def sha(n):
    return f'{n:040x}'


class StuckReleaseLines(unittest.TestCase):
    def lines(self, commits, now=NOW, state=None):
        self.gh = FakeGitHub(commits)
        return releasecheck.lines(state or tempfile.mkdtemp(), self.gh, now=now)

    def test_a_merge_with_no_release_after_30_minutes_is_one_line_naming_it(self):
        got = self.lines([(sha(2), True, 31, []), (sha(1), True, 300, [('success', 'staging passed')])])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]['title'], f'CareHub release {sha(2)[:12]} stuck: no release started (is the Mac awake and its release LaunchAgent loaded?)')
        self.assertEqual(got[0]['url'], f'https://github.com/{REPO}/commit/{sha(2)}')

    def test_a_merge_younger_than_30_minutes_is_not_listed(self):
        self.assertEqual(self.lines([(sha(2), True, 29, []), (sha(1), True, 300, [('success', '')])]), [])

    def test_a_release_still_running_at_30_minutes_waits_for_the_3_hour_look(self):
        self.assertEqual(self.lines([(sha(2), True, 40, [('pending', 'checks')])]), [])
        got = self.lines([(sha(2), True, 181, [('pending', 'checks')])])
        self.assertIn('still not past staging after 3 h', got[0]['title'])

    def test_a_failed_release_is_listed_at_30_minutes_with_its_reason(self):
        got = self.lines([(sha(2), True, 35, [('failure', 'the checks: inbox, every test')])])
        self.assertEqual(got[0]['title'], f'CareHub release {sha(2)[:12]} stuck: release of {sha(2)[:12]} failed: the checks: inbox, every test')

    def test_a_merge_that_landed_while_an_earlier_release_ran_waits_for_it(self):
        self.assertEqual(self.lines([(sha(3), True, 45, []), (sha(2), True, 70, [('pending', 'building')])]), [])

    def test_a_later_merge_that_passed_staging_carries_the_earlier_ones(self):
        got = self.lines([(sha(4), False, 5, [('success', 'nothing CareHub builds from changed')]),
                          (sha(3), True, 600, []), (sha(2), True, 700, [('failure', 'disk: 8 GB free, need 10')])])
        self.assertEqual(got, [])
        self.assertEqual(len(self.gh.calls), 2, 'statuses stop at the first success')

    def test_several_stuck_merges_are_one_line_for_the_newest(self):
        got = self.lines([(sha(3), True, 200, []), (sha(2), True, 260, []), (sha(1), False, 900, [('success', '')])])
        self.assertEqual(len(got), 1)
        self.assertIn(sha(3)[:12], got[0]['title'])
        self.assertTrue(got[0]['what'].startswith('1 earlier merge waits with it.'))

    def test_github_is_read_at_most_every_five_minutes_and_an_outage_keeps_the_line(self):
        state = tempfile.mkdtemp()
        first = self.lines([(sha(2), True, 31, [])], state=state)
        self.gh.down = True
        self.assertEqual(releasecheck.lines(state, self.gh, now=NOW + 60), first)
        self.assertEqual(self.gh.calls[-1][1].split('?')[0], f'repos/{REPO}/commits/{sha(2)}/statuses', 'no read within five minutes')
        self.assertEqual(releasecheck.lines(state, self.gh, now=NOW + 6 * MIN), first, 'a failed read keeps the line')

    def test_the_line_goes_once_the_release_passes(self):
        state = tempfile.mkdtemp()
        self.assertEqual(len(self.lines([(sha(2), True, 31, [])], state=state)), 1)
        self.assertEqual(self.lines([(sha(2), True, 40, [('success', 'staging passed'), ('pending', '')])], now=NOW + 6 * MIN, state=state), [])


class Invariants(unittest.TestCase):
    """For random histories of main: a merge with a success on it or a later commit is never stuck, and a success added to the newest
    commit clears every line."""

    def test_random_histories(self):
        rng = random.Random(948)
        for _ in range(2000):
            n = rng.randint(1, 8)
            ages = sorted(rng.uniform(0, 600) for _ in range(n))
            commits = [{'sha': sha(i), 'merge': rng.random() < 0.7, 'at': NOW - ages[i] * MIN,
                        'state': rng.choice([None, None, 'pending', 'success', 'failure']), 'description': 'x'} for i in range(n)]
            for i, c in enumerate(commits):
                why = releasecheck.check_release(c['sha'], NOW - c['at'], commits)
                if any(o['state'] == 'success' for o in commits[:i + 1]):
                    self.assertIsNone(why)
                if NOW - c['at'] < releasecheck.FIRST_LOOK:
                    self.assertIsNone(why)
                if NOW - c['at'] >= releasecheck.SECOND_LOOK and not any(o['state'] == 'success' for o in commits[:i + 1]):
                    self.assertIsNotNone(why)
            cleared = [{**commits[0], 'state': 'success'}] + commits[1:]
            self.assertIsNone(releasecheck.stuck(REPO, cleared, NOW))


if __name__ == '__main__':
    unittest.main()
