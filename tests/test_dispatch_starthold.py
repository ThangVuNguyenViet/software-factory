"""A worker start Orca refused is not run again every tick with the same inputs (dispatcher/starthold.py).

The past mistake: baron#231 ran `worker-start --base-branch origin/ThangVuNguyenViet/software-factory-782-build` (a merged PR's
deleted branch) 110 times and software-factory#898 ran `--base-branch origin/ThangVuNguyenViet/carehub-1268-build` 27 times, once
per tick, each leaving a failed Orca task and a failure mail."""
import json
import sys
import unittest
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from dispatcher import ledger, starthold  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch, issue  # noqa: E402

REFUSED = ('start_failed: worktree_create: Could not refresh base ref "origin/ThangVuNguyenViet/software-factory-782-build" from '
           '"origin". Check your network and try again.')


@dataclass
class T:
    artifacts: dict = field(default_factory=dict)


class Hold(unittest.TestCase):
    def key(self, task, **kw):
        args = {'role': 'build', 'step': 'build', 'machine': 'local', 'code': 'c1', **kw}
        return starthold.inputs(task, **args)

    def test_a_refused_start_waits_longer_each_time_with_the_same_inputs(self):
        t = T()
        k = self.key(t)
        self.assertIsNone(starthold.held(t, k, now=0))
        waits = []
        for _ in range(6):
            t.artifacts.update(starthold.failed(t, k, now=1000))
            self.assertIsNotNone(starthold.held(t, k, now=1000 + 60))      # the next tick, a minute on: held
            waits.append(next(s for s in range(0, 3 * 3600, 60) if starthold.held(t, k, now=1000 + s) is None))
        self.assertEqual(waits, sorted(waits))
        self.assertEqual(waits[-1], waits[-2])          # it never stops trying for good: the last hold repeats
        self.assertLessEqual(waits[-1], 2 * 3600)

    def test_new_inputs_try_at_once(self):
        t = T({'stack-base': 'me/gone'})
        t.artifacts.update(starthold.failed(t, self.key(t), now=1000))
        self.assertIsNotNone(starthold.held(t, self.key(t), now=1001))
        self.assertIsNone(starthold.held(t, self.key(t, code='c2'), now=1001))        # merged dispatcher code is loaded
        self.assertIsNone(starthold.held(t, self.key(t, machine='brother-vm'), now=1001))
        self.assertIsNone(starthold.held(T({**t.artifacts, 'stack-base': None}), self.key(T()), now=1001))    # re-planned from main
        self.assertIsNone(starthold.held(t, self.key(t, role='verifier'), now=1001))

    def test_a_count_restarts_for_new_inputs_and_a_bad_record_holds_nothing(self):
        t = T()
        t.artifacts.update(starthold.failed(t, 'a', now=1))
        t.artifacts.update(starthold.failed(t, 'a', now=1))
        t.artifacts.update(starthold.failed(t, 'b', now=1))
        self.assertEqual(t.artifacts[starthold.KEY].split()[:2], ['b', '1'])
        self.assertIsNone(starthold.held(T({starthold.KEY: 'garbage'}), 'garbage', now=0))


class ThroughTheTick(Dispatch):
    def fail_starts(self, *errors):
        db = self.db()
        db.setdefault('orca', {'bound': {}, 'workers': {}, 'screens': {}})['fail'] = {'worker-start': list(errors)}
        self.state_file.write_text(json.dumps(db))

    def artifacts(self):
        return ledger.parse_task(REPO, next(i for i in self.db()['issues'] if i['number'] == 7)).artifacts

    def age_the_failure(self, seconds):
        db = self.db()
        for i in db['issues']:
            for c in i['comments']:
                body = c['body']
                if starthold.KEY in body:
                    key, count, at = self.artifacts()[starthold.KEY].split()
                    c['body'] = body.replace(f'{key} {count} {at}', f'{key} {count} {int(at) - seconds}')
        self.state_file.write_text(json.dumps(db))

    def test_a_refused_start_is_not_run_again_on_the_next_tick_and_runs_after_its_hold(self):
        self.seed(issue(number=7, labels=['approved:grill']))
        self.fail_starts(REFUSED)
        first = self.run_cli('tick')
        self.assertIn('Could not refresh base ref', first.stdout + first.stderr)
        self.assertEqual(len(self.starts()), 1)
        self.assertTrue(self.artifacts().get(starthold.KEY), first.stdout + first.stderr)

        second = self.run_cli('tick')
        self.assertEqual(len(self.starts()), 1, second.stdout + second.stderr)      # the old code ran it again here, every tick
        self.assertIn("held: its worker start failed 1 time(s)", second.stdout + second.stderr)

        self.age_the_failure(starthold.HOLDS[0] + 1)
        third = self.run_cli('tick')
        self.assertEqual(len(self.starts()), 2, third.stdout + third.stderr)
        self.assertNotIn(starthold.KEY, self.artifacts())        # it started: the record is gone


if __name__ == '__main__':
    unittest.main()
