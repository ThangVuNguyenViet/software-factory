"""pane/steps/grill-cards (sf#362) puts a batch-grill-me round on Pane Approvals cards: questions split into cards of 2 to 4 (one
question alone gets --choices), the settled decisions and facts on one page linked from every card, the answers written to
answers-N.json and under the round in grill.md, a Confirm card when the frontier is empty, a re-post when Pane gives up waiting,
and a Post again card (never a typed round) when the cards cannot reach the owner. In a Pane Session the cards go to the
orchestrator as blocked reports and the answers come back from `runpane inbox`; only the owner's answer counts. runpane is a fake
on PATH that answers from a script and logs calls."""

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PANE_TAB = ('PANE_SESSION_DIR', 'PANE_PANEL_ID', 'PANE_ORCHESTRATION_SESSION_ID', 'PANE_SCRATCH_DIR')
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
    elif args[:1] == ['report']:
        n = len([c for c in state['calls'] if c[0] == 'report'])
        at = f'2026-11-26T10:00:{n:02d}.000Z'
        q = args[args.index('--question') + 1]
        state['reports'].append({'id': f'in-{n}', 'question': q, 'at': at})
        if state.get('no_session'):
            print(json.dumps({'ok': True, 'paneId': 'p', 'panelId': 'tab-1', 'sessionIds': [], 'report': {'state': 'blocked', 'reportedAt': at}}))
        else:
            print(json.dumps({'ok': True, 'paneId': 'p', 'panelId': 'tab-1', 'sessionIds': ['s-1'],
                              'report': {'state': 'blocked', 'question': q, 'reportedAt': at}}))
    elif args[:1] == ['inbox']:
        last = state['reports'][-1]
        given = state['inbox'].pop(0) if state['inbox'] else {'closed': True}
        if given == 'wait':
            state['inbox'].insert(0, 'pick') if not state['inbox'] else None
            print(json.dumps({'ok': True, 'items': [{'id': last['id'], 'panelId': 'tab-1', 'kind': 'report',
                                                       'report': {'state': 'blocked', 'question': last['question'], 'reportedAt': last['at']}}], 'answers': []}))
        elif 'closed' in given:
            print(json.dumps({'ok': True, 'items': [], 'answers': []}))
        else:
            if given == 'pick':
                card = next(c for c in reversed(state['calls']) if c[0] == 'report')
                if '--questions' in card:
                    qs = json.loads(card[card.index('--questions') + 1])
                    text = ' · '.join(next(c['label'] for c in q['choices'] if c.get('recommended')) for q in qs)
                else:
                    cs = json.loads(card[card.index('--choices') + 1])
                    text = next(c['label'] for c in cs if c.get('recommended'))
                given = {'answer': text}
            answer = {'id': last['id'], 'title': last['question'], 'answer': given['answer'], 'by': given.get('by', 'you'),
                      'worker': 'grill', 'panelId': 'tab-1', 'answeredAt': last['at'].replace('.000Z', '.500Z')}
            print(json.dumps({'ok': True, 'items': [{'id': last['id'], 'panelId': 'tab-1', 'kind': 'report',
                              'report': {'state': 'blocked', 'question': last['question'], 'reportedAt': last['at']}}], 'answers': [answer]}))
    else:
        sys.exit(f'fake runpane: {args}')
    json.dump(state, open(state_path, 'w'))
""")


R = ''  # the recommended answer is tagged, its label a plain suggestion (owner, 2026-11-26: no "Do what is recommended")


def label(n, c, recommended=0):
    """A question's answer: a plain suggestion; the recommended one carries the tag (pane/choices.py)."""
    return f'{R if c == recommended else ""}Q{n} option {c}'


def question(n, recommended=0, choices=3):
    return {
        'id': f'q{n}',
        'title': f'Question {n}?',
        'choices': [
            {'label': label(n, c, recommended), 'detail': f'what {c} does', 'recommended': c == recommended} for c in range(choices)
        ],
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

    def post(self, rnd, replies, inbox=(), session=False, no_session=False):
        (self.scratch / 'round.json').write_text(json.dumps(rnd))
        state = {'calls': [], 'replies': list(replies), 'inbox': list(inbox), 'reports': [], 'no_session': no_session}
        self.state_path.write_text(json.dumps(state))
        env = {k: v for k, v in os.environ.items() if k not in PANE_TAB}
        env.update({'FAKE_STATE': str(self.state_path), 'PANE_RUNPANE_BIN': str(self.bin / 'runpane'), 'SF_CARDS_POLL': '0',
                    'PANE_SCRATCH_DIR': str(self.scratch), 'PANE_WORKSPACE_PATH': str(self.root)})  # fmt: skip
        if session:
            env['PANE_SESSION_DIR'] = str(self.root / 'session')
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

    def test_a_question_may_offer_up_to_five_answers(self):
        done = self.post(round_file(questions=[question(1, choices=5)]), ['pick'])
        self.assertEqual(done.returncode, 0, done.stderr)
        (card,) = self.cards()
        self.assertEqual(len(json.loads(self.arg(card, '--choices'))), 5)

    def test_a_single_question_is_one_card_with_choices(self):
        done = self.post(round_file(questions=[question(1, recommended=1, choices=3)]), ['pick'])
        self.assertEqual(done.returncode, 0, done.stderr)
        (card,) = self.cards()
        self.assertIsNone(self.arg(card, '--questions'))
        self.assertEqual([c['label'] for c in json.loads(self.arg(card, '--choices'))], ['Q1 option 0', R + 'Q1 option 1', 'Q1 option 2'])
        self.assertEqual(self.arg(card, '--title'), 'Grill round 1, card 1/1: Question 1?')
        self.assertEqual(
            self.answers()['answers'], [{'id': 'q1', 'title': 'Question 1?', 'answer': R + 'Q1 option 1', 'recommended': True}]
        )

    def test_answers_and_notes_are_written_back_under_the_round(self):
        rnd = round_file(questions=[question(n) for n in range(1, 4)])
        reply = {'answer': 'Q1 option 1', 'answers': ['Q1 option 1', R + 'Q2 option 0', R + 'Q3 option 0'], 'note': 'Q1: only for brands'}
        done = self.post(rnd, [reply])
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = self.answers()
        self.assertEqual(answers['round'], 1)
        self.assertEqual([a['answer'] for a in answers['answers']], ['Q1 option 1', R + 'Q2 option 0', R + 'Q3 option 0'])
        self.assertEqual([a['recommended'] for a in answers['answers']], [False, True, True])
        self.assertEqual(answers['notes'], ['Q1: only for brands'])
        grill = (self.scratch / 'grill.md').read_text()
        self.assertTrue(grill.startswith('# Grill\n\n## Round 1\n\n1. Question 1?'))
        self.assertIn('### Round 1 answers', grill)
        self.assertIn('- q1 Question 1?: Q1 option 1', grill)
        self.assertIn(f'- q2 Question 2?: {R}Q2 option 0 (recommended)', grill)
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

    def test_notify_unavailable_ends_the_step_with_no_typed_round(self):
        done = self.post(round_file(questions=[question(1), question(2)]), [{'unavailable': True, 'next': 'Notify is off'}])
        self.assertEqual(done.returncode, 1)
        self.assertIn('did not reach you', done.stderr)
        self.assertFalse((self.scratch / 'answers-1.json').exists())
        grill = (self.scratch / 'grill.md').read_text()
        self.assertNotIn('typed', grill.lower())
        self.assertIn('### Round 1 not answered', grill)
        self.assertIn(f'Still open: q1 Question 1? (recommended: {R}Q1 option 0)', grill)

    def test_answers_given_before_the_cards_stopped_are_kept_and_posting_again_asks_only_the_rest(self):
        rnd = round_file(questions=[question(n) for n in range(1, 6)])
        done = self.post(
            rnd, [{'answer': 'Q1 option 1', 'answers': ['Q1 option 1', R + 'Q2 option 0', R + 'Q3 option 0'], 'note': 'keep q1'}]
        )
        self.assertEqual(done.returncode, 1)
        answers = self.answers()
        self.assertEqual([a['id'] for a in answers['answers']], ['q1', 'q2', 'q3'])
        self.assertEqual(answers['unanswered'], ['q4', 'q5'])
        self.assertNotIn('confirmed', answers)
        grill = (self.scratch / 'grill.md').read_text()
        self.assertIn('- q1 Question 1?: Q1 option 1', grill)
        self.assertIn('- Note: keep q1', grill)
        self.assertIn('q4, q5', grill)
        again = self.post(rnd, ['pick'])
        self.assertEqual(again.returncode, 0, again.stderr)
        (card,) = self.cards()
        self.assertEqual([q['title'] for q in json.loads(self.arg(card, '--questions'))], ['Question 4?', 'Question 5?'])
        answers = self.answers()
        self.assertEqual([a['id'] for a in answers['answers']], ['q1', 'q2', 'q3', 'q4', 'q5'])
        self.assertNotIn('unanswered', answers)
        self.assertEqual(answers['notes'], ['keep q1'])

    # In a Pane Session only the orchestrator asks the person: the round goes to it, never as an empty card.

    def reports(self):
        return self.calls('report')

    def test_in_a_session_the_round_goes_to_the_orchestrator_with_every_question_and_its_recommended_answer_on_the_card(self):
        rnd = round_file(questions=[question(n, recommended=1, choices=3) for n in range(1, 4)])
        done = self.post(rnd, [], inbox=['wait', 'pick'], session=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls(), [], 'no notify card from a Session worker')
        (report,) = self.reports()
        self.assertEqual(self.arg(report, '--state'), 'blocked')
        self.assertEqual(self.arg(report, '--question'), 'Grill round 1, card 1/1: Question 1?')
        shown = json.loads(self.arg(report, '--questions'))
        self.assertEqual([q['title'] for q in shown], ['Question 1?', 'Question 2?', 'Question 3?'])
        for q in shown:
            best = [c for c in q['choices'] if c.get('recommended')]
            self.assertEqual(len(best), 1)
            self.assertEqual(best[0]['detail'], 'what 1 does')
            self.assertEqual(len(q['choices']), 3)
        status = json.loads(Path(self.arg(report, '--summary-file')).read_text())['needs_you']
        page = str(self.scratch / 'round-1.html')
        self.assertEqual(status['summary'], page)
        self.assertEqual(status['files'], [page])
        self.assertIn('the recommended one is marked', status['why'])
        self.assertIn('Autopilot', status['why'])
        self.assertEqual([a['answer'] for a in self.answers()['answers']], [R + 'Q1 option 1', R + 'Q2 option 1', R + 'Q3 option 1'])

    def test_in_a_session_one_question_goes_with_its_choices(self):
        done = self.post(round_file(questions=[question(1)]), [], inbox=['pick'], session=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        (report,) = self.reports()
        self.assertIsNone(self.arg(report, '--questions'))
        self.assertEqual([c['label'] for c in json.loads(self.arg(report, '--choices'))], [R + 'Q1 option 0', 'Q1 option 1', 'Q1 option 2'])
        self.assertEqual(self.answers()['answers'][0]['answer'], R + 'Q1 option 0')

    def test_an_answer_by_autopilot_or_the_orchestrator_is_not_taken_and_the_card_is_asked_again(self):
        inbox = [
            {'answer': 'Q1 option 1 · Q2 option 1', 'by': 'autopilot'},
            {'answer': 'Q1 option 1 · Q2 option 1', 'by': 'orchestrator'},
            'pick',
        ]
        done = self.post(round_file(questions=[question(1), question(2)]), [], inbox=inbox, session=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.reports()), 3)
        self.assertIn('not by you', done.stdout)
        self.assertEqual([a['answer'] for a in self.answers()['answers']], [R + 'Q1 option 0', R + 'Q2 option 0'])

    def test_a_card_never_answered_by_the_owner_stops_the_step(self):
        inbox = [{'answer': 'Q1 option 1 · Q2 option 1', 'by': 'autopilot'}] * 3
        done = self.post(round_file(questions=[question(1), question(2)]), [], inbox=inbox, session=True)
        self.assertEqual(done.returncode, 1)
        self.assertFalse((self.scratch / 'answers-1.json').exists())
        self.assertIn('Round 1 not answered', (self.scratch / 'grill.md').read_text())

    def test_the_owners_note_and_typed_reply_come_back_from_the_inbox(self):
        inbox = [{'answer': f'Q1 option 1 · {R}Q2 option 0 — "only for brands"'}]
        done = self.post(round_file(questions=[question(1), question(2)]), [], inbox=inbox, session=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = self.answers()
        self.assertEqual([a['answer'] for a in answers['answers']], ['Q1 option 1', R + 'Q2 option 0'])
        self.assertEqual(answers['notes'], ['only for brands'])
        done = self.post(
            round_file(n=2, questions=[question(1), question(2)]), [], inbox=[{'answer': 'what does option 1 cost?'}], session=True
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = self.answers(2)
        self.assertEqual([a['answer'] for a in answers['answers']], ['', ''])
        self.assertEqual(answers['notes'], ['what does option 1 cost?'])

    def test_a_card_closed_with_no_answer_stops_the_step(self):
        done = self.post(round_file(questions=[question(1), question(2)]), [], inbox=['wait', {'closed': True}], session=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn('closed without an answer', done.stderr)

    def test_the_confirm_card_goes_to_the_orchestrator_too(self):
        done = self.post(round_file(n=3), [], inbox=['pick'], session=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        (report,) = self.reports()
        self.assertEqual(
            [c['label'] for c in json.loads(self.arg(report, '--choices'))],
            ['Write the spec from this shared understanding', 'Change something', 'Grill one more round'],
        )
        self.assertTrue(self.answers(3)['confirmed'])

    def test_a_pane_session_refusing_a_notify_card_hands_the_round_to_the_orchestrator(self):
        why = 'Not shown to the person: in a Pane Session, only the orchestrator asks the person.'
        nxt = 'Ask the orchestrator instead: run runpane report --state blocked --question "<your question>"'
        done = self.post(round_file(questions=[question(1), question(2)]), [{'unavailable': why, 'next': nxt}], inbox=['pick'])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.reports()), 1)
        self.assertEqual(len(self.answers()['answers']), 2)

    def test_a_tab_in_no_session_asks_once_by_its_blocked_report_and_never_by_notify(self):
        done = self.post(round_file(questions=[question(1), question(2)]), ['pick'], session=True, no_session=True)
        self.assertEqual(done.returncode, 1, 'the step stops; Autopilot relays the report and the answer comes to the tab')
        self.assertEqual(self.cards(), [], 'a bare worker never calls notify')
        self.assertEqual(len(self.reports()), 1, 'one report: the one way a bare worker asks')
        self.assertIn('Autopilot relays it', done.stderr + done.stdout)

    def test_the_profile_has_no_typed_grilling_round_and_says_only_the_owner_answers(self):
        text = (ROOT / 'pane' / 'profiles' / 'sf-matt-pocock.profile.yaml').read_text()
        self.assertNotIn('answer-round', text)
        # An answered round goes back to the griller through the loop guard (pane/steps/loop-guard), which never asks anyone.
        self.assertRegex(text, r'outcomes: \{ answered: grill-again, unavailable: post-again \}')
        self.assertRegex(text, r'outcomes: \{ next round: grill, limit reached: end \}')
        self.assertRegex(
            text,
            r'post-again:\n    ask: .*\n    choices: \{ \"Post the round again\": post-round, Write the spec from what is settled: spec, End: end \}',
        )
        self.assertIn('never let the orchestrator or Autopilot answer one', text)

    def test_a_question_breaking_the_answer_rule_goes_back_to_the_griller_before_any_card(self):
        bad = question(1)
        bad['choices'][1]['recommended'] = True
        done = self.post(round_file(questions=[bad, question(2)]), ['pick'])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.cards(), [])
        self.assertFalse((self.scratch / 'answers-1.json').exists())
        grill = (self.scratch / 'grill.md').read_text()
        self.assertIn('### Round 1 not posted', grill)
        self.assertIn('"q1": exactly one answer is recommended', grill)
        self.assertIn('not 2', grill)

    def test_a_card_pane_refuses_goes_back_to_the_griller_not_answered(self):
        refused = {'ok': False, 'error': {'code': 'ERR_NOTIFY_CHOICES', 'message': 'at most 9 choices'}}
        done = self.post(round_file(questions=[question(1)]), [refused])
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
            {'round': 1, 'questions': [question(1, choices=2)]},
            {'round': 1, 'questions': [question(1, choices=6)]},
            {
                'round': 1,
                'questions': [
                    dict(
                        question(1),
                        choices=[dict(c, label=f'Do what is recommended: option {k}') for k, c in enumerate(question(1)['choices'])],
                    )
                ],
            },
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
        env = {**{k: v for k, v in os.environ.items() if k not in PANE_TAB}, 'FAKE_STATE': str(self.state_path), 'PANE_RUNPANE_BIN': str(self.bin / 'runpane'),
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
        self.assertEqual(labels, ['Write the spec from this shared understanding', 'Change something', 'Grill one more round'])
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
