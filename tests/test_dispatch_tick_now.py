"""sf#703: a worker's own dispatch command never files a false "dispatcher tick raised". Orca refuses a worker the dispatcher's Run
(worker_cannot_coordinate_own_run, no effects applied); the command then only records and the 1-minute loop ticks as GOD."""
import importlib.machinery
import importlib.util
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from tests.test_dispatch_checks import beat
from tests.test_dispatch_merge import issue
from tests.test_dispatch_tracer import REPO, Dispatch

REFUSED = ('worker_cannot_coordinate_own_run: You work Dispatch ctx_b9fd207a0b24 in Run run_9846c507a3d5, so you cannot coordinate '
           'that Run. No effects were applied.')


def load_dispatch():
    path = Path(__file__).resolve().parent.parent / 'bin' / 'dispatch'
    loader = importlib.machinery.SourceFileLoader('dispatch_bin_703', str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('dispatch_bin_703', loader))
    loader.exec_module(mod)
    return mod


class Case(Dispatch):
    def orca_fails(self, command, *messages):
        """The fake orca answers the next calls of `command` with these errors, one per call."""
        db = self.db()
        db.setdefault('orca', {'bound': {}, 'workers': {}, 'screens': {}}).setdefault('fail', {})[command] = list(messages)
        self.state_file.write_text(json.dumps(db))

    def filed(self):
        return self.calls('gh', 'issue', 'create')

    def env(self):
        return mock.patch.dict(os.environ, {'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file),
                                            'GOD_STATE_DIR': str(self.root / 'godstate')})


class WorkerCommandSkipsTheTick(Case):
    def test_a_refused_worker_records_and_leaves_the_tick_to_the_loop(self):
        self.seed(issue())
        self.run_cli('tick')
        beat(self.home)
        self.orca_fails('run-use', REFUSED, REFUSED)
        done = self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('approved:grill', self.labels())       # the command recorded
        self.assertIn('step:grill', self.labels())           # and ran no tick: the loop moves it next minute
        self.assertEqual(self.filed(), [])
        self.assertNotIn('tick after recording failed', done.stderr)


class MayCoordinate(Case):
    def test_refused_bound_and_other_errors(self):
        from dispatcher import workers
        self.seed(issue())
        with self.env():
            self.orca_fails('run-use', REFUSED)
            self.assertFalse(workers.may_coordinate('run_9846c507a3d5'))
            self.assertTrue(workers.may_coordinate('run_9846c507a3d5'))
            self.orca_fails('run-use', 'no_active_sender_terminal')
            with self.assertRaises(workers.OrcaError):
                workers.may_coordinate('run_9846c507a3d5')


class TickStopsOnOwnRunRefusal(Case):
    def tick_with(self, error):
        """Tick two open tasks whose first step raises `error`; returns (tasks stepped, failures filed, what the tick raised)."""
        self.seed(issue(number=7), issue(number=8))
        mod = load_dispatch()
        cfg = mod.steps.load_config(str(self.config))
        stepped, filed = [], []

        def step(task, *a, **kw):
            stepped.append(task.id)
            raise error

        with self.env(), mock.patch.object(mod, 'tick_task', step), \
                mock.patch.object(mod, 'failed', lambda *a, **kw: filed.append(a[0].id)):
            try:
                mod.tick(cfg, self.home)
                raised = None
            except Exception as err:      # noqa: BLE001
                raised = err
        return stepped, filed, raised

    def test_an_own_run_refusal_is_never_filed_and_stops_the_tick(self):
        from dispatcher import workers
        err = workers.OrcaError(f'orca orchestration run-use --id run_9846c507a3d5: error: {REFUSED}')
        stepped, filed, raised = self.tick_with(err)
        self.assertEqual(filed, [])
        self.assertIs(raised, err)
        self.assertEqual(len(stepped), 1)

    def test_another_orca_error_is_still_filed_and_the_tick_goes_on(self):
        from dispatcher import workers
        stepped, filed, raised = self.tick_with(workers.OrcaError('orca orchestration send: error: agent_server_route_refused'))
        self.assertIsNone(raised)
        self.assertEqual(len(stepped), 2)
        self.assertEqual(filed, stepped)


if __name__ == '__main__':
    unittest.main()
