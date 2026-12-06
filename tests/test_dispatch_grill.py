"""#517: the grill is a design session on a grill-with-ui page (ADR 0020, 0021, 0022). The dispatcher posts a one-line card once the
thread says its page is up, one approval covers the grill, the prototype and the spec, and the skills describe the same session."""

import json
import re
import unittest

from tests.test_dispatch_tracer import REPO, ROOT, Dispatch, issue
from dispatcher import askpage, cards, fmt, ledger

URL = 'http://localhost:4317/?t=abc'


def skill(path):
    return (ROOT / path).read_text()


class ResearchAndRealPrototype(unittest.TestCase):
    """#576: research is on the grill page, and the prototype is built as if real with the design skills."""

    def test_fixture_grill_page_has_a_research_panel_with_reference_screens(self):
        page = skill('tests/fixtures/grill/page.html')
        self.assertIn('id="research"', page)
        self.assertIn('<img', page)
        self.assertRegex(page, r'data-informs="q\d+"')
        self.assertRegex(page, r'data-research="[^"]+"')

    def test_browser_mode_shows_research_before_round_one(self):
        text = skill('skills/batch-grill-me/SKILL.md')
        for word in ('research panel', 'references.json', 'docs/research/', 'ui-research', 'cites'):
            self.assertIn(word, text)

    def test_visualize_names_the_design_skills_and_the_ui_gate(self):
        text = skill('skills/batch-grill-me/SKILL.md')
        for word in ('design-os', 'design-os-designer', 'impeccable', 'ui-ux-pro-max', 'frontend-design', 'taste-skill',
                     'cue-animations', 'shadcn-ui', 'ui gate', 'three-width', 'inside the real app'):
            self.assertIn(word, text)

    def test_workflow_and_managed_block_say_the_same(self):
        for path in ('sdlc/WORKFLOW.md', 'sdlc/merge-checks.json', 'AGENTS.md'):
            text = skill(path)
            self.assertIn('research panel', text, path)
            self.assertIn('ui gate', text, path)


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
        done = self.run_cli('grill-ready', f'{REPO}#7', '--url', URL, '--session', self.grill_session())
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
        self.run_cli('grill-ready', f'{REPO}#7', '--url', URL, '--session', self.grill_session())
        self.run_cli('tick')
        self.assertEqual(self.actions(self.run_cli('tick')), [])       # nothing changed: the change gate skips the task
        path = self.home / 'state' / 'fingerprints.json'
        data = json.loads(path.read_text())
        data['full_at'] = 0                                             # the full pass ticks it and still leaves the card alone
        path.write_text(json.dumps(data))
        self.assertNotIn('post-card', [a['action'] for a in self.actions(self.run_cli('tick'))])   # an unchanged card is not logged
        self.assertTrue(self.home.joinpath('outbox').exists())

    def test_grill_card_function_has_no_asks_even_without_a_page(self):
        task = ledger.parse_task(REPO, issue())
        self.assertEqual(cards.gate_card(task, 'grill')['asks'], [])


class GrillPage(Dispatch):
    def waiting(self):
        return [i['url'] for i in json.loads(askpage.waiting_file(self.home).read_text())['items']]

    def test_grill_ready_opens_the_page_lists_it_and_logs_the_gate_once(self):
        self.seed(issue())
        self.run_cli('tick')
        done = self.run_cli('grill-ready', f'{REPO}#7', '--url', URL, '--session', self.grill_session())
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_cli('tick')
        self.assertEqual([(a['action'], a.get('gate'), a.get('url')) for a in self.actions(done)], [('gate-open', 'grill', URL)])
        self.assertEqual(self.waiting(), [URL])
        self.assertFalse((self.home / 'outbox').exists())


class OneApproval(Dispatch):
    def test_approving_a_design_session_that_drew_a_prototype_records_the_prototype_approval_too(self):
        self.seed(issue())
        self.run_cli('tick')
        done = self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec', '--session', self.grill_session('screens', prototype=2))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.labels(), {'step:grill', 'ui', 'approved:grill', 'approved:prototype', 'on:brother-vm'})   # ui: written, never read

    def test_a_session_that_only_showed_todays_screens_is_not_ui_by_that(self):
        # paino#144, 6 Dec 2026: a research survey whose page showed today's app went to the prototype step
        self.seed(issue(title='Survey how piano apps draw the keyboard', body='Which apps draw a keyboard; sources linked.'))
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec', '--session', self.grill_session('screens'))
        self.assertNotIn('ui', self.labels())
        done = self.run_cli('tick')
        self.assertNotIn(('move', 'prototype'), [(a['action'], a.get('to')) for a in self.actions(done)], done.stderr)

    def test_a_ui_task_whose_session_drew_no_prototype_goes_through_the_prototype_step(self):
        self.seed(issue())
        self.run_cli('tick')
        db = self.db()
        db['classifier_answer'] = '{"ui": true, "why": "adds a button"}'
        (self.root / 'gh.json').write_text(json.dumps(db))
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec', '--session', self.grill_session('screens'))
        self.assertNotIn('approved:prototype', self.labels())
        done = self.run_cli('tick')
        self.assertEqual([(a['action'], a.get('to') or a.get('role')) for a in self.actions(done) if a['action'] != 'classify'][:2],
                         [('move', 'prototype'), ('resume-worker', 'prototype')], done.stderr)

    def test_a_ui_label_set_by_hand_changes_nothing(self):
        self.seed(issue(labels=['ui']))
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertNotIn('approved:prototype', self.labels())
        done = self.run_cli('tick')
        self.assertIn(('move', 'build'), [(a['action'], a.get('to')) for a in self.actions(done)], done.stderr)

    def test_the_next_tick_goes_straight_to_the_build(self):
        self.seed(issue())
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec', '--session', self.grill_session('screens', prototype=1))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['move', 'move', 'move', 'start-worker'], done.stderr)
        self.assertEqual(self.labels() & {'step:build'}, {'step:build'})
        self.assertEqual(self.started_names(), ['app-7-grill', 'app-7-build'])   # no prototype worker; the implementor starts (ADR 0024)
        path = self.home / 'state' / 'fingerprints.json'
        path.unlink()                                     # the next tick reads everything again
        again = self.run_cli('tick')
        self.assertNotIn('revert', [a['action'] for a in self.actions(again)], again.stdout)   # acceptance 5 Dec: it went back to the prototype
        self.assertIn('step:build', self.labels())

    def test_a_change_on_the_prototype_gate_voids_the_design_session_approval(self):
        from dispatcher import ledger, steps
        config = steps.load_config(self.config)
        approved = [{'body': 'Approved prototype by owner on 2026-12-05:\n\n> Approve spec'},
                    {'body': 'dispatch: prototype -> prototype-gate: prototype approved in the design session (ADR 0021)'}]
        self.assertEqual(ledger.answered_gates(approved, config), {'prototype'})
        back = approved + [{'body': 'dispatch: prototype-gate -> prototype: owner Change: bigger buttons'}]
        self.assertEqual(ledger.answered_gates(back, config), set())
        guard = approved + [{'body': 'dispatch: build -> prototype: build set without approval; back at the gate'}]
        self.assertEqual(ledger.answered_gates(guard, config), {'prototype'})

    def test_a_task_without_screens_records_only_the_grill_approval(self):
        self.seed(issue())
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertNotIn('approved:prototype', self.labels())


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
