"""A worker's recommended next work is a card, never a line in a report (owner, 2026-11-26, pane/next_work.py): one Approvals card,
"Next: <the work>", with 3 suggested answers, exactly one tagged recommended (pane/choices.py). Each title is posted once. A
Session worker hands it to the orchestrator, and anything else uses notify. The answer files the ticket it asks for. `next-work lint`
(a static ship.json step) fails a report or summary template with a next-steps section. runpane and gh are fakes that log calls."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
sys.path.insert(0, str(ROOT / 'tests'))
import next_work
import review_card
from test_review_card import FAKE_RUNPANE

CLI = ROOT / 'pane' / 'steps' / 'next-work'
PROFILES = ('sf-matt-pocock', 'sf-matt-ticket', 'sf-ticket')

FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    path = os.environ['FAKE_STATE']
    state = json.load(open(path))
    state.setdefault('gh', []).append(sys.argv[1:])
    json.dump(state, open(path, 'w'))
    print('https://github.com/o/r/issues/77')
""")


class TheCard(unittest.TestCase):
    def test_the_helper_builds_a_valid_three_answer_card(self):
        card = next_work.card('Cache the gate results per tree', 'The gate reruns on an unchanged tree.')
        self.assertEqual(card['title'], 'Next: Cache the gate results per tree')
        self.assertEqual(review_card.answers_problem(card['choices']), '')
        self.assertEqual(
            [c['label'] for c in card['choices']],
            ['File it as a ticket and start it now', 'Add it to the backlog', 'Drop it'],
        )
        self.assertEqual([c['key'] for c in card['choices']], ['ticket', 'backlog', 'drop'])
        own = next_work.card('X', 'why', [('later', 'Add it to the backlog', 'd'), ('now', 'Do it now', 'd'), ('no', 'Drop it', 'd')])
        self.assertEqual([c.get('recommended', False) for c in own['choices']], [True, False, False])
        self.assertFalse(any(c['label'].lower().startswith('do what is recommended') for c in card['choices']))

    def test_a_card_that_breaks_the_rule_is_refused(self):
        with self.assertRaises(review_card.BadCard):
            next_work.card('X', 'why', [('a', 'A', ''), ('b', 'B', '')])
        with self.assertRaises(review_card.BadCard):
            next_work.card('X', 'why', [('a', 'A', ''), ('b', 'B', ''), ('c', 'B', '')])
        with self.assertRaises(review_card.BadCard):
            next_work.card('  ', 'why')


class Posting(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, text in (('runpane', FAKE_RUNPANE), ('gh', FAKE_GH)):
            (self.root / name).write_text(text)
            (self.root / name).chmod(0o755)
        self.state = self.root / 'state.json'

    def env(self, session=False, bare=False):
        dropped = ('PANE_SESSION_DIR', 'PANE_PANEL_ID', 'PANE_ORCHESTRATION_SESSION_ID', 'SF_NEXT_WORK_LEDGER')
        env = {k: v for k, v in os.environ.items() if k not in dropped}
        env.update({'PANE_RUNPANE_BIN': str(self.root / 'runpane'), 'SF_GH_BIN': str(self.root / 'gh'), 'FAKE_STATE': str(self.state),
                    'PANE_SCRATCH_DIR': str(self.root / 'scratch'), 'PANE_DIR': str(self.root / 'pane'), 'SF_CARDS_POLL': '0'})  # fmt: skip
        if session:
            env['PANE_SESSION_DIR'] = str(self.root / 'session')
        if bare:
            env['PANE_PANEL_ID'] = 'tab-1'
        return env

    def propose(self, *args, replies=('pick',), session=False, bare=False):
        self.state.write_text(json.dumps({'calls': [], 'replies': list(replies)}))
        done = subprocess.run([str(CLI), 'propose', *args], env=self.env(session, bare), capture_output=True, text=True, check=False)
        return done, json.loads(self.state.read_text())

    IDEA = ('--title', 'Cache the gate results per tree', '--why', 'The gate reruns on an unchanged tree.', '--repo', 'o/r')

    def test_outside_a_session_it_is_one_notify_card_and_the_answer_files_the_ticket(self):
        done, state = self.propose(*self.IDEA)
        self.assertEqual(done.returncode, 0, done.stderr)
        (card,) = [c for c in state['calls'] if c[0] == 'notify']
        self.assertEqual(card[card.index('--title') + 1], 'Next: Cache the gate results per tree')
        choices = json.loads(card[card.index('--choices') + 1])
        self.assertEqual([c.get('recommended', False) for c in choices], [True, False, False])
        self.assertEqual(done.stdout.split('\n')[0], 'ticket')
        (issue,) = state['gh']
        self.assertEqual(issue[:2], ['issue', 'create'])
        self.assertEqual(issue[issue.index('--label') + 1], 'ready-for-agent')
        self.assertEqual(issue[issue.index('--title') + 1], 'Cache the gate results per tree')

    def test_in_a_session_the_orchestrator_posts_it_as_a_blocked_report(self):
        done, state = self.propose(*self.IDEA, session=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse([c for c in state['calls'] if c[0] == 'notify'], 'only the orchestrator asks the person in a Session')
        (report,) = [c for c in state['calls'] if c[0] == 'report']
        self.assertEqual(report[report.index('--state') + 1], 'blocked')
        self.assertEqual(report[report.index('--question') + 1], 'Next: Cache the gate results per tree')
        self.assertTrue((self.root / 'session' / 'next-work.json').is_file(), 'the ledger is the Session one')

    def test_in_a_bare_pane_the_blocked_report_is_the_card_and_it_is_not_posted_twice(self):
        done, state = self.propose(*self.IDEA, bare=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([c[0] for c in state['calls']], ['report'], 'one blocked report, no notify')
        self.assertIn('blocked report', done.stdout)
        done, state = self.propose(*self.IDEA, bare=True)
        self.assertEqual(done.stdout.strip(), 'already proposed: waiting for an answer')
        self.assertEqual(state['calls'], [])

    def test_a_duplicate_is_skipped(self):
        self.propose(*self.IDEA)
        again = ('--title', 'cache the gate results, per tree!', '--why', 'Said again by another worker.', '--repo', 'o/r')
        done, state = self.propose(*again)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), 'already proposed: ticket')
        self.assertEqual(state['calls'], [], 'a duplicate asks nothing')
        self.assertNotIn('gh', state, 'and files nothing')

    def test_drop_files_nothing_and_a_card_that_reached_nobody_can_be_posted_again(self):
        drop = ('--choice', 'drop', 'Drop it', 'not worth it', '--choice', 'ticket', 'File it', 'd', '--choice', 'backlog', 'Backlog', 'd')
        done, state = self.propose(*self.IDEA, *drop)
        self.assertEqual(done.stdout.strip(), 'drop')
        self.assertNotIn('gh', state)
        other = ('--title', 'Split the gate log', '--why', 'Hard to read.')
        done, _ = self.propose(*other, replies=[{'unavailable': True, 'next': 'Approvals off'}])
        self.assertEqual(done.returncode, 1)
        self.assertIn('reached nobody', done.stderr)
        done, state = self.propose(*other)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len([c for c in state['calls'] if c[0] == 'notify']), 1, 'posted again, since nobody saw it')


class TheLint(unittest.TestCase):
    def lint(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            for path, text in files.items():
                (Path(tmp) / path).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / path).write_text(text)
            return next_work.template_problems(tmp), subprocess.run([str(CLI), 'lint', tmp], capture_output=True, text=True, check=False)

    def test_the_lint_catches_a_report_template_with_a_next_steps_section(self):
        for heading in ('## Next steps', '### Recommended next', '## Follow-ups', '**Follow-up**', "## What's next", '<h2>Next steps</h2>'):
            found, done = self.lint({'procedures/ticket/assets/review.md': f'# The review\n\nWrite the findings.\n\n{heading}\n\n- one\n'})
            self.assertEqual(len(found), 1, heading)
            self.assertIn('procedures/ticket/assets/review.md:5', found[0])
            self.assertEqual(done.returncode, 1)
            self.assertIn('next-work propose', done.stdout)

    def test_the_lint_catches_a_prompt_or_page_code_that_asks_for_one(self):
        found, _ = self.lint({
            'pane/profiles/x.profile.yaml': 'flow:\n  build:\n    goal: "Build it. End your summary with a Next steps section."\n',
            'pane/steps/page': "#!/usr/bin/env python3\nbody = '<h1>PR</h1>\\n## Follow-up\\n' + items\n",
        })  # fmt: skip
        self.assertEqual(len(found), 2, found)

    def test_ordinary_words_pass(self):
        found, done = self.lint({
            'procedures/ticket/assets/build.md': 'Then stop: the next step runs the gate. Follow the method below.\n',
            'pane/steps/sf-step': '#!/usr/bin/env python3\nNOTE = "Never write it as a Next steps, Follow-up or Recommended next section"\n',
        })  # fmt: skip
        self.assertEqual(found, [])
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_this_repository_passes_and_ship_json_runs_the_lint(self):
        self.assertEqual(next_work.template_problems(ROOT), [])
        steps = json.loads((ROOT / 'ship.json').read_text())['steps']
        self.assertIn('pane/steps/next-work lint', [s['run'] for s in steps if s.get('static')])


class EveryWorkerIsTold(unittest.TestCase):
    def test_the_profiles_and_the_ticket_brief_tell_the_agent_to_post_the_card(self):
        for name in PROFILES:
            text = (ROOT / 'pane' / 'profiles' / f'{name}.profile.yaml').read_text()
            self.assertIn('pane/steps/next-work\\" propose', text, name)
        self.assertIn("'next-work'}\" propose", (ROOT / 'pane' / 'steps' / 'sf-step').read_text())
        self.assertIn('pane/steps/next-work', (ROOT / 'AGENTS.md').read_text())


if __name__ == '__main__':
    unittest.main()
