"""Owner feedback becomes memory (owner, 5 Dec 2026): every owner note is kept (dispatcher/feedback.py); the nightly dream automation's
precheck runs only when there is new feedback; its brief carries the notes; a claim it adds to the repo's wiki page is pointed to by the
next brief for that repo."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, feedback  # noqa: E402


class Feedback(unittest.TestCase):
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
