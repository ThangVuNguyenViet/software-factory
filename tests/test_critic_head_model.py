"""The critic decision for one PR head, models/critic-head/CriticHead.tla (sf#698, carehub#1216 q2 A, owner 6 Dec 2026: "Check first:
refuse before writing anything when a tool is missing, naming the fix (run sf-install); a second run on the same PR version shows the
first decision and changes nothing"), checked with the statechart skill (TLA+ and TLC) and tied to the code:

  - CriticHead.cfg (the fix) holds OneDecision, LoudNoCritic and ListFiled; today.cfg (the code before sf#698) breaks all three;
  - (a) every function in bin/critic-decide that writes the decision record is an action's handler or an `outside` line;
  - (b) the code decides what the model does, in every model state before the merge: bin/critic-decide, run on a dispatcher task's PR
    against a GOD home with or without the worker tools and with or without a record for the head, refuses (exit 3, nothing recorded),
    records one big decision, or prints EXISTS and changes nothing, exactly as the model's Decide step does there (or has none); the
    Install step runs dispatcher/install.py's worker_tool_items fix into that GOD home, and the next Decide starts the critic. Every path of
    paths.json replays its Decide and Install steps through the code, and today's three bug paths are refused by it. FileShouldFix and
    Merge are review-gate.mjs and the dispatcher's, not replayed here.
TLC needs Java and tla2tools.jar (see tests/test_lifecycle_model.py)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT))
from test_critic_decide import GH, ORCA, SMALL_HEAD, write_exe  # noqa: E402
from test_lifecycle_model import STATECHART, tools  # noqa: E402

MODEL = ROOT / 'models' / 'critic-head'
DECIDE = ROOT / 'bin' / 'critic-decide'
PR = 'o/app#14'                      # a dispatcher task's PR (closes o/app#5, step:build): a big decision makes the critic the implementor's child
TOOLS = ('bin/review-gate.mjs', 'bin/queue.mjs', 'templates/reviewer-spec.md')
WRITES = r'(?<!def )save_ledger\('


def check(config):
    """Run the statechart command on one config, once per test run; (exit code, out folder, printed)."""
    if config not in check.runs:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the critic-head model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix='critic-head-')) / config
        env = dict(os.environ, TLA2TOOLS=str(jar), JAVA=java, STATECHART_MAX_STATES='5000')
        done = subprocess.run([str(STATECHART), str(MODEL / 'CriticHead.tla'), '--config', str(MODEL / f'{config}.cfg'), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        check.runs[config] = (done.returncode, out, done.stdout + done.stderr)
    return check.runs[config]


check.runs = {}


class Case:
    """One model state as the code sees it: a GOD home whose worker tools are present, missing, or only the critic's script copied by
    hand (critic-only), and a decision record for the PR head or none."""

    def __init__(self, root: Path, v: dict):
        self.root = Path(tempfile.mkdtemp(dir=root))
        self.god, self.state, self.log = self.root / 'god', self.root / 'state', self.root / 'calls.log'
        self.log.write_text('')
        self.runs = 0
        stubs = self.root / 'stubs'
        stubs.mkdir()
        write_exe(stubs / 'gh', GH)
        write_exe(stubs / 'orca', ORCA)
        pi = self.root / 'pi-settings.json'     # sf#755: the implementor's Pi has pi-subagents, so a big decision's critic is its child
        pi.write_text(json.dumps({'packages': ['npm:pi-subagents']}))
        self.env = {**os.environ, 'STUB_LOG': str(self.log), 'GH_CLI_COMMAND': str(stubs / 'gh'), 'ORCA_CLI_COMMAND': str(stubs / 'orca'),
                    'GOD_HOME': str(self.god), 'GOD_STATE_DIR': str(self.state), 'PR_11_HEAD': SMALL_HEAD, 'PI_SETTINGS': str(pi)}
        present = TOOLS if v['tools'] == 'present' else TOOLS[:1] if v['tools'] == 'critic-only' else ()
        for rel in present:
            (self.god / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.god / rel).write_text('tool\n')
        if v['records']:
            self.state.mkdir()
            self.ledger().write_text(json.dumps({f'{PR}@{SMALL_HEAD}': {
                'pr': PR, 'head': SMALL_HEAD, 'decision': 'big', 'why': 'the first decision', 'decidedAt': '2026-12-06T10:00:00+00:00',
                'critic': {'status': 'child', 'dispatch': None, 'job': None, 'task': 'o/app#5'}}}, indent=2) + '\n')

    def ledger(self):
        return self.state / 'critic-decisions.json'

    def decide(self):
        """Run critic-decide once; what the code did: 'refused', 'recorded' (one big decision, its critic the implementor's child) or
        'exists' (the record unchanged)."""
        self.runs += 1
        before = self.ledger().read_bytes() if self.ledger().exists() else None
        done = subprocess.run([str(DECIDE), '--pr', PR, '--decision', 'big', '--why', f'reason {self.runs}'], capture_output=True, text=True,
                              env=self.env, check=False)
        after = self.ledger().read_bytes() if self.ledger().exists() else None
        if done.returncode == 3 and after == before and 'run sf-install' in done.stderr:
            return 'refused'
        if done.returncode == 0 and before is None and after is not None:
            entries = json.loads(after)
            if len(entries) == 1 and next(iter(entries.values()))['critic']['status'] == 'child':
                return 'recorded'
        first = before and next(iter(json.loads(before).values()))['why']
        if done.returncode == 0 and after == before and done.stdout.startswith('EXISTS') and first and f'({first})' in done.stdout:
            return 'exists'
        return f'other: exit {done.returncode}, {done.stdout.strip()[:200]} {done.stderr.strip()[:200]}'

    def install(self):
        """The Install step: dispatcher/install.py's worker tools item, fixed into this GOD home from a copy of god/worker (not a git
        checkout, so the clean-main check does not apply)."""
        from dispatcher import install

        sf = self.root / 'sf'
        (sf / 'god').mkdir(parents=True)
        (sf / 'god' / 'worker').symlink_to(ROOT / 'god' / 'worker')
        old = os.environ.get('GOD_HOME')
        os.environ['GOD_HOME'] = str(self.god)
        try:
            for _what, _why, fix in install.worker_tool_items(sf):
                fix()
        finally:
            os.environ.pop('GOD_HOME') if old is None else os.environ.__setitem__('GOD_HOME', old)


def expected(model, sid):
    """What the model's Decide step does from state sid: 'refused', 'recorded', or 'exists' when there is no Decide step (a record exists)."""
    v = model['states'][sid]
    nxt = [model['states'][s['to']] for s in model['steps'] if s['from'] == sid and s['action'] == 'Decide']
    if not nxt:
        return 'exists'
    [w] = nxt
    return 'refused' if w['records'] == v['records'] else 'recorded'


class CriticHeadModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.out, cls.printed = check('CriticHead')
        cls.model = json.loads((cls.out / 'model.json').read_text()) if (cls.out / 'model.json').exists() else None
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(os.path.realpath(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.assertEqual(self.code, 0, self.printed)
        self.assertIsNotNone(self.model, self.printed)

    def test_the_rules_hold_with_the_fix_and_break_today(self):
        held = self.printed.split('## Rules that hold')[1]
        for rule in ('OneDecision', 'LoudNoCritic', 'ListFiled', 'NoDeadlock'):
            self.assertIn(rule, held)
        self.assertTrue(self.model['complete'], 'model.json holds every state, so the checks below see all of it')
        _code, _out, printed = check('today')
        for rule in ('OneDecision', 'LoudNoCritic', 'ListFiled'):
            self.assertIn(f'## {rule} breaks', printed)

    def test_a_every_function_that_writes_the_decision_is_in_the_model(self):
        done = subprocess.run([str(STATECHART), 'handlers', str(self.out / 'model.json'), '--root', str(ROOT), '--spec',
                               str(MODEL / 'CriticHead.tla'), '--writes', WRITES, 'bin/critic-decide'], capture_output=True, text=True,
                              timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_b_critic_decide_does_what_the_model_does_in_every_state(self):
        seen = {}
        for sid, v in self.model['states'].items():
            if v['merged']:
                continue
            key = (v['tools'], v['records'])
            if key not in seen:
                seen[key] = Case(self.root, v).decide()
            with self.subTest(state=v):
                self.assertEqual(seen[key], expected(self.model, sid))
        self.assertEqual(set(seen), {('present', 0), ('missing', 0), ('present', 1)})

    def test_b_every_path_of_the_model_replays_through_the_code(self):
        paths = json.loads((self.out / 'paths.json').read_text())
        self.assertEqual({p['covers'] for p in paths if p['kind'] == 'action'}, set(self.model['actions']), 'one path per action')
        replayed = 0
        for path in paths:
            case = Case(self.root, path['steps'][0]['state'])
            for before, after in zip(path['steps'], path['steps'][1:]):
                with self.subTest(path=path['covers'], action=after['action'], state=before['state']):
                    if after['action'] == 'Decide':
                        self.assertEqual(case.decide(), 'refused' if after['state']['refused'] else 'recorded')
                        replayed += 1
                    elif after['action'] == 'Install':
                        case.install()
                        self.assertTrue(all((case.god / rel).is_file() for rel in TOOLS))
                        replayed += 1
            if path['steps'][-1]['state']['records']:          # and a second run on this head changes nothing
                self.assertEqual(case.decide(), 'exists')
        self.assertGreaterEqual(replayed, 6)

    def test_b_install_then_decide_starts_the_critic(self):
        start = next(v for v in self.model['states'].values() if v['tools'] == 'missing' and not v['records'])
        case = Case(self.root, start)
        self.assertEqual(case.decide(), 'refused')
        case.install()
        self.assertEqual(case.decide(), 'recorded')
        self.assertEqual(case.decide(), 'exists')

    def test_todays_bug_paths_are_refused_by_the_code(self):
        _code, out, _printed = check('today')
        paths = json.loads((out / 'paths.json').read_text())
        for rule in ('OneDecision', 'LoudNoCritic', 'ListFiled'):
            with self.subTest(rule=rule):
                bug = next(p for p in paths if p['kind'] == 'rule' and p['covers'] == rule)
                case = Case(self.root, bug['steps'][0]['state'])
                for before, after in zip(bug['steps'], bug['steps'][1:]):
                    if after['action'] == 'Install':
                        case.install()
                    if after['action'] != 'Decide':
                        continue
                    did = case.decide()
                    if before['state']['tools'] != 'present' or before['state']['records']:
                        self.assertIn(did, ('refused', 'exists'), 'the code refuses the step that leads to the broken rule')
                        break
                else:
                    self.fail(f'no Decide step on the bug path of {rule} that the code refuses')


if __name__ == '__main__':
    unittest.main()
