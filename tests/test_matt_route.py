"""pane/steps/matt-route (sf#375): sf-matt-pocock routes by code first. The rules are a table of real request shapes; the model router is
reached only on `unsure`; `do-it` starts a one-ticket batch with no grill and no spec. runpane is a fake that logs what it was asked."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_matt_batch import FAKE_RUNPANE

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'matt-route'
PROFILE = ROOT / 'pane' / 'profiles' / 'sf-matt-pocock.profile.yaml'
RESEARCH = ROOT / 'pane' / 'profiles' / 'sf-research.profile.yaml'

loader = importlib.machinery.SourceFileLoader('matt_route', str(STEP))
spec = importlib.util.spec_from_loader('matt_route', loader)
route = importlib.util.module_from_spec(spec)
loader.exec_module(route)

CASES = [
    ('Build #389 and #390, both agent-ready', 'tickets'),
    ('o/r#412: fix the timeout', 'tickets'),
    ('https://github.com/o/r/issues/77 please', 'tickets'),
    ('Fix PR #480: the note says rename the column', 'tickets'),
    ('Plan the next batch of the map', 'tickets'),
    ('just do it: rename the Settings tab to Account', 'just do it'),
    ('quick fix, the footer year is wrong', 'just do it'),
    ('skip the spec and add the export button', 'just do it'),
    ('Idea: let brands answer where-is-my-order', 'idea'),
    ('what if we showed the courier on the order page?', 'idea'),
    ('I am not sure how onboarding should work, brainstorm with me', 'idea'),
    ('#12 is an idea, grill me on it', 'unsure'),
    ('just do it, but explore the options first', 'unsure'),
    ('make the checkout faster', 'unsure'),
    ('Improve the invoices page', 'unsure'),
]


class Rules(unittest.TestCase):
    def test_each_request_shape_routes_as_the_owner_would(self):
        for request, expected in CASES:
            self.assertEqual(route.classify(request)[0], expected, request)

    def test_every_answer_says_why(self):
        for request, _ in CASES:
            self.assertGreater(len(route.classify(request)[1].split()), 2, request)


class Steps(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'runpane').write_text(FAKE_RUNPANE)
        (bin_dir / 'runpane').chmod(0o755)
        self.state_path = self.root / 'state.json'
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir()
        self.bin = bin_dir

    def run_step(self, prompt, *args):
        self.state_path.write_text(
            json.dumps(
                {
                    'runs': [
                        {
                            'id': 'abcd1234ef',
                            'paneId': 'p1',
                            'prompt': prompt,
                            'state': 'running',
                            'repoId': 4,
                            'sessionId': 's1',
                            'history': [],
                            'updatedAt': '1',
                            'profile': 'sf-matt-pocock',
                            'harness': {},
                        }
                    ],
                    'launched': [],
                    'merges': [],
                    # the launched ticket finishes with no change, so `do-it`'s wait for it ends
                    'complete': [{'ref': 'do-it-abcd1234', 'kind': 'none'}],
                }
            )
        )
        env = {
            **os.environ,
            'PATH': f'{self.bin}:{os.environ["PATH"]}',
            'FAKE_STATE': str(self.state_path),
            'PANE_RUNPANE_BIN': str(self.bin / 'runpane'),
            'PANE_SESSION_ID': 'p1',
            'PANE_SCRATCH_DIR': str(self.scratch),
            'PANE_SESSION_DIR': str(self.root / 'session'),
            'PANE_WORKSPACE_PATH': str(self.root),
            'MATT_BATCH_POLL': '0',
            'FAKE_ROOT': str(self.root),
            'FAKE_STEP': str(ROOT / 'pane' / 'steps' / 'matt-batch'),
        }
        return subprocess.run([str(STEP), *args], capture_output=True, text=True, env=env, check=False)

    def test_classify_decides_and_the_is_steps_chain_over_the_record(self):
        done = self.run_step('Build #389', 'classify')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads((self.scratch / 'route.json').read_text())['route'], 'tickets')
        self.assertEqual(self.run_step('Build #389', 'is', 'tickets').returncode, 0)
        self.assertEqual(self.run_step('Build #389', 'is', 'just-do-it').returncode, 1)

    def test_an_unsure_request_leaves_the_decision_to_the_router_agent(self):
        done = self.run_step('make the checkout faster', 'classify')
        self.assertEqual(done.returncode, 1)
        self.assertEqual(json.loads((self.scratch / 'route.json').read_text())['route'], 'unsure')

    def test_do_it_proposes_one_ticket_with_the_request_and_no_grill(self):
        # Owner, 2026-11-26: "just do it" skips the grill and the spec, never the approval; matt-batch propose follows.
        done = self.run_step('just do it: rename the Settings tab to Account', 'do-it')
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertEqual(json.loads(self.state_path.read_text())['launched'], [], 'nothing starts before the proposal card')
        (member,) = json.loads((self.scratch / 'batch.json').read_text())['members']
        self.assertEqual(member['kind'], 'build')
        self.assertIn('rename the Settings tab to Account', member['note'])


class Profile(unittest.TestCase):
    text = PROFILE.read_text()

    def test_the_route_is_code_first_and_the_agent_is_only_the_fallback(self):
        flow = self.text.split('\nflow:')[1]
        self.assertIn('start: classify', flow)
        self.assertRegex(flow, r'classify:\n    run: .*matt-route" classify')
        self.assertIn('unsure: route', flow)

    def test_the_router_is_code_that_always_reports_and_its_failure_offers_all_three_entries(self):
        # owner, 2026-11-26: "Which outcome did route have?" came from a router agent tab that closed unreported.
        flow = self.text.split('\nflow:')[1].split('\nsamples:')[0]
        self.assertRegex(
            flow,
            r'  route:\n    run: .*matt-route" judge sf-matt-pocock\'\n.*\n    outcomes: \{ decided: is-tickets, failed: route-failed \}',
        )
        self.assertRegex(
            flow,
            r'route-failed:\n    ask: .*\n    choices: \{ "Grill it as an idea": grill, Plan tickets now: plan-batch, Just do it: do-it \}',
        )
        self.assertNotRegex(flow, r'\n    agent: router\n')


class ResearchProfile(unittest.TestCase):
    text = RESEARCH.read_text()

    def test_the_research_router_is_code_chained_over_the_record(self):
        flow = self.text.split('\nflow:')[1].split('\nsamples:')[0]
        self.assertIn('start: route', flow)
        self.assertRegex(
            flow, r'  route:\n    run: .*matt-route" judge sf-research\'\n.*\n    outcomes: \{ decided: is-ui, failed: route-failed \}'
        )
        self.assertIn('outcomes: { ui: ui-research, other: is-architecture }', flow)
        self.assertIn('outcomes: { architecture: sota-research, both: sota-research-first }', flow)
        self.assertRegex(
            flow,
            r'choices: \{ "Research both": sota-research-first, UI only: ui-research, Architecture only: sota-research \}',
        )
        self.assertNotRegex(flow, r'\n    agent: router\n')


FAKE_ASK = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    args = [a for a in sys.argv[1:] if a != '--json']
    state = json.load(open(os.environ['FAKE_STATE']))
    if args[:2] == ['profiles', 'runs']:
        print(json.dumps({'ok': True, 'runs': state['runs']}))
    elif args[:1] == ['ask']:
        state.setdefault('asks', []).append(args)
        json.dump(state, open(os.environ['FAKE_STATE'], 'w'))
        answers = state['answers']
        answer = answers[min(len(state['asks']), len(answers)) - 1]
        if answer == 'CRASH':
            sys.exit(1)
        if answer == 'HANG':
            import time; time.sleep(30)
        print(json.dumps({'ok': True, 'answer': answer}))
""")


class Judge(unittest.TestCase):
    """`judge` is the router as code: it ends on every path with exit 0 (route.json written) or exit 1 (the choices card)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fake = self.root / 'runpane'
        fake.write_text(FAKE_ASK)
        fake.chmod(0o755)
        self.state = self.root / 'state.json'
        self.scratch = self.root / 'scratch'
        self.env = {
            **os.environ,
            'FAKE_STATE': str(self.state),
            'PANE_RUNPANE_BIN': str(fake),
            'PANE_SESSION_ID': 'p1',
            'PANE_SCRATCH_DIR': str(self.scratch),
            'PANE_WORKSPACE_PATH': str(self.root),
        }

    def judge(self, profile, answers, harness=None, runs=None, timeout=20):
        if runs is None:
            runs = [{'id': 'r1', 'paneId': 'p1', 'state': 'running', 'prompt': 'make the checkout faster', 'harness': harness or {}}]
        self.state.write_text(json.dumps({'runs': runs, 'answers': answers}))
        return subprocess.run([str(STEP), 'judge', profile], capture_output=True, text=True, env=self.env, check=False, timeout=timeout)

    def asks(self):
        return json.loads(self.state.read_text()).get('asks', [])

    def route(self):
        return json.loads((self.scratch / 'route.json').read_text())

    def test_a_clear_answer_is_recorded_and_the_is_steps_read_it(self):
        done = self.judge('sf-matt-pocock', ['{"route": "tickets", "why": "it names agent-ready work"}'])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.route()['route'], 'tickets')
        self.assertEqual(subprocess.run([str(STEP), 'is', 'tickets'], env=self.env, capture_output=True, check=False).returncode, 0)
        ask = self.asks()[0]
        self.assertIn('make the checkout faster', ask[ask.index('--prompt') + 1])
        self.assertEqual(ask[ask.index('--pane') + 1], 'p1')

    def test_the_answer_may_be_wrapped_in_prose(self):
        done = self.judge('sf-research', ['Here you go:\n{"route": "Both", "why": "UX and a backend"}\nDone.'])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.route()['route'], 'both')

    def test_an_answer_naming_no_route_is_asked_once_more(self):
        done = self.judge('sf-research', ['{"route": "maybe"}', '{"route": "ui", "why": "competitor screens"}'])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.route()['route'], 'ui')
        self.assertEqual(len(self.asks()), 2)

    def test_no_usable_answer_fails_to_the_card_with_the_reason_and_never_guesses(self):
        for answers in (['not json', 'still not'], ['CRASH']):
            if (self.scratch / 'route.json').exists():
                (self.scratch / 'route.json').unlink()
            done = self.judge('sf-matt-pocock', answers)
            self.assertEqual(done.returncode, 1, answers)
            self.assertIn('the router could not decide', done.stderr)
            self.assertFalse((self.scratch / 'route.json').exists())
            self.assertLessEqual(len(self.asks()), 2)

    def test_a_run_it_cannot_find_still_ends_with_the_failed_outcome(self):
        done = self.judge('sf-research', ['{"route": "ui"}'], runs=[])
        self.assertEqual(done.returncode, 1)
        self.assertIn('no route: the router could not run', done.stderr)

    def test_the_ask_runs_on_the_routers_cli_when_it_can_ask_else_claude_sonnet(self):
        self.judge('sf-research', ['{"route": "ui"}'], harness={'router': 'codex/gpt-6', 'ui_researcher': 'claude'})
        ask = self.asks()[-1]
        self.assertEqual(ask[ask.index('--agent') + 1], 'codex')
        self.assertNotIn('--model', ask)
        self.judge('sf-research', ['{"route": "ui"}'], harness={'router': 'pi', 'ui_researcher': 'pi'})
        ask = self.asks()[-1]
        self.assertEqual((ask[ask.index('--agent') + 1], ask[ask.index('--model') + 1]), ('claude', 'sonnet'))


if __name__ == '__main__':
    unittest.main()
