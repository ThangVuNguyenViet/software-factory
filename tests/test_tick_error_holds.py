"""sf#837 (ADR 0041, Q1 and Q2): a tick error waits while a software-factory PR that changes the failing file is open, or merged but not
yet loaded by the running dispatcher; once that change runs, the error coming back files the fix issue and a quiet day drops it; 2 days
held, or the PR closing unmerged, files it anyway. The 4 Dec case: #647 was built and merged while #646 deleted the code it fixed."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from dispatcher import fixes
from tests.test_dispatch_tick_now import Case, load_dispatch
from tests.test_dispatch_merge import issue
from tests.test_dispatch_fixes import CTX
from tests.test_dispatch_frontdesk import FrontDesk, mail
from tests.test_dispatch_tracer import Dispatch
from tests.test_dispatch_tracer import worker_block

CODE = '/Users/vietthangvunguyen/Workspace/software-factory'
# the shape of the 4 Dec traceback (#647): the tick, then the card builder that refused a title with a path
TRACEBACK = f'''ValueError: card refused: an id, hash or path is outside the last Refs: line
Traceback (most recent call last):
  File "{CODE}/bin/dispatch", line 1520, in tick_task
    status.block(task)
  File "{CODE}/dispatcher/status.py", line 46, in block
    raise ValueError(fmt.check(text))
  File "/opt/homebrew/Cellar/python@3.12/3.12.7/lib/python3.12/json/__init__.py", line 231, in dumps
    return _default_encoder.encode(obj)
ValueError: card refused: an id, hash or path is outside the last Refs: line
'''
ORCA_843 = ('orca orchestration run-use --id run_b8dc5ffe829e: error: run_not_found: Run run_b8dc5ffe829e was not found or is '
            'inspect-only. Orchestration mutation request ID: 780f6152-1ec9-4f56-9fb7-6533e41b20ef.')
HOME = 'ThangVuNguyenViet/software-factory'
DAY = 24 * 3600


def git(root, *args) -> str:
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


def task(step='build', pr='860', repo=HOME, number=846):
    return SimpleNamespace(repo=repo, step=step, artifacts={'pr': pr} if pr else {}, id=f'{repo}#{number}', number=number)


class FilesNamed(unittest.TestCase):
    def test_a_traceback_names_the_factory_files_it_ran_through(self):
        self.assertEqual(fixes.files_named(TRACEBACK, Path(CODE)), {'bin/dispatch', 'dispatcher/status.py'})


class HoldFor(unittest.TestCase):
    """Real git for 'loaded': the running code is a commit of a checkout; a merge is loaded when it is an ancestor of it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.code = Path(tmp.name)
        git(self.code, 'init', '-q')
        for name in ('before', 'the merge'):
            git(self.code, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', name)
        self.merge = git(self.code, 'rev-parse', 'HEAD')
        self.before = git(self.code, 'rev-parse', 'HEAD~1')
        self.log = TRACEBACK.replace(CODE, str(self.code))
        self.failure = fixes.tick_error('ValueError: card refused')

    def hold(self, prs, running=None, t=None, log=None):
        return fixes.hold_for(HOME, self.failure, self.log if log is None else log, t, running or self.before, self.code, lambda: prs,
                              now=1000.0)

    def test_an_open_pr_changing_a_named_file_holds_the_error(self):
        got = self.hold([{'number': 646, 'state': 'OPEN', 'files': [{'path': 'dispatcher/status.py'}]}])
        self.assertEqual(got, fixes.Hold(self.failure.signature, 646, None, since=1000.0))

    def test_an_open_pr_changing_other_files_does_not(self):
        self.assertIsNone(self.hold([{'number': 700, 'state': 'OPEN', 'files': [{'path': 'dispatcher/askpage.py'}]}]))

    def test_a_merged_pr_not_yet_loaded_holds_and_a_loaded_one_does_not(self):
        merged = [{'number': 646, 'state': 'MERGED', 'files': [{'path': 'bin/dispatch'}], 'mergeCommit': {'oid': self.merge}}]
        self.assertEqual(self.hold(merged, running=self.before), fixes.Hold(self.failure.signature, 646, self.merge, since=1000.0))
        self.assertIsNone(self.hold(merged, running=self.merge))

    def test_no_file_holds_only_while_the_named_task_is_a_factory_task_in_build_with_a_pr(self):
        self.assertEqual(self.hold([], t=task(), log=ORCA_843), fixes.Hold(self.failure.signature, 860, None, since=1000.0))
        self.assertIsNone(self.hold([], t=task(step='verify'), log=ORCA_843))
        self.assertIsNone(self.hold([], t=task(repo='Braise-Lab/carehub'), log=ORCA_843))      # #843 named carehub#1270
        self.assertIsNone(self.hold([], t=task(pr=None), log=ORCA_843))
        self.assertIsNone(self.hold([], t=None, log=ORCA_843))


class Decide(unittest.TestCase):
    """Q2: what ends a hold. Every model state is checked in tests/test_tickfix_model.py; these are the boundaries."""
    H = fixes.Hold('tick-error:x', 646, None, since=0.0)

    def test_held_while_the_pr_is_open_up_to_two_days(self):
        self.assertEqual(fixes.decide(self.H, fixes.HOLD_MAX - 1, 'open', False, True), 'hold')
        self.assertEqual(fixes.decide(self.H, fixes.HOLD_MAX, 'open', False, False), 'file')

    def test_merged_not_loaded_holds(self):
        self.assertEqual(fixes.decide(self.H, 10.0, 'merged', False, True), 'hold')

    def test_once_loaded_a_repeat_files_and_a_quiet_day_drops(self):
        loaded = fixes.Hold('tick-error:x', 646, 'abc', since=0.0, loaded_at=100.0)
        self.assertEqual(fixes.decide(loaded, 200.0, 'merged', True, True), 'file')
        self.assertEqual(fixes.decide(loaded, 100.0 + fixes.QUIET - 1, 'merged', True, False), 'hold')
        self.assertEqual(fixes.decide(loaded, 100.0 + fixes.QUIET, 'merged', True, False), 'drop')


class TickHoldsTheError(Case):
    """Through the tick: a task's step raises with a traceback through bin/dispatch while an open software-factory PR changes
    bin/dispatch. The repeat that used to file is held; the PR closing unmerged files it on the next sweep."""

    def tick(self, mod, cfg):
        def step(task, *a, **kw):
            raise ValueError('card refused: an id, hash or path is outside the last Refs: line')
        with self.env(), mock.patch.object(mod, 'tick_task', step):
            mod.tick(cfg, self.home)

    def test_the_repeat_is_held_while_the_pr_is_open_and_files_when_it_closes_unmerged(self):
        self.seed(issue(number=7), prs={'646': {'head': 'a' * 40, 'files': ['bin/dispatch'], 'state': 'OPEN'}})
        db = self.db()
        db['all_prs'] = [{'number': 646, 'state': 'OPEN', 'files': [{'path': 'bin/dispatch'}]}]
        self.state_file.write_text(json.dumps(db))
        mod = load_dispatch()
        cfg = mod.steps.load_config(str(self.config))
        with mock.patch.dict(os.environ, {'DISPATCH_CODE_ROOT': str(Path(mod.__file__).resolve().parent.parent)}):
            for _ in range(3):
                self.tick(mod, cfg)
            self.assertEqual(self.filed(), [])
            held = json.loads((self.home / 'held.json').read_text())
            self.assertEqual([h['pr'] for h in held.values()], [646])
            db = self.db()
            db['prs']['646']['state'] = 'CLOSED'
            self.state_file.write_text(json.dumps(db))
            self.tick(mod, cfg)
        self.assertEqual(len(self.filed()), 1)
        self.assertEqual(json.loads((self.home / 'held.json').read_text()), {})


class EscalationsStillFile(Dispatch):
    run_stdin = FrontDesk.run_stdin

    """Critic's Must-Fix on #862: only an error the tick raised is held. A worker's escalation that reads as a tick error, on a factory
    build task with a PR whose open PR changes the file it names, files on its repeat as before (#560)."""

    def fixes(self):
        return [i for i in self.db()['issues'] if 'fix' in [l['name'] for l in i['labels']]]

    def escalate(self, body):
        return self.run_stdin(mail('escalation', CTX, body))

    def test_a_repeated_escalation_on_a_factory_build_task_files(self):
        self.seed(issue(step='build', labels=['approved:grill'], extra=[worker_block((CTX, 'build', 'build'))]),
                  prs={'9': {'head': 'a' * 40, 'files': ['bin/dispatch'], 'state': 'OPEN'}})
        db = self.db()
        db['all_prs'] = [{'number': 9, 'state': 'OPEN', 'files': [{'path': 'bin/dispatch'}]}]
        self.state_file.write_text(json.dumps(db))
        text = TRACEBACK.replace(CODE, str(Path(__file__).resolve().parent.parent))
        self.escalate(text)
        self.escalate(text)
        self.assertEqual(len(self.fixes()), 1)
        self.assertFalse((self.home / 'held.json').exists())


if __name__ == '__main__':
    unittest.main()
