"""Owner feedback becomes memory (owner, 5 Dec 2026): every owner note is kept (dispatcher/feedback.py); the nightly dream automation's
precheck runs only when there is new feedback; its brief carries the notes; a claim it adds to the repo's wiki page is pointed to by the
next brief for that repo."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import askpage, feedback, ledger, workers  # noqa: E402
from test_dispatch_merge import HEAD1, block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import Dispatch  # noqa: E402

CAREHUB = 'Braise-Lab/carehub'
NOTE = 'never show safety features in the landing tour'


class Feedback(Dispatch):
    def setUp(self):
        super().setUp()
        self.wiki = self.root / 'wiki'
        os.environ['GOD_WIKI'] = str(self.wiki)
        self.addCleanup(os.environ.pop, 'GOD_WIKI', None)

    def gate(self):
        return issue(step='merge-gate', labels=['approved:grill'],
                     comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})])

    def test_a_send_back_note_becomes_one_dated_claim_and_the_next_brief_points_to_it(self):
        self.seed(self.gate(), prs={'12': pr()})
        done = self.run_cli('review-answer', 'acme/app#7', '--head', HEAD1, '--choice', 'send-back', '--note', NOTE)
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = feedback.pending(self.home)
        self.assertEqual([(r['source'], r['task'], r['text']) for r in rows], [('review:send-back', 'acme/app#7', NOTE)])

        pending = self.run_cli('dream', '--pending')
        self.assertEqual(pending.returncode, 0)                    # the automation's precheck lets the run through
        brief = self.run_cli('dream', '--brief').stdout
        self.assertIn(NOTE, brief)
        self.assertIn('god-wiki add', brief)

        # what the dream session does with it: one dated claim on the repo's page (libexec/god-wiki, as its brief says)
        (self.wiki).mkdir()
        (self.wiki / 'index.md').write_text('# GOD wiki\n')
        add = subprocess.run([sys.executable, str(ROOT / 'libexec' / 'god-wiki'), 'add', 'carehub',
                              f'Landing tour: {NOTE} (Braise-Lab/carehub#1150)', '--date', '2026-12-05', '--wiki', str(self.wiki)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(add.returncode, 0, add.stderr)
        page = (self.wiki / 'carehub.md').read_text()
        self.assertEqual(page.count(NOTE), 1)
        self.assertIn('2026-12-05', page)
        self.run_cli('dream', '--done')
        self.assertEqual(self.run_cli('dream', '--pending').returncode, 1)     # a quiet night: skipped_precheck, no tokens

        task = ledger.parse_task(CAREHUB, issue(step='build', labels=['approved:grill']))
        for role in ('build', 'grill'):
            self.assertIn(str(self.wiki / 'carehub.md'), workers.brief(task, role, 'build'))
        other = ledger.parse_task('acme/app', issue(step='build', labels=['approved:grill']))
        self.assertNotIn('carehub.md', workers.brief(other, 'build', 'build'))

    def test_a_comment_and_an_ask_answer_with_words_are_feedback_a_bare_pick_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ask = askpage.create(state, 'gate:prototype:acme/app#7', 'gate', 'Build from this prototype?',
                                 askpage.options_of(['Go | build it', 'Change | send it back']), 'ctx', 'acme/app#7', 't', [], 0, True)
            askpage.mark_answered(state, ask['id'], 'Change', 'bigger buttons on phones')
            other = askpage.create(state, 'gate:prototype:acme/app#8', 'gate', 'Build?', askpage.options_of(['Go | x']), 'c', 'acme/app#8',
                                   't', [], 0, True)
            askpage.mark_answered(state, other['id'], 'Go')
            self.assertEqual([r['text'] for r in feedback.pending(state)], ['Change: bigger buttons on phones'])


if __name__ == '__main__':
    unittest.main()
