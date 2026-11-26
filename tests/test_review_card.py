"""Every review artifact ends with a decision card (retro 2, pane/review_card.py): "Are these changes good?" ("Is this finding right?" for
an audit), 3 to 5 answers (pane/choices.py), exactly one tagged recommended. In a Session it goes through the
orchestrator (`runpane report --state blocked --choices`), else through `runpane notify`. A run whose final artifact has no card fails:
the step that acts on the answer refuses, and `review-card lint` refuses a profile whose artifact step skips its card. runpane is a
fake on PATH that answers from a script and logs calls."""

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
import review_card

CLI = ROOT / 'pane' / 'steps' / 'review-card'
ARCH = ROOT / 'pane' / 'steps' / 'arch-report'
HANDOFF = ROOT / 'pane' / 'steps' / 'research-handoff'
UI_CARD = ROOT / 'procedures' / 'ui-research' / 'scripts' / 'card.py'
PROFILES = sorted((ROOT / 'pane' / 'profiles').glob('*.profile.yaml'))

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    path = os.environ['FAKE_STATE']
    state = json.load(open(path))
    args = [a for a in sys.argv[1:] if a != '--json']
    state['calls'].append(args)

    def recommended(card):
        return next(c['label'] for c in json.loads(card[card.index('--choices') + 1]) if c.get('recommended'))

    if args[:1] == ['notify']:
        reply = state['replies'].pop(0) if state['replies'] else {'unavailable': True, 'next': 'Approvals off'}
        print(json.dumps({'answer': recommended(args)} if reply == 'pick' else reply))
    elif args[:1] == ['report']:
        state['asked'] = {'question': args[args.index('--question') + 1], 'at': '2026-11-26T10:00:00.000Z', 'card': args}
        print(json.dumps({'ok': True, 'panelId': 'tab-1', 'sessionIds': state.get('sessions', ['s-1']),
                          'report': {'state': 'blocked', 'question': state['asked']['question'], 'reportedAt': state['asked']['at']}}))
    elif args[:1] == ['inbox']:
        asked = state['asked']
        item = {'id': 'in-1', 'panelId': 'tab-1', 'report': {'state': 'blocked', 'question': asked['question'], 'reportedAt': asked['at']}}
        answer = {'id': 'in-1', 'panelId': 'tab-1', 'title': asked['question'], 'answer': recommended(asked['card']), 'by': 'you',
                  'answeredAt': '2026-11-26T10:00:01.000Z'}
        print(json.dumps({'ok': True, 'items': [item], 'answers': [answer]}))
    elif args[:2] == ['profiles', 'launch']:
        print(json.dumps({'ok': True, 'run': {'id': 'run-9'}}))
    elif args[:2] == ['profiles', 'runs']:
        print(json.dumps({'ok': True, 'runs': []}))
    else:
        print(json.dumps({'ok': True, 'todos': []}))
    json.dump(state, open(path, 'w'))
""")


def recommend(step='merge it'):
    return review_card.card('review', ('go', step), [('back', 'Send it back', ''), ('hold', 'Hold', '')])


class TheRule(unittest.TestCase):
    def test_a_card_has_three_answers_one_recommended_worded_do_what_is_recommended(self):
        card = recommend('merge #10 at head abc1234')
        self.assertEqual(card['title'], 'Are these changes good?')
        self.assertEqual([c['label'] for c in card['choices']], ['Merge #10 at head abc1234', 'Send it back', 'Hold'])
        self.assertEqual([c.get('recommended', False) for c in card['choices']], [True, False, False])
        audit = review_card.card('audit', ('a', 'Grill it'), [('b', 'Scan again', ''), ('c', 'Keep it', '')])
        self.assertEqual(audit['title'], 'Is this finding right?')
        self.assertEqual(audit['choices'][0]['label'], 'Grill it')

    def test_the_validator_refuses_every_other_shape(self):
        ok = [{'label': 'Merge', 'recommended': True}, {'label': 'B'}, {'label': 'C'}]
        self.assertEqual(review_card.three_answers_problem(ok), '')
        for bad, why in (
            (ok[:2], '3 to 5 answers'),
            (ok + [{'label': 'D'}, {'label': 'E'}, {'label': 'F'}], '3 to 5 answers'),
            ([{'label': 'Do what is recommended: merge', 'recommended': True}, ok[1], ok[2]], 'never "Do what is recommended"'),
            ([dict(ok[0], recommended=False), ok[1], ok[2]], 'not 0'),
            ([ok[0], dict(ok[1], recommended=True), ok[2]], 'not 2'),
            ([ok[0], ok[1], {'label': 'B'}], 'its own label'),
        ):
            self.assertIn(why, review_card.three_answers_problem(bad), bad)
        with self.assertRaises(review_card.BadCard):
            review_card.card('review', ('go', 'merge'), [('back', 'Send back', '')])
        with self.assertRaises(review_card.BadCard):
            review_card.card('summary', ('go', 'merge'), [('a', 'A', ''), ('b', 'B', '')])


class CardFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fake = self.root / 'runpane'
        self.fake.write_text(FAKE_RUNPANE)
        self.fake.chmod(0o755)
        self.state = self.root / 'state.json'
        self.artifact = self.root / 'report.html'
        self.artifact.write_text('<html>' + 'x' * 600 + '</html>')

    def env(self, session=False, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ('PANE_PANEL_ID', 'PANE_SESSION_DIR', 'PANE_ORCHESTRATION_SESSION_ID')}
        env.update({'PANE_RUNPANE_BIN': str(self.fake), 'FAKE_STATE': str(self.state), 'PANE_SCRATCH_DIR': str(self.root),
                    'PANE_WORKSPACE_PATH': str(self.root), 'SF_CARDS_POLL': '0'})  # fmt: skip
        if session:
            env['PANE_SESSION_DIR'] = str(self.root / 'session')
        env.update(extra)
        return env

    def run_cli(self, *args, replies=(), session=False):
        self.state.write_text(json.dumps({'calls': [], 'replies': list(replies)}))
        done = subprocess.run([str(CLI), *args], env=self.env(session), capture_output=True, text=True, check=False)
        return done, json.loads(self.state.read_text())['calls']

    ASK = ('ask', '--kind', 'review', '--recommend', 'go', 'merge it', '--other', 'back', 'Send it back', 'with a note',
           '--other', 'hold', 'Hold', 'stays open')  # fmt: skip


class Posting(CardFiles):
    def test_outside_a_session_the_card_is_a_notify_card_and_its_answer_is_recorded(self):
        done, calls = self.run_cli(*self.ASK, '--artifact', str(self.artifact), replies=['pick'])
        self.assertEqual(done.returncode, 0, done.stderr)
        (card,) = [c for c in calls if c[0] == 'notify']
        self.assertEqual(card[card.index('--title') + 1], 'Are these changes good?')
        self.assertEqual(len(json.loads(card[card.index('--choices') + 1])), 3)
        self.assertEqual(json.loads(card[card.index('--links') + 1])[0]['path'], str(self.artifact.resolve()))
        self.assertEqual(done.stdout.strip(), 'go')
        self.assertEqual(subprocess.run([str(CLI), 'is', 'go'], env=self.env(), check=False).returncode, 0)
        self.assertEqual(subprocess.run([str(CLI), 'require', '--artifact', str(self.artifact)], env=self.env(), check=False).returncode, 0)

    def test_in_a_session_the_orchestrator_posts_it_as_a_blocked_report_with_its_choices(self):
        done, calls = self.run_cli(*self.ASK, '--artifact', str(self.artifact), session=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse([c for c in calls if c[0] == 'notify'], 'only the orchestrator asks the person in a Session')
        (report,) = [c for c in calls if c[0] == 'report']
        self.assertEqual(report[report.index('--state') + 1], 'blocked')
        self.assertEqual(report[report.index('--question') + 1], 'Are these changes good?')
        choices = json.loads(report[report.index('--choices') + 1])
        self.assertEqual([c.get('recommended', False) for c in choices], [True, False, False])
        self.assertEqual(done.stdout.strip(), 'go')

    def test_a_card_that_breaks_the_rule_is_never_posted(self):
        done, calls = self.run_cli(
            'ask', '--kind', 'review', '--recommend', 'go', 'merge', '--other', 'b', 'B', '', '--artifact', str(self.artifact)
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn('3 to 5 answers', done.stderr)
        self.assertEqual(calls, [])

    def test_a_run_whose_final_artifact_has_no_card_fails(self):
        need = subprocess.run(
            [str(CLI), 'require', '--artifact', str(self.artifact)], env=self.env(), capture_output=True, text=True, check=False
        )
        self.assertEqual(need.returncode, 1)
        self.assertIn('no decision card', need.stderr)
        # A card about another artifact does not count for this one.
        self.run_cli(*self.ASK, '--artifact', str(self.root / 'other.html'), replies=['pick'])
        need = subprocess.run(
            [str(CLI), 'require', '--artifact', str(self.artifact)], env=self.env(), capture_output=True, text=True, check=False
        )
        self.assertIn('not the final artifact', need.stderr)

    def test_the_architecture_audit_ends_with_is_this_finding_right_and_grilling_needs_it(self):
        report = self.root / 'architecture-review.html'
        report.write_text(self.artifact.read_text())
        self.state.write_text(json.dumps({'calls': [], 'replies': []}))
        refused = subprocess.run([str(ARCH), 'grill'], env=self.env(), capture_output=True, text=True, check=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn('no decision card', refused.stdout)
        self.state.write_text(json.dumps({'calls': [], 'replies': ['pick']}))
        done = subprocess.run([str(ARCH), 'decide'], env=self.env(), capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        (card,) = [c for c in json.loads(self.state.read_text())['calls'] if c[0] == 'notify']
        self.assertEqual(card[card.index('--title') + 1], 'Is this finding right?')
        self.assertEqual(subprocess.run([str(ARCH), 'is', 'grill'], env=self.env(), check=False).returncode, 0)
        launched = subprocess.run([str(ARCH), 'grill'], env=self.env(), capture_output=True, text=True, check=False)
        self.assertEqual(launched.returncode, 0, launched.stdout)
        self.assertTrue(any(c[:3] == ['profiles', 'launch', 'sf-matt-pocock'] for c in json.loads(self.state.read_text())['calls']))

    def test_an_audit_card_that_reaches_nobody_is_handed_to_the_typed_ask(self):
        report = self.root / 'architecture-review.html'
        report.write_text(self.artifact.read_text())
        self.state.write_text(json.dumps({'calls': [], 'replies': [{'unavailable': True}]}))
        done = subprocess.run([str(ARCH), 'decide'], env=self.env(), capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(review_card.load(self.root)['via'], 'report')

    def test_the_research_handoff_refuses_a_research_page_with_no_card(self):
        (self.root / 'research-page.json').write_text(json.dumps({'html': str(self.artifact)}))
        self.state.write_text(json.dumps({'calls': [], 'replies': []}))
        done = subprocess.run([str(HANDOFF)], env=self.env(), capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 1)
        self.assertIn('no decision card', done.stderr)
        self.assertFalse([c for c in json.loads(self.state.read_text())['calls'] if c[:2] == ['profiles', 'launch']])

    def test_ui_research_ends_with_its_card(self):
        self.state.write_text(json.dumps({'calls': [], 'replies': ['pick']}))
        stdin = json.dumps({'state': {'page': str(self.artifact), 'shown': True}})
        done = subprocess.run([sys.executable, str(UI_CARD)], input=stdin, env=self.env(), capture_output=True, text=True,
                              cwd=UI_CARD.parent, check=False)  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {'decided': 'build'})
        self.assertEqual(review_card.require(self.root, self.artifact), '')
        skill = (ROOT / 'procedures' / 'ui-research' / 'SKILL.md').read_text()
        end = skill.split('  - name: end\n', 1)[1].split('anti_patterns', 1)[0]
        self.assertIn('name: decided', end, 'the procedure cannot end without the card')


class RepeatCard(CardFiles):
    """A PR's card that comes back after the person decided on an earlier head says what changed (token retro 4), from the decision
    stored when the earlier card was answered: the same patch-id is "only rebased", else the files and what the new commits say."""

    def setUp(self):
        super().setUp()
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.git('init', '-q', '-b', 'main')
        (self.repo / 'timeout.py').write_text('def wait():\n    return 1\n')
        (self.repo / 'export.py').write_text('def export():\n    pass\n')
        self.commit('start')
        self.git('checkout', '-q', '-b', 'feat')
        (self.repo / 'timeout.py').write_text('def wait():\n    return 2\n')
        self.commit('Wait longer')

    def git(self, *args):
        env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
        done = subprocess.run(['git', *args], cwd=self.repo, env=env, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, subject):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', subject)
        return self.git('rev-parse', 'HEAD')

    def ask(self, session=False):
        """The PR's card at the current head, the recommended answer picked; returns its subtitle (the why)."""
        head = self.git('rev-parse', 'HEAD')
        self.state.write_text(json.dumps({'calls': [], 'replies': ['pick']}))
        env = self.env(session, SF_DECISIONS_DIR=str(self.root / 'decisions'))
        args = [
            *self.ASK,
            '--artifact',
            str(self.artifact),
            '--why',
            '#7 Export CSV.',
            '--pr',
            '7',
            '--head',
            head,
            '--repo',
            str(self.repo),
        ]
        done = subprocess.run([str(CLI), *args], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = json.loads(self.state.read_text())['calls']
        if session:
            (report,) = [c for c in calls if c[0] == 'report']
            self.assertEqual((report[report.index('--pr') + 1], report[report.index('--head') + 1]), ('7', head))
            status = json.loads(Path(report[report.index('--summary-file') + 1]).read_text())
            return status['needs_you']['why']
        (card,) = [c for c in calls if c[0] == 'notify']
        return card[card.index('--context') + 1]

    def rebase_on_a_moved_main(self):
        self.git('checkout', '-q', 'main')
        (self.repo / 'readme.md').write_text('main moved\n')
        self.commit('Main moves on')
        self.git('checkout', '-q', 'feat')
        self.git('rebase', '-q', 'main')

    def test_the_first_card_says_nothing_about_an_earlier_one(self):
        self.assertEqual(self.ask(), '#7 Export CSV.')

    def test_a_rebase_with_the_same_patch_id_says_only_rebased(self):
        approved = self.git('rev-parse', 'HEAD')
        self.ask()
        self.rebase_on_a_moved_main()
        self.assertNotEqual(self.git('rev-parse', 'HEAD'), approved)
        why = self.ask(session=True)
        self.assertEqual(why, f'Same content as approved at {approved[:7]}, only rebased. #7 Export CSV.')

    def test_a_changed_pr_names_the_files_with_their_interdiff_and_what_the_commits_say(self):
        approved = self.git('rev-parse', 'HEAD')
        self.ask()
        self.rebase_on_a_moved_main()  # main's own readme.md is not the PR's change, so it is not named
        (self.repo / 'export.py').write_text('def export():\n    return "csv"\n')
        self.commit('Export writes CSV')
        why = self.ask()
        self.assertEqual(why, f'Changed since {approved[:7]}: export.py (+1 −1) (new in this PR); Export writes CSV. #7 Export CSV.')

    def test_an_edited_file_is_counted_by_its_interdiff_not_its_whole_diff(self):
        approved = self.git('rev-parse', 'HEAD')
        self.ask()
        (self.repo / 'timeout.py').write_text('def wait():\n    return 3\n')
        self.commit('Wait longer still')
        why = self.ask()
        self.assertTrue(why.startswith(f'Changed since {approved[:7]}: timeout.py (+1 −1); Wait longer still.'), why)

    def test_the_same_head_again_is_no_repeat(self):
        self.ask()
        self.assertEqual(self.ask(), '#7 Export CSV.')


class EveryProfile(unittest.TestCase):
    def test_every_step_that_opens_a_review_artifact_ends_in_its_card(self):
        done = subprocess.run([str(CLI), 'lint'], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        named = {path.name for path in PROFILES}
        for profile in ('sf-research', 'sf-improve-architecture', 'sf-matt-pocock', 'sf-matt-ticket', 'sf-ticket'):
            self.assertIn(f'{profile}.profile.yaml', named)

    def test_the_lint_fails_a_profile_whose_report_ends_without_its_card(self):
        # The past mistake: sf-improve-architecture opened its report and ended (open: opened -> end).
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / 'bad.profile.yaml'
            bad.write_text(
                textwrap.dedent("""\
                name: bad
                flow:
                  start: open
                  open:
                    run: '"x/pane/steps/arch-report" open'
                    outcomes: { opened: end, missing: end }
                """)
            )
            self.assertIn('which is not its decision card', review_card.profile_problems(bad)[0])
            bad.write_text(
                textwrap.dedent("""\
                name: bad
                flow:
                  page:
                    run: '"x/pane/steps/sf-step" page'
                    outcomes: { built: visual }
                  visual: { ask: "Visual review: merge?", choices: { Merge: ship, Request changes: changes } }
                """)
            )
            self.assertIn('starts "Are these changes good?"', review_card.profile_problems(bad)[0])
            bad.write_text(
                textwrap.dedent("""\
                name: bad
                flow:
                  page:
                    run: '"x/pane/steps/sf-step" page'
                    outcomes: { built: visual }
                  visual: { ask: "Are these changes good?", choices: { Merge: ship, Request changes: changes } }
                """)
            )
            self.assertIn('3 to 5 answers', review_card.profile_problems(bad)[0])

    def test_a_page_opened_gate_between_the_page_and_its_card_is_followed(self):
        # pane/page_opened.py: sf-matt-ticket checks the page was opened (matt-batch opened) before its card; the lint looks past it.
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'gate.profile.yaml'
            flow = """\
                name: gate
                flow:
                  ready:
                    run: '"x/pane/steps/matt-batch" done'
                    outcomes: { built: opened, failed: end }
                  opened:
                    run: '"x/pane/steps/matt-batch" opened'
                    outcomes: { open: NEXT, not opened: end }
                  decide:
                    run: '"x/pane/steps/matt-batch" decide'
                    outcomes: { decided: end, unavailable: end }
                """
            profile.write_text(textwrap.dedent(flow.replace('NEXT', 'decide')))
            self.assertEqual(review_card.profile_problems(profile), [])
            profile.write_text(textwrap.dedent(flow.replace('NEXT', 'end')))
            self.assertIn('which is not its decision card', review_card.profile_problems(profile)[0])


if __name__ == '__main__':
    unittest.main()
