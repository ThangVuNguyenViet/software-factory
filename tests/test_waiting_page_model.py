"""An owner page on the waiting list and in Needs you while its machine drops off, models/waiting-page/WaitingPage.tla (sf#764, ticket 1 of
docs/page-keeper-verification-721-design.md), checked with the statechart skill (TLA+ and TLC) and tied to the code:

  - the owner's rules hold on the proposed flow (WaitingPage.cfg) and break on today's (today.cfg): on 7 Dec 2026 brother-vm's 14 pages
    left the waiting list and Needs you planned to close their items while brother-vm was off the network;
  - (a) every function that writes the waiting list, or what a tick keeps of it, is an action's handler or an `outside` line;
  - (b) every step of model.json for the tick, the page keeper and the Needs-you sync replays through the code and ends where the model
    does: the line listed or not, marked reachable or not, the page up or not, the Needs-you item open or not.

The machine is real enough to fail the way brother-vm does: `ssh` is a fake program on PATH that exits 255 while the machine is down,
the page is a real HTTP server on this Mac, and the probes are real HTTP requests (as in tests/test_pagekeeper.py)."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_lifecycle_model import ROOT, STATECHART, tools
from tests.test_pagekeeper import FAKE, Page
from dispatcher import askpage, focus, ledger, needsyou, pagekeeper, workers

MODEL = ROOT / 'models' / 'waiting-page'
WRITES = r'WAITING\.(append|extend)\(|write_waiting\(|set_reachable\(|still_listed\('
DOWN = FAKE.replace("line = ' '.join", "if name == 'ssh' and os.path.exists(os.path.join(flags, 'down')):\n    sys.exit(255)\nline = ' '.join", 1)
SESSION = '/s/grill/20261207'


def check(config: str):
    """(exit code, out folder, printed) of the statechart command on one config, once per test run."""
    cache = check.__dict__.setdefault('runs', {})
    if config not in cache:
        jar, java = tools()
        if not (jar.exists() and java and STATECHART.exists()):
            raise AssertionError(f'the waiting-page model needs Java ({java}), {jar} and the statechart skill ({STATECHART})')
        out = Path(tempfile.mkdtemp(prefix='waiting-page-')) / 'chart'
        env = {**os.environ, 'TLA2TOOLS': str(jar), 'JAVA': java, 'STATECHART_MAX_STATES': '5000'}
        done = subprocess.run([str(STATECHART), str(MODEL / 'WaitingPage.tla'), '--config', str(MODEL / config), '--view',
                               str(MODEL / 'view.mjs'), '--out', str(out)], capture_output=True, text=True, env=env, timeout=600)
        cache[config] = (done.returncode, out, done.stdout + done.stderr)
    return cache[config]


def dispatch_bin():
    loader = importlib.machinery.SourceFileLoader('dispatch_bin_764', str(ROOT / 'bin' / 'dispatch'))
    spec = importlib.util.spec_from_loader('dispatch_bin_764', loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class WaitingPageModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.out, cls.printed = check('WaitingPage.cfg')
        cls.model = json.loads((cls.out / 'model.json').read_text()) if (cls.out / 'model.json').exists() else None
        cls.d = dispatch_bin()

    def setUp(self):
        self.assertEqual(self.code, 0, self.printed)
        self.assertIsNotNone(self.model, self.printed)
        tmp = tempfile.TemporaryDirectory(prefix='wp', dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.flags = self.root / 'flags'
        self.flags.mkdir()
        bin_ = self.root / 'bin'
        bin_.mkdir()
        for name in ('ssh', 'node'):
            (bin_ / name).write_text(DOWN)
            (bin_ / name).chmod(0o755)
        env = {'PATH': f'{bin_}:{os.environ["PATH"]}', 'KEEPER_FLAGS': str(self.flags), 'DISPATCH_NODE': str(bin_ / 'node'),
               'GRILL_WITH_UI': str(self.root / 'grill-with-ui'), 'DISPATCH_TUNNEL_DIR': str(self.root / 'tunnels')}
        for k, v in env.items():
            self.addCleanup(os.environ.__setitem__, k, os.environ[k]) if k in os.environ else self.addCleanup(os.environ.pop, k, None)
            os.environ[k] = v
        self.n = 0

    def steps_of(self, action):
        states = self.model['states']
        out = [(states[s['from']], states[s['to']]) for s in self.model['steps'] if s['action'] == action]
        self.assertTrue(out, action)
        return out

    def world(self, v):
        """A fresh state folder, a grill page on brother-vm in the model state `v`, and its task at the grill gate."""
        self.n += 1
        state = self.root / f'state{self.n}'
        state.mkdir()
        for f in self.flags.glob('*'):
            if f.name != 'calls.jsonl':
                f.unlink()
        if v['machine'] == 'down':
            (self.flags / 'down').touch()
        page = Page(self.flags, SESSION, up=v['page'] == 'up' and v['machine'] == 'up')
        self.addCleanup(page.close)
        task = ledger.Task(id=f'o/r#{self.n}', repo='o/r', number=self.n, title='A grill', body='the spec', step='grill', ui=False,
                           approvals=frozenset(), artifacts={'grill-page': page.url, 'grill-session': SESSION}, step_labels=('grill',),
                           machine='brother-vm')
        line = {**self.d.gate_line(task, 'grill', page.url, v['reachable']), 'since': 0}
        return state, page, task, line

    def test_the_owners_rules_hold_on_the_proposed_flow(self):
        held = self.printed.split('## Rules that hold')[1]
        for rule in ('ListedUntilAnswered', 'NeedsYouUntilAnswered', 'PageComesBack', 'NoDeadlock'):
            self.assertIn(rule, held)
        self.assertTrue(self.model['complete'], 'model.json holds every state, so the replays below see all of it')

    def test_todays_flow_drops_the_page_from_the_list_and_needs_you(self):
        _, _, printed = check('today.cfg')
        for rule in ('ListedUntilAnswered', 'NeedsYouUntilAnswered'):
            self.assertIn(f'## {rule} breaks', printed)

    def test_a_every_function_that_writes_the_waiting_list_is_in_the_model(self):
        done = subprocess.run([str(STATECHART), 'handlers', str(self.out / 'model.json'), '--root', str(ROOT), '--writes', WRITES,
                               'bin/dispatch', 'dispatcher'], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_b_the_tick_lists_the_page_where_the_model_does(self):
        """Two ways a tick meets a machine that is down: the tunnel to open the page fails (open_for_owner), or the task's tick fails
        earlier because the machine's Orca does not answer (still_listed keeps its line from the tick before). Both end in the model's
        next state."""
        for v, w in self.steps_of('TickLists'):
            with self.subTest(state=v):
                state, page, task, before = self.world(v)
                if v['machine'] == 'up':        # the page was opened when its worker started it
                    (state / 'opened').mkdir()
                    (state / 'opened' / f'o__r-{task.number}-grill').write_text(page.url)
                url, _, reachable = self.d.open_for_owner(task, 'grill', state)
                lines = [self.d.gate_line(task, 'grill', url, reachable)] if url else []
                ways = [lines]
                if v['machine'] == 'down':
                    err = workers.OrcaError('orca: Could not connect to the remote Orca runtime on brother-vm')
                    ways.append(self.d.still_listed([before], err))
                for got in ways:
                    self.assertEqual(bool(got), w['listed'])
                    self.assertEqual(got[0]['reachable'], w['reachable'])
                    self.assertEqual((got[0]['url'], got[0]['session'], got[0]['machine']), (page.url, SESSION, 'brother-vm'))

    def test_b_the_keeper_serves_or_marks_the_page_where_the_model_does(self):
        for action in ('KeeperReserves', 'KeeperFails'):
            for v, w in self.steps_of(action):
                with self.subTest(action=action, state=v):
                    state, page, task, line = self.world(v)
                    askpage.write_waiting(state, [line], now=1.0)        # listed a while ago: past the worker's first minute
                    self.d.keep_pages(state, [task])
                    after = json.loads(askpage.waiting_file(state).read_text())['items']
                    self.assertEqual([i['key'] for i in after], [line['key']])
                    self.assertEqual(after[0]['reachable'], w['reachable'])
                    self.assertEqual(pagekeeper.probe(page.url) == SESSION, w['page'] == 'up')

    def test_b_needs_you_opens_and_closes_where_the_model_does(self):
        for v, w in self.steps_of('NeedsYouSync'):
            with self.subTest(state=v):
                state, page, task, line = self.world(v)
                askpage.write_waiting(state, [line] if v['listed'] else [])
                if v['needs']:
                    needsyou._path(state).write_text(json.dumps({line['key']: {'item': 'item-1', 'task': task.id}}))
                ops = needsyou.plan(state)
                self.assertEqual([o['op'] for o in ops], ['open' if w['needs'] else 'close'])
                self.assertEqual(ops[0]['key'], line['key'])

    def test_the_waiting_list_marks_a_page_whose_machine_does_not_answer(self):
        state, page, task, line = self.world({'machine': 'down', 'page': 'dead', 'reachable': False})
        askpage.write_waiting(state, [line])
        shown = askpage.render_list(askpage.waiting(state))
        self.assertIn(page.url, shown)
        self.assertIn('machine is not answering', shown)


if __name__ == '__main__':
    unittest.main()
