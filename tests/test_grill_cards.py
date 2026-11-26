"""pane/steps/grill-cards (sf#362) puts a batch-grill-me round on Pane Approvals cards: questions split into cards of 2 to 4 (one
question alone gets --choices), the settled decisions and facts on one page linked from every card, the answers written to
answers-N.json and under the round in grill.md, a Confirm card when the frontier is empty, a re-post when Pane gives up waiting,
and the typed answer-round step when notify is unavailable. runpane is a fake on PATH that answers from a script and logs calls."""

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'grill-cards'

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ['FAKE_STATE']
    state = json.load(open(state_path))
    args = [a for a in sys.argv[1:] if a != '--json']
    state['calls'].append(args)
    if args[:2] == ['panels', 'open']:
        print(json.dumps({'ok': True}))
    elif args[:1] == ['notify']:
        reply = state['replies'].pop(0) if state['replies'] else {'unavailable': True, 'next': 'ask in the terminal'}
        if reply == 'pick':
            card = next(c for c in reversed(state['calls']) if '--ui' in c)
            if '--questions' in card:
                qs = json.loads(card[card.index('--questions') + 1])
                picked = [next(c['label'] for c in q['choices'] if c.get('recommended')) for q in qs]
                reply = {'answer': picked[0], 'answers': picked}
            else:
                cs = json.loads(card[card.index('--choices') + 1])
                reply = {'answer': next(c['label'] for c in cs if c.get('recommended'))}
        print(json.dumps(reply))
    else:
        sys.exit(f'fake runpane: {args}')
    json.dump(state, open(state_path, 'w'))
""")


def question(n, recommended=0, choices=2):
    return {
        'id': f'q{n}',
        'title': f'Question {n}?',
        'choices': [{'label': f'Q{n} option {c}', 'detail': f'what {c} does', 'recommended': c == recommended} for c in range(choices)],
    }


def round_file(n=1, questions=(), settled=('Brands own the order source',), facts=('The API answers in 300 ms',)):
    return {'round': n, 'settled': list(settled), 'facts': list(facts), 'questions': list(questions)}


class GrillCards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        (self.bin / 'runpane').write_text(FAKE_RUNPANE)
        (self.bin / 'runpane').chmod(0o755)
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir()
        self.state_path = self.root / 'state.json'
        (self.scratch / 'grill.md').write_text('# Grill\n\n## Round 1\n\n1. Question 1? (rec: option 0)\n')

    def post(self, rnd, replies):
        (self.scratch / 'round.json').write_text(json.dumps(rnd))
        self.state_path.write_text(json.dumps({'calls': [], 'replies': list(replies)}))
        env = {**os.environ, 'FAKE_STATE': str(self.state_path), 'PANE_RUNPANE_BIN': str(self.bin / 'runpane'),
               'PANE_SCRATCH_DIR': str(self.scratch), 'PANE_WORKSPACE_PATH': str(self.root)}  # fmt: skip
        return subprocess.run([str(STEP), 'post'], env=env, capture_output=True, text=True, check=False, timeout=60)

    def calls(self, kind='notify'):
        return [c for c in json.loads(self.state_path.read_text())['calls'] if c[0] == kind]

    def cards(self):
        return [c for c in self.calls() if '--ui' in c]

    @staticmethod
    def arg(call, name):
        return call[call.index(name) + 1] if name in call else None

    def answers(self, n=1):
        return json.loads((self.scratch / f'answers-{n}.json').read_text())

    def test_nine_questions_make_three_cards_of_two_to_four_each_with_the_page_linked(self):
        done = self.post(round_file(questions=[question(n) for n in range(1, 10)]), ['pick'] * 3)
        self.assertEqual(done.returncode, 0, done.stderr)
        cards = self.cards()
        self.assertEqual(len(cards), 3)
        sizes = [len(json.loads(self.arg(c, '--questions'))) for c in cards]
        self.assertEqual(sum(sizes), 9)
        self.assertTrue(all(2 <= s <= 4 for s in sizes), sizes)
        self.assertEqual(self.arg(cards[0], '--title'), 'Grill round 1, card 1/3: Question 1?')
        self.assertTrue(self.arg(cards[2], '--title').startswith('Grill round 1, card 3/3: '))
        page = self.scratch / 'round-1.html'
        for card in cards:
            self.assertEqual(self.arg(card, '--ui'), 'options')
            links = json.loads(self.arg(card, '--links'))
            self.assertEqual(links[0]['path'], str(page))
            for q in json.loads(self.arg(card, '--questions')):
                self.assertEqual(sum(1 for c in q['choices'] if c.get('recommended')), 1)
        html = page.read_text()
        self.assertIn('Brands own the order source', html)
        self.assertIn('The API answers in 300 ms', html)
        opened = self.calls('panels')
        self.assertEqual(self.arg(opened[0], '--url'), page.as_uri())

    def test_five_questions_never_leave_one_alone_on_a_card(self):
        self.post(round_file(questions=[question(n) for n in range(1, 6)]), ['pick'] * 2)
        sizes = [len(json.loads(self.arg(c, '--questions'))) for c in self.cards()]
        self.assertEqual(sorted(sizes), [2, 3])

    def test_a_single_question_is_one_card_with_choices(self):
        done = self.post(round_file(questions=[question(1, recommended=1, choices=3)]), ['pick'])
        self.assertEqual(done.returncode, 0, done.stderr)
        (card,) = self.cards()
        self.assertIsNone(self.arg(card, '--questions'))
        self.assertEqual([c['label'] for c in json.loads(self.arg(card, '--choices'))], ['Q1 option 0', 'Q1 option 1', 'Q1 option 2'])
        self.assertEqual(self.arg(card, '--title'), 'Grill round 1, card 1/1: Question 1?')
        self.assertEqual(self.answers()['answers'], [{'id': 'q1', 'title': 'Question 1?', 'answer': 'Q1 option 1', 'recommended': True}])

    def test_answers_and_notes_are_written_back_under_the_round(self):
        rnd = round_file(questions=[question(n) for n in range(1, 4)])
        reply = {'answer': 'Q1 option 1', 'answers': ['Q1 option 1', 'Q2 option 0', 'Q3 option 0'], 'note': 'Q1: only for brands'}
        done = self.post(rnd, [reply])
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = self.answers()
        self.assertEqual(answers['round'], 1)
        self.assertEqual([a['answer'] for a in answers['answers']], ['Q1 option 1', 'Q2 option 0', 'Q3 option 0'])
        self.assertEqual([a['recommended'] for a in answers['answers']], [False, True, True])
        self.assertEqual(answers['notes'], ['Q1: only for brands'])
        grill = (self.scratch / 'grill.md').read_text()
        self.assertTrue(grill.startswith('# Grill\n\n## Round 1\n\n1. Question 1?'))
        self.assertIn('### Round 1 answers', grill)
        self.assertIn('- q1 Question 1?: Q1 option 1', grill)
        self.assertIn('- q2 Question 2?: Q2 option 0 (recommended)', grill)
        self.assertIn('- Note: Q1: only for brands', grill)

    def test_a_typed_reply_is_kept_as_a_note_for_the_griller(self):
        typed = {'reply': 'what does option 1 cost?', 'id': 'Q-7', 'replyId': 'r-7', 'next': 'took'}
        done = self.post(round_file(questions=[question(1), question(2)]), [typed])
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = self.answers()
        self.assertEqual(answers['notes'], ['what does option 1 cost?'])
        self.assertEqual([a['answer'] for a in answers['answers']], ['', ''])
        self.assertIn('- Note: what does option 1 cost?', (self.scratch / 'grill.md').read_text())

    def test_waiting_resumes_and_a_card_pane_gave_up_on_is_posted_again(self):
        replies = [{'waiting': True, 'id': 'Q-3'}, {'unavailable': True, 'next': 'wait ended'}, {'waiting': True, 'id': 'Q-4'}, 'pick']
        done = self.post(round_file(questions=[question(1), question(2)]), replies)
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = self.calls()
        self.assertEqual(self.arg(calls[1], '--resume'), 'Q-3')
        self.assertEqual(len(self.cards()), 2)
        self.assertEqual(self.arg(calls[3], '--resume'), 'Q-4')
        self.assertEqual(len(self.answers()['answers']), 2)

    def test_notify_unavailable_falls_back_to_the_typed_round(self):
        done = self.post(round_file(questions=[question(1), question(2)]), [{'unavailable': True, 'next': 'Notify is off'}])
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('unavailable', done.stderr)
        self.assertFalse((self.scratch / 'answers-1.json').exists())
        self.assertNotIn('answers', (self.scratch / 'grill.md').read_text().lower())

    def test_a_pane_session_refusing_workers_is_named_as_the_cause_and_the_round_stays_on_the_page(self):
        why = 'Not shown to the person: in a Pane Session, only the orchestrator asks the person.'
        nxt = 'Ask the orchestrator instead: run runpane report --state blocked --question "<your question>"'
        done = self.post(round_file(questions=[question(1), question(2)]), [{'unavailable': why, 'next': nxt}])
        self.assertEqual(done.returncode, 1)
        self.assertIn('Pane Session', done.stderr)
        self.assertNotIn('runpane report', done.stderr)
        self.assertTrue((self.scratch / 'round-1.html').is_file())
        grill = (self.scratch / 'grill.md').read_text()
        self.assertIn('Round 1 typed', grill)
        self.assertIn('Question 1?', grill)
        self.assertIn('Q1 option 0', grill)

    def test_answers_given_before_notify_went_away_are_kept_for_the_typed_round(self):
        rnd = round_file(questions=[question(n) for n in range(1, 6)])
        done = self.post(rnd, [{'answer': 'Q1 option 1', 'answers': ['Q1 option 1', 'Q2 option 0', 'Q3 option 0'], 'note': 'keep q1'}])
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('unavailable', done.stderr)
        answers = self.answers()
        self.assertEqual([a['id'] for a in answers['answers']], ['q1', 'q2', 'q3'])
        self.assertEqual(answers['unanswered'], ['q4', 'q5'])
        self.assertNotIn('confirmed', answers)
        grill = (self.scratch / 'grill.md').read_text()
        self.assertIn('- q1 Question 1?: Q1 option 1', grill)
        self.assertIn('- Note: keep q1', grill)
        self.assertIn('q4, q5', grill)

    def test_a_question_without_exactly_one_recommended_choice_goes_back_to_the_griller_before_any_card(self):
        bad = question(1)
        bad['choices'][1]['recommended'] = True
        done = self.post(round_file(questions=[bad, question(2)]), ['pick'])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.cards(), [])
        self.assertFalse((self.scratch / 'answers-1.json').exists())
        grill = (self.scratch / 'grill.md').read_text()
        self.assertIn('### Round 1 not posted', grill)
        self.assertIn('q1 needs exactly one recommended choice', grill)

    def test_a_card_pane_refuses_goes_back_to_the_griller_not_answered(self):
        refused = {'ok': False, 'error': {'code': 'ERR_NOTIFY_CHOICES', 'message': 'at most 9 choices'}}
        done = self.post(round_file(questions=[question(1, choices=10)]), [refused])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse((self.scratch / 'answers-1.json').exists())
        grill = (self.scratch / 'grill.md').read_text()
        self.assertIn('### Round 1 not posted', grill)
        self.assertIn('at most 9 choices', grill)
        self.assertNotIn('no pick', grill)

    def test_a_round_of_the_wrong_shape_goes_back_to_the_griller(self):
        shapes = [
            {'round': 1, 'questions': ['oops']},
            {'round': 1, 'questions': [{'id': 'q1', 'title': 'Q?', 'choices': ['x', 'y']}]},
            {'round': 1, 'questions': [{'id': 'q1', 'title': 'Q?', 'choices': [{'recommended': True}, {'label': 'b'}]}]},
            {'round': 1, 'questions': {'q1': 'not a list'}},
        ]
        for shape in shapes:
            with self.subTest(shape=shape):
                (self.scratch / 'grill.md').write_text('# Grill\n')
                done = self.post(shape, ['pick'])
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.cards(), [])
                self.assertIn('### Round 1 not posted', (self.scratch / 'grill.md').read_text())

    def test_the_step_parses_on_the_macs_python_3_9(self):
        python39 = Path('/usr/bin/python3')
        if not python39.exists():
            self.skipTest('no /usr/bin/python3 on this machine')
        for step in sorted((ROOT / 'pane' / 'steps').iterdir()):
            if step.is_file() and step.read_text(errors='replace').startswith('#!/usr/bin/env python3'):
                with self.subTest(step=step.name):
                    code = 'import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])'
                    done = subprocess.run([str(python39), '-c', code, str(step)], capture_output=True, text=True, check=False)
                    self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_missing_round_file_goes_back_to_the_griller(self):
        self.state_path.write_text(json.dumps({'calls': [], 'replies': []}))
        env = {**os.environ, 'FAKE_STATE': str(self.state_path), 'PANE_RUNPANE_BIN': str(self.bin / 'runpane'),
               'PANE_SCRATCH_DIR': str(self.scratch), 'PANE_WORKSPACE_PATH': str(self.root)}  # fmt: skip
        done = subprocess.run([str(STEP), 'post'], env=env, capture_output=True, text=True, check=False, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.cards(), [])
        self.assertIn('round.json', (self.scratch / 'grill.md').read_text())

    def test_an_empty_frontier_asks_to_confirm_and_records_it(self):
        done = self.post(round_file(n=4), ['pick'])
        self.assertEqual(done.returncode, 0, done.stderr)
        (card,) = self.cards()
        labels = [c['label'] for c in json.loads(self.arg(card, '--choices'))]
        self.assertEqual(labels, ['Confirm', 'Change something'])
        self.assertTrue(self.arg(card, '--title').startswith('Grill round 4: '))
        self.assertTrue(self.answers(4)['confirmed'])
        self.assertIn('Shared understanding confirmed', (self.scratch / 'grill.md').read_text())

    def test_change_something_does_not_confirm(self):
        done = self.post(round_file(n=4), [{'answer': 'Change something', 'note': 'timeouts are per brand'}])
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = self.answers(4)
        self.assertFalse(answers['confirmed'])
        self.assertEqual(answers['notes'], ['timeouts are per brand'])
        grill = (self.scratch / 'grill.md').read_text()
        self.assertNotIn('Shared understanding confirmed', grill)
        self.assertIn('not confirmed', grill)


if __name__ == '__main__':
    unittest.main()
