"""An sf-ticket run in an isolated Pane (sf#286): Pane's headless daemon with its own PANE_DIR and HOME,
the sf-ticket overlay installed, fake agents in every agent step and fake `claude` behind `runpane ask`.
It asserts only what the run did: its steps, the cards it raised and how it ended.

It needs the Pane app (`SF_PANE_APP`, default /Applications/Pane.app); without it the test is skipped,
since the run is Pane's to make."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pane' / 'testing'))

from isolated_pane import PROFILES, IsolatedPane, pane_installed


@unittest.skipUnless(pane_installed(), 'needs the Pane app (set SF_PANE_APP)')
class SfTicketRun(unittest.TestCase):
    def setUp(self):
        self.pane = IsolatedPane()
        self.addCleanup(self.pane.close)
        self.pane.start()
        print(f'\nisolated Pane {self.pane.version} at {self.pane.root}', file=sys.stderr)
        self.pane.install_profile(PROFILES / 'sf-ticket.profile.yaml')
        self.repo = self.pane.fixture_repo('fixture')

    def test_a_ticket_goes_from_survey_to_the_owners_merge(self):
        profile = self.pane.profile('sf-ticket')
        self.assertTrue(profile['valid'], profile['errors'])

        run = self.pane.launch(
            'sf-ticket',
            'ticket 1: add a greeting',
            self.repo,
            script={'implement': ['pushed'], 'code-review': ['approved'], 'try-it': ['passed']},
        )
        run = self.pane.waiting_on(run['id'], 'visual', timeout=180)
        self.pane.answer(run, choice='Merge')
        run = self.pane.wait(run['id'], lambda r: r['state'] in ('ended', 'failed'))

        self.assertEqual(run['state'], 'ended', run.get('error'))
        self.assertEqual(
            self.pane.steps(run),
            [
                ('survey', 'clear'),
                ('implement', 'pushed'),
                ('preflight', 'green'),
                ('gate', 'green'),
                ('code-review', 'approved'),
                ('asks', 'done'),
                ('try-it', 'passed'),
                ('page', 'built'),
                ('visual', 'Merge'),
                ('ship', None),
            ],
        )
        self.assertEqual([(h['step'], h['by']) for h in run['history'] if h['by'] == 'you'], [('visual', 'you')])


if __name__ == '__main__':
    unittest.main()
