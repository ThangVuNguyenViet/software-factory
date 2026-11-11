"""Two merges seconds apart both reach on_github.py.

GitHub runs one ticket-loop job at a time (the `ticket-loop` concurrency group). Without `queue: max` it keeps one pending run and
cancels the one before it ("By default, any existing pending job or workflow in the same concurrency group will be canceled",
docs.github.com, Control workflow concurrency); with `queue: max` "up to 100 jobs or workflow runs can be pending".

The fixture is the burst of 2026-11-10 10:42 on hackathon, read from `gh run list` and `gh run view`: five merges in 63 seconds, of
which only the first ran the loop. The replay below follows GitHub's rule, first reproduces exactly what GitHub did with the default
queue, then shows every run, merges included, reaching the loop with `queue: max`. A test also checks every workflow copy here sets it.
"""

import json
import re
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / 'tests' / 'fixtures' / 'ticket-loop-burst' / 'hackathon-2026-11-10.json'
WORKFLOWS = sorted((ROOT / '.github' / 'workflows').glob('ticket-loop*.yml'))


def at(stamp):
    return datetime.fromisoformat(stamp)


def replay(runs, queue):
    """Each run's fate under GitHub's concurrency rule, given when each was queued and how long each recorded job took to run.

    A run that finds the group free starts; otherwise it waits. With queue 'single' a new waiting run cancels the one already waiting;
    with 'max' they all wait, first in first out. A run holds the group from when it is queued until its job completes: the runner's
    pickup delay plus the job. A run that was cancelled in the record takes the median recorded time.
    """
    took = sorted((at(r['completedAt']) - at(r['createdAt'])) for r in runs if r.get('startedAt') and r['conclusion'] == 'success')
    typical = took[len(took) // 2]
    delays = sorted(at(r['startedAt']) - at(r['createdAt']) for r in runs if r.get('startedAt'))
    pickup = delays[len(delays) // 2]
    fate, waiting, busy_until = {}, [], None

    def start_waiting(now):
        nonlocal busy_until
        while waiting and busy_until is not None and busy_until <= now:
            run = waiting.pop(0)
            fate[run['databaseId']] = 'ran'
            busy_until = busy_until + duration(run)

    def duration(run):
        if not run.get('startedAt'):
            return typical
        # A run that waited held the group only from its pickup: the job's own time plus the median pickup delay.
        return at(run['completedAt']) - at(run['startedAt']) + pickup

    for run in sorted(runs, key=lambda r: r['createdAt']):
        now = at(run['createdAt'])
        start_waiting(now)
        if busy_until is None or busy_until <= now:
            fate[run['databaseId']] = 'ran'
            busy_until = now + duration(run)
            continue
        if queue == 'single':
            for dropped in waiting:
                fate[dropped['databaseId']] = 'cancelled'
            waiting.clear()
        waiting.append(run)
    start_waiting(datetime.max.replace(tzinfo=now.tzinfo))
    return fate


class TwoMergesSecondsApart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.burst = json.loads(FIXTURE.read_text())
        cls.runs = cls.burst['runs']
        cls.merges = [r for r in cls.runs if r['event'] == 'pull_request']

    def test_the_replay_matches_what_github_did_with_the_default_queue(self):
        fate = replay(self.runs, 'single')
        recorded = {r['databaseId']: 'ran' if r['conclusion'] == 'success' else 'cancelled' for r in self.runs}
        self.assertEqual(fate, recorded)
        self.assertEqual([fate[r['databaseId']] for r in self.merges], ['ran', 'cancelled', 'cancelled', 'cancelled', 'cancelled'])

    def test_with_queue_max_every_merge_reaches_the_loop(self):
        fate = replay(self.runs, 'max')
        self.assertEqual({fate[r['databaseId']] for r in self.runs}, {'ran'})
        self.assertEqual(len(self.merges), 5)

    def test_two_merges_ten_seconds_apart_while_a_run_is_busy(self):
        busy = {
            'databaseId': 1,
            'createdAt': '2026-11-10T10:00:00Z',
            'startedAt': '2026-11-10T10:00:01Z',
            'completedAt': '2026-11-10T10:01:20Z',
            'conclusion': 'success',
        }
        first = {'databaseId': 2, 'createdAt': '2026-11-10T10:00:10Z'}
        second = {'databaseId': 3, 'createdAt': '2026-11-10T10:00:20Z'}
        self.assertEqual(replay([busy, first, second], 'single'), {1: 'ran', 2: 'cancelled', 3: 'ran'})
        self.assertEqual(replay([busy, first, second], 'max'), {1: 'ran', 2: 'ran', 3: 'ran'})

    def test_every_ticket_loop_workflow_here_queues_instead_of_cancelling(self):
        self.assertTrue(WORKFLOWS)
        for workflow in WORKFLOWS:
            block = re.search(r'^concurrency:\n((?:[ \t]+.*\n)+)', workflow.read_text(), re.MULTILINE)
            self.assertIsNotNone(block, workflow.name)
            settings = dict(re.findall(r'^\s+([\w-]+):\s*(\S+)', block.group(1), re.MULTILINE))
            self.assertEqual(settings.get('queue'), 'max', workflow.name)
            # GitHub rejects queue: max together with cancel-in-progress: true.
            self.assertNotEqual(settings.get('cancel-in-progress'), 'true', workflow.name)


if __name__ == '__main__':
    unittest.main()
