"""The answer rule (3 to 5 answers, one recommended) for every question put to the person (pane/choices.py, fix 7), and cards.ask/relay refusing a card that
breaks it before Pane shows it."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import cards
import choices


def three(first='Add the warranty period'):
    return [{'label': first, 'recommended': True}, {'label': 'Let CAREHUB choose'}, {'label': 'I will say what should happen'}]


class Rule(unittest.TestCase):
    def test_three_answers_one_recommended_worded_as_the_change_pass(self):
        choices.check(three())

    def test_two_or_six_answers_are_refused(self):
        for got in (three()[:2], three() + [{'label': f'More {k}'} for k in range(3)]):
            with self.assertRaisesRegex(choices.Invalid, '3 to 5 answers'):
                choices.check(got)

    def test_four_or_five_answers_pass(self):
        # owner, 2026-11-26: "probably 3-5. I dont want it to be limited" to exactly three
        for extra in (1, 2):
            choices.check(three() + [{'label': f'More {k}'} for k in range(extra)])

    def test_no_or_two_recommended_are_refused(self):
        none = [dict(c, recommended=False) for c in three()]
        with self.assertRaisesRegex(choices.Invalid, 'exactly one answer is recommended .*, not 0'):
            choices.check(none)
        two = three()
        two[1] = {'label': 'Something else', 'recommended': True}
        with self.assertRaisesRegex(choices.Invalid, 'not 2'):
            choices.check(two)

    def test_the_recommended_answer_is_tagged_or_says_so_in_its_label(self):
        untagged = [{'label': 'Add the warranty period (recommended)'}, {'label': 'Let CAREHUB choose'}, {'label': 'Leave it'}]
        choices.check(untagged)
        both = [untagged[0], {'label': 'Let CAREHUB choose', 'recommended': True}, untagged[2]]
        with self.assertRaisesRegex(choices.Invalid, 'not 2'):
            choices.check(both)

    def test_no_answer_says_do_what_is_recommended(self):
        # owner, 2026-11-26: "no `Do what is recommended: …`": the answers are the suggestions themselves
        for label in ('Do what is recommended: merge', 'do what is recommended - merge', 'Do what is recommended'):
            with self.subTest(label=label), self.assertRaisesRegex(choices.Invalid, 'never "Do what is recommended"'):
                choices.check(three(label))

    def test_questions_are_checked_each(self):
        with self.assertRaisesRegex(choices.Invalid, '"Q2"'):
            choices.check_questions([{'title': 'Q1', 'choices': three()}, {'title': 'Q2', 'choices': three()[:2]}])

    def test_recommend_words_the_change(self):
        self.assertEqual(choices.recommend('add the warranty period.'), 'Add the warranty period')

    def test_a_free_text_finding_becomes_a_question_of_three(self):
        q = choices.finding_question({'title': 'The list keeps row 1 highlighted', 'change': 'Highlight the row being asked',
                                      'smaller': 'Drop the highlight', 'keep': 'the list and the question disagree'})  # fmt: skip
        self.assertEqual([c['label'] for c in q['choices']],
                         ['Highlight the row being asked', 'Smaller change: Drop the highlight', 'Keep it as it is'])  # fmt: skip
        self.assertEqual(q['choices'][2]['detail'], 'Cost: the list and the question disagree')
        with self.assertRaisesRegex(choices.Invalid, 'needs smaller'):
            choices.finding_question({'title': 'x', 'change': 'y', 'keep': 'z'})
        choices.check(choices.must_fix_question('a late timeout can answer twice')['choices'])


class Cards(unittest.TestCase):
    """cards.ask and cards.relay refuse a card that breaks the rule: Pane never runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / 'calls'
        fake = Path(tmp.name) / 'runpane'
        fake.write_text(f'#!/bin/sh\necho "$@" >> {self.log}\necho \'{{"answer": "x"}}\'\n')
        fake.chmod(0o755)
        os.environ['PANE_RUNPANE_BIN'] = str(fake)
        self.addCleanup(os.environ.pop, 'PANE_RUNPANE_BIN')
        self.status = Path(tmp.name) / 'status.json'
        # a caller outside any Pane tab posts notify (pane/cards.py asker); these tests may run inside one
        for name in ('PANE_PANEL_ID', 'PANE_SESSION_DIR', 'PANE_ORCHESTRATION_SESSION_ID', 'PANE_SCRATCH_DIR'):
            if name in os.environ:
                self.addCleanup(os.environ.__setitem__, name, os.environ.pop(name))

    def test_ask_refuses_a_card_of_two_answers(self):
        with self.assertRaisesRegex(cards.Refused, 'answer rule'):
            cards.ask(['--ui', 'options', '--title', 'T', '--choices', json.dumps(three()[:2])])
        self.assertFalse(self.log.exists())

    def test_ask_shows_a_card_that_keeps_the_rule(self):
        self.assertEqual(cards.ask(['--ui', 'options', '--title', 'T', '--choices', json.dumps(three())]), {'answer': 'x'})

    def test_a_verdict_of_taste_has_no_recommendation(self):
        taste = [{'label': 'Good'}, {'label': 'Bad'}, {'label': 'Neutral'}]
        self.assertEqual(cards.ask(['--ui', 'options', '--title', 'T', '--choices', json.dumps(taste)], taste=True), {'answer': 'x'})

    def test_relay_refuses_before_reporting(self):
        with self.assertRaisesRegex(cards.Refused, 'answer rule'):
            cards.relay(
                'T', status_path=self.status, questions=[{'title': 'Q', 'choices': three()[:2]}, {'title': 'R', 'choices': three()}]
            )
        self.assertFalse(self.log.exists())


if __name__ == '__main__':
    unittest.main()
