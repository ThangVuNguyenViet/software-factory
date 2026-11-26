"""pane/steps/matt-route (sf#375): sf-matt-pocock routes by code first. The rules are a table of real request shapes; the model router is
reached only on `unsure`; `do-it` starts a one-ticket batch with no grill and no spec. runpane is a fake that logs what it was asked."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_matt_batch import FAKE_RUNPANE

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'matt-route'
PROFILE = ROOT / 'pane' / 'profiles' / 'sf-matt-pocock.profile.yaml'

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

    def test_do_it_launches_one_ticket_with_the_request_and_no_grill(self):
        done = self.run_step('just do it: rename the Settings tab to Account', 'do-it')
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        launched = json.loads(self.state_path.read_text())['launched']
        self.assertEqual([entry['profile'] for entry in launched], ['sf-matt-ticket'])
        self.assertIn('rename the Settings tab to Account', launched[0]['prompt'])


class Profile(unittest.TestCase):
    text = PROFILE.read_text()

    def test_the_route_is_code_first_and_the_agent_is_only_the_fallback(self):
        flow = self.text.split('\nflow:')[1]
        self.assertIn('start: classify', flow)
        self.assertRegex(flow, r'classify:\n    run: .*matt-route" classify')
        self.assertIn('unsure: route', flow)

    def test_the_router_has_all_three_outcomes(self):
        self.assertRegex(self.text, r'outcomes: \{ idea: grill, tickets: plan-batch, just do it: do-it \}')


if __name__ == '__main__':
    unittest.main()
