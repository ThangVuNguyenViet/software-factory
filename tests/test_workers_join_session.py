"""Retro 3: every worker software-factory starts joins a Pane Session, and a worker in a bare Pane has exactly one way to ask.

pane/workers.py launches a profile run with the caller's Session (none: Pane makes a new one) and associates the run's Pane with
its Session. pane/cards.py decides who may call notify: a Session worker never does (its orchestrator relays), a bare Pane's tab
reports blocked once (Autopilot relays), and only a caller outside any Pane tab posts a notify card. runpane is a fake that logs."""

import json
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import cards
import proposals
import workers

FAKE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    log = os.environ['FAKE_LOG']
    args = [a for a in sys.argv[1:] if a != '--json']
    with open(log, 'a') as out:
        out.write(json.dumps(args) + '\\n')
    if args[:2] == ['profiles', 'launch']:
        session = args[args.index('--session') + 1] if '--session' in args else 'sess-new'
        print(json.dumps({'ok': True, 'run': {'id': 'run-1', 'paneId': 'pane-7', 'sessionId': session}}))
    elif args[:2] == ['sessions', 'associate']:
        print(json.dumps({'ok': True}))
    elif args[:1] == ['report']:
        print(json.dumps({'ok': True, 'paneId': 'pane-7', 'panelId': 'tab-1', 'sessionIds': [], 'report': {'state': 'blocked'}}))
    elif args[:1] == ['notify']:
        print(json.dumps({'answer': 'Yes'}))
    else:
        sys.exit(f'fake runpane: {args}')
""")

CARD = ['--ui', 'options', '--title', 'Ship it?', '--context', 'The page is open.', '--choices',
        json.dumps([{'label': 'Yes', 'recommended': True}, {'label': 'No'}, {'label': 'Hold: leave the PR open'}]),
        '--links', json.dumps([{'label': 'Page', 'path': '/tmp/page.html'}, {'label': 'PR #3', 'url': 'https://x/pull/3'}])]  # fmt: skip
TAB = ('PANE_PANEL_ID', 'PANE_SESSION_DIR', 'PANE_ORCHESTRATION_SESSION_ID', 'PANE_SCRATCH_DIR')


class WithFake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'runpane'
        self.bin.write_text(FAKE)
        self.bin.chmod(0o755)
        self.log = self.root / 'log'
        clean = {k: v for k, v in os.environ.items() if k not in TAB}
        env = mock.patch.dict(os.environ, {**clean, 'FAKE_LOG': str(self.log), 'PANE_RUNPANE_BIN': str(self.bin),
                                           'SF_APPROVALS_DIR': str(self.root / 'approvals')}, clear=True)  # fmt: skip
        env.start()
        self.addCleanup(env.stop)

    def calls(self, kind=None):
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        found = [json.loads(line) for line in lines]
        return [c for c in found if not kind or c[: len(kind)] == kind]


def approval(stream='o/r#1'):
    return {'approval': proposals.from_answer(stream, stream, 'yes', 'test', 'now', 'you', 'test')['id'], 'workstream': stream}


class Launch(WithFake):
    def test_started_with_a_session_it_launches_in_it_and_associates_its_pane(self):
        result, done = workers.launch(str(self.bin), 'sf-ticket', 'do it', session='sess-1', repo=4, **approval())
        self.assertEqual(done.returncode, 0, done.stderr)
        (launched,) = self.calls(['profiles', 'launch'])
        self.assertEqual(launched[launched.index('--session') + 1], 'sess-1')
        self.assertEqual(self.calls(['sessions', 'associate']), [['sessions', 'associate', '--session', 'sess-1', '--pane', 'pane-7']])
        self.assertTrue(result['joined'])

    def test_started_without_one_pane_makes_a_session_and_the_pane_joins_it(self):
        result, _ = workers.launch(str(self.bin), 'sf-ticket', 'do it', **approval())
        (launched,) = self.calls(['profiles', 'launch'])
        self.assertNotIn('--session', launched)
        self.assertEqual(self.calls(['sessions', 'associate']), [['sessions', 'associate', '--session', 'sess-new', '--pane', 'pane-7']])
        self.assertTrue(result['joined'])

    def test_the_callers_session_is_its_run_then_the_orchestrator_then_its_session_folder(self):
        folder = '/u/.pane/sessions/__orchestration_session_abc__'
        self.assertEqual(workers.caller_session({'sessionId': 's-run'}, {'PANE_SESSION_DIR': folder}), 's-run')
        self.assertEqual(workers.caller_session(None, {'PANE_ORCHESTRATION_SESSION_ID': 's-orch'}), 's-orch')
        self.assertEqual(workers.caller_session(None, {'PANE_SESSION_DIR': folder}), '__orchestration_session_abc__')
        self.assertIsNone(workers.caller_session(None, {'PANE_SESSION_DIR': '/tmp/scratch'}))
        self.assertIsNone(workers.caller_session(None, {}))


class OnePathToAsk(WithFake):
    def test_a_session_worker_never_calls_notify(self):
        with (
            mock.patch.dict(os.environ, {'PANE_PANEL_ID': 'tab-1', 'PANE_SESSION_DIR': str(self.root)}),
            self.assertRaises(cards.Unavailable) as raised,
        ):
            cards.ask(CARD)
        self.assertNotIsInstance(raised.exception, cards.Asked)
        self.assertEqual(self.calls(), [], 'nothing posted: the step hands the card to its orchestrator')

    def test_a_bare_worker_asks_once_by_its_blocked_report_with_the_cards_buttons(self):
        with (
            mock.patch.dict(os.environ, {'PANE_PANEL_ID': 'tab-1', 'PANE_SCRATCH_DIR': str(self.root)}),
            self.assertRaises(cards.Asked) as raised,
        ):
            cards.ask(CARD)
        self.assertIn('Autopilot relays it', str(raised.exception))
        self.assertEqual(self.calls(['notify']), [], 'a bare worker never calls notify')
        (report,) = self.calls(['report'])
        self.assertEqual(report[report.index('--state') + 1], 'blocked')
        self.assertEqual(report[report.index('--question') + 1], 'Ship it?')
        self.assertEqual(json.loads(report[report.index('--choices') + 1])[0], {'label': 'Yes', 'recommended': True})
        status = json.loads(Path(report[report.index('--summary-file') + 1]).read_text())['needs_you']
        self.assertEqual(status['files'], ['/tmp/page.html'])
        self.assertIn('https://x/pull/3', status['why'])

    def test_a_caller_outside_any_pane_tab_and_an_orchestrator_post_the_card(self):
        self.assertEqual(cards.ask(CARD), {'answer': 'Yes'})
        with mock.patch.dict(os.environ, {'PANE_PANEL_ID': 'o', 'PANE_ORCHESTRATION_SESSION_ID': 's', 'PANE_SESSION_DIR': '/s'}):
            self.assertEqual(cards.ask(CARD), {'answer': 'Yes'})
        self.assertEqual(len(self.calls(['notify'])), 2)
        self.assertEqual(self.calls(['report']), [])


class EveryLaunchSiteJoins(unittest.TestCase):
    """The step scripts start workers only through pane/workers.py, never with their own `profiles launch`, `panes create` or
    `panels create`, and no script calls notify outside pane/cards.py."""

    SCRIPTS = tuple(ROOT / 'pane' / 'steps' / n for n in ('matt-batch', 'sf-step', 'research-handoff', 'grill-cards', 'spec-cards'))

    def test_no_step_launches_a_worker_by_hand(self):
        for path in self.SCRIPTS:
            text = path.read_text()
            for banned in ("'profiles', 'launch'", "'panes', 'create'", "'panels', 'create'", "'notify'"):
                self.assertNotIn(banned, text, f'{path.name} calls runpane {banned} itself; use pane/workers.py or pane/cards.py')

    def test_the_launching_steps_use_workers_launch(self):
        for name in ('matt-batch', 'sf-step', 'research-handoff'):
            self.assertIn('workers.launch(', (ROOT / 'pane' / 'steps' / name).read_text(), name)


if __name__ == '__main__':
    unittest.main()
