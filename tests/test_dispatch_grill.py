"""#517: the grill is a design session on a grill-with-ui page (ADR 0020, 0021, 0022). The dispatcher posts a one-line card once the
thread says its page is up, one approval covers the grill, the prototype and the spec, and the skills describe the same session."""

import json
import re
import unittest

from tests.test_dispatch_tracer import REPO, ROOT, Dispatch, issue
from dispatcher import cards, fmt, workers, ledger

URL = 'http://localhost:4317/?t=abc'


def skill(path):
    return (ROOT / path).read_text()


class GrillCard(Dispatch):
    def card(self):
        return json.loads(next((self.home / 'outbox').glob('*.json')).read_text())

    def test_no_card_until_the_thread_says_its_page_is_up(self):
        self.seed(issue())
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['start-worker', 'wait'])
        self.assertEqual(list((self.home / 'outbox').glob('*.json')), [])

    def test_grill_ready_gives_one_line_and_the_link_and_no_questions(self):
        self.seed(issue())
        self.run_cli('tick')
        done = self.run_cli('grill-ready', f'{REPO}#7', '--url', URL)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['post-card'])
        card = self.card()
        self.assertEqual(card['context'].splitlines()[0], 'Grill ready: Add the export button')
        self.assertEqual(card['asks'], [])
        self.assertIn(URL, card['refs'])
        self.assertEqual(fmt.check_card(card), [])

    def test_the_card_is_not_rewritten_on_the_next_tick(self):
        self.seed(issue())
        self.run_cli('tick')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', URL)
        self.run_cli('tick')
        again = self.actions(self.run_cli('tick'))
        self.assertEqual(again[0]['written'], False)

    def test_grill_card_function_has_no_asks_even_without_a_page(self):
        task = ledger.parse_task(REPO, issue())
        self.assertEqual(cards.gate_card(task, 'grill')['asks'], [])


class OneApproval(Dispatch):
    def test_approving_a_ui_design_session_records_the_prototype_approval_too(self):
        self.seed(issue(labels=['ui']))
        self.run_cli('tick')
        done = self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.labels(), {'step:grill', 'ui', 'approved:grill', 'approved:prototype', 'on:brother-vm'})

    def test_the_next_tick_goes_straight_to_the_build(self):
        self.seed(issue(labels=['ui']))
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['move', 'move', 'move', 'resume-worker'], done.stderr)
        self.assertEqual(self.labels() & {'step:build'}, {'step:build'})
        self.assertEqual(len(self.starts()), 1)          # no prototype worker

    def test_a_task_without_screens_records_only_the_grill_approval(self):
        self.seed(issue())
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertNotIn('approved:prototype', self.labels())


class PrimaryBrief(unittest.TestCase):
    def test_the_brief_runs_the_design_session_on_a_grill_page(self):
        text = workers.PRIMARY_BRIEF
        for needle in ('grill-with-ui', 'wait mode', 'grill-ready', 'Approve spec', 'approve'):
            self.assertIn(needle, text)
        self.assertNotIn('each round is also a card', text)


class SkillsMatchTheSession(unittest.TestCase):
    def test_batch_grill_me_has_a_browser_mode_and_keeps_chat_unchanged(self):
        text = skill('skills/batch-grill-me/SKILL.md')
        for needle in ('grill-with-ui', 'wait mode', 'Visualize', 'Approve spec', 'Change', 'Hold', 'interfaces and seams',
                       'test plan', 'out of scope', '/to-tickets', 'Sonnet', 'Outside Orca'):
            self.assertIn(needle, text)
        self.assertIn('Ask the whole frontier in one round', text)      # the chat format is still there

    def test_batch_grill_me_no_longer_hands_off_to_to_spec(self):
        self.assertNotIn('read [`../to-spec/SKILL.md`]', skill('skills/batch-grill-me/SKILL.md'))

    def test_to_spec_is_marked_as_folded_into_the_design_session(self):
        self.assertIn('ADR 0022', skill('skills/to-spec/SKILL.md'))

    def test_the_workflow_steps_4_to_7_follow_the_design_session(self):
        text = skill('sdlc/WORKFLOW.md')
        steps = re.search(r'^4\. .*?^8\. ', text, re.S | re.M).group(0)
        for needle in ('grill-with-ui', 'Visualize', 'design doc', 'Approve spec'):
            self.assertIn(needle, steps)
        self.assertNotIn('`/to-spec`, which the same session starts', steps)


if __name__ == '__main__':
    unittest.main()
