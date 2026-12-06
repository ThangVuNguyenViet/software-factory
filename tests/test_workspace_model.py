"""A task's workspace, worker, owner page and the owner's answer, models/workspace/Workspace.tla (sf#691, ADR 0030), checked with the
statechart skill (TLA+ and TLC) and tied to the code for the tick's resume (sf#702):

  - the owner's rules hold on the proposed flow (Workspace.cfg) and break on today's (today.cfg), as the design session showed;
  - (a) every function that replaces or ends a task's worker is an action's handler or an `outside` line, and every handler exists;
  - (b) the code agrees with the model: in every open-task state, resume.lost says the task lost its worker exactly when the model's
    Resume can run; every Resume step of model.json replays through resume.lost, ledger.promote and the brief, and ends where the model
    does (a live worker that reads the owner's unread answer first).
The page keeper (sf#700) and the removal rule (sf#701) tie their own actions to the code. TLC needs Java and tla2tools.jar (see
tests/test_lifecycle_model.py)."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_lifecycle_model import ROOT, STATECHART, tools
from dispatcher import ledger, resume, steps, workers

MODEL = ROOT / 'models' / 'workspace'
WRITES = r'ledger\.promote\(|workers\.stop\('
OLD, NEW = 'ctx_aaaaaaaaa001', 'ctx_bbbbbbbbb002'


def check(config: str):
    """(exit code, out folder, printed) of the statechart command on one config, once per test run."""
    cache = check.__dict__.setdefault('runs', {})
    if config not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the workspace model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix='workspace-')) / 'chart'
        env = {'TLA2TOOLS': str(jar), 'JAVA': java, 'STATECHART_MAX_STATES': '5000', 'PATH': '/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin'}
        import os
        done = subprocess.run([str(STATECHART), str(MODEL / 'Workspace.tla'), '--config', str(MODEL / config), '--view', str(MODEL / 'view.mjs'),
                               '--out', str(out)], capture_output=True, text=True, env={**os.environ, **env}, timeout=600)
        cache[config] = (done.returncode, out, done.stdout + done.stderr)
    return cache[config]


class Case:
    """A model state as the tick sees it: a task at the grill gate with its page up and its session folder recorded; the grill session
    in Orca's rows and worker-show; its workspace folder on disk (a temp folder, or one that is not there)."""

    def __init__(self, v, root: Path):
        self.v = v
        self.present = root / 'app-7-grill'
        self.present.mkdir(exist_ok=True)
        self.folder = self.present if v['ws'] == 'present' else root / 'removed' / 'app-7-grill'
        ref = ledger.WorkerRef(OLD, 'run_1', 'local', 'grill', 'grill', sent=('grill',))
        self.task = ledger.Task(id='o/r#7', repo='o/r', number=7, title='t', body='the spec', step='grill', ui=False, approvals=frozenset(),
                                workers=(ref,), artifacts={'grill-page': 'http://127.0.0.1:46533/', 'grill-session': '/s/grill/20261205'},
                                step_labels=('grill',))

    def rows(self, dispatch=OLD):
        if self.v['worker'] == 'live' or dispatch != OLD:
            return [{'dispatchId': dispatch, 'state': 'ready', 'liveness': 'live', 'workspace': f'repo::{self.folder}'}]
        # a session someone ended (the audit's stop, wt-cap --orca); after a sweep: an idle session whose folder is gone
        return [{'dispatchId': OLD, 'state': 'stopped' if self.v['ws'] == 'present' else 'succeeded'}]

    def show(self, ref):
        row = self.rows()[0]
        return workers.Status(live=row.get('liveness') == 'live', stage='settled', run='run_1', terminal=None, finished_at=0.0,
                              context_tokens=None, workspace=f'repo::{self.folder}', state=row['state'])

    def lost(self, task=None, dispatch=OLD):
        return resume.lost(task or self.task, CONFIG, self.rows(dispatch), self.show, lambda machine, path: Path(path).is_dir())


CONFIG = steps.load_config(ROOT / 'dispatcher.yaml')


class WorkspaceModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.out, cls.printed = check('Workspace.cfg')
        cls.model = json.loads((cls.out / 'model.json').read_text()) if (cls.out / 'model.json').exists() else None

    def setUp(self):
        self.assertEqual(self.code, 0, self.printed)
        self.assertIsNotNone(self.model, self.printed)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.saved = ledger.gh
        ledger.gh = lambda *args: ''        # the ledger's writes go to GitHub; here they only return the new task
        self.addCleanup(setattr, ledger, 'gh', self.saved)

    def test_the_owners_rules_hold_on_the_proposed_flow(self):
        held = self.printed.split('## Rules that hold')[1]
        for rule in ('WorkspaceKeptWhileOpen', 'PageComesBack', 'AnswerIsHeard', 'NoDeadlock'):
            self.assertIn(rule, held)
        self.assertTrue(self.model['complete'], 'model.json holds every state, so the checks below see all of it')

    def test_todays_flow_breaks_all_three(self):
        _, _, printed = check('today.cfg')
        for rule in ('WorkspaceKeptWhileOpen', 'PageComesBack', 'AnswerIsHeard'):
            self.assertIn(f'## {rule} breaks', printed)

    def test_a_every_function_that_replaces_or_ends_a_worker_is_in_the_model(self):
        done = subprocess.run([str(STATECHART), 'handlers', str(self.out / 'model.json'), '--root', str(ROOT), '--writes', WRITES,
                               'bin/dispatch', 'dispatcher'], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_b_the_tick_resumes_exactly_where_the_model_does(self):
        resumes = {s['from'] for s in self.model['steps'] if s['action'] == 'Resume'}
        for sid, v in self.model['states'].items():
            if v['task'] != 'open':
                continue            # a closed issue is not ticked (ledger.load reads open issues)
            with self.subTest(state=v):
                self.assertEqual(Case(v, self.root).lost() is not None, sid in resumes)

    def test_b_every_resume_step_replays_through_the_code(self):
        states = self.model['states']
        steps_ = [s for s in self.model['steps'] if s['action'] == 'Resume']
        self.assertTrue(steps_)
        for s in steps_:
            v, w = states[s['from']], states[s['to']]
            with self.subTest(state=v):
                case = Case(v, self.root)
                kind = case.lost()
                self.assertEqual(kind, 'worker' if v['ws'] == 'present' else 'workspace')
                old = resume.active(case.task, CONFIG)
                new = ledger.WorkerRef(NEW, 'run_1', 'local', 'grill', 'grill', sent=('grill',))
                after = ledger.promote(ledger.record_worker(case.task, new), new, old)
                self.assertEqual([r.dispatch for r in after.workers], [NEW])
                self.assertEqual(case.lost(after, NEW) is None, w['worker'] == 'live')       # the next tick starts nothing
                if v['answer'] == 'unheard':        # the fresh worker drains the page's pending sends before anything else
                    self.assertEqual(w['answer'], 'heard')
                    self.assertIn('pending --session /s/grill/20261205', resume.why(case.task, old, kind))


if __name__ == '__main__':
    unittest.main()
