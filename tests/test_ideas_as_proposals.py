"""New ideas become a proposal page the person approves; no Session starts without that approval (owner, 2026-11-26).

1. An idea produces the page and its card, and no Session, Pane or run: sf-matt-pocock's planned batch (batch-grill-me, to-tickets,
   wayfinder) and "just do it" both stop at `matt-batch propose`, which opens proposal.html and asks ONE card.
2. Approval starts exactly the approved workstreams: start all, or pick some (Start / Later / Drop each); send back starts nothing.
3. The guard refuses without a recorded approval id: pane/workers.py (every step's launch) and loop/scripts/harness.py (the loop's),
   before Pane is asked; and each launcher that acts on a card (the research hand-off, the audit's grill, the next round of
   changes) starts only on the person's own answer.

runpane and gh are the fakes of tests/test_matt_batch.py: they log what they were asked and answer as the person would.
"""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
sys.path.insert(0, str(ROOT / 'tests'))
import proposals
import review_card
import test_matt_batch
import workers

ROUTE = ROOT / 'pane' / 'steps' / 'matt-route'


def member(ref, title, depends=(), size='M'):
    return {
        'ref': ref, 'kind': 'build', 'note': '', 'title': title, 'what': f'{title}, built test-first.', 'size': size,
        'repos': ['ThangVuNguyenViet/hackathon'], 'depends': list(depends),
        'why': [{'quote': f'I want {title.lower()}', 'source': 'grill round 2 answer q3', 'at': '2026-11-26 09:12'}],
    }  # fmt: skip


PLAN = {
    'map': 'o/r#401',
    'members': [member('o/r#402', 'Order export'), member('o/r#403', 'Refund flow', ['o/r#402']), member('o/r#404', 'Audit log', size='S')],
    'left_out': [{'idea': 'Dark mode', 'why': 'you parked it in round 1'}],
}


class Flow(test_matt_batch.MattBatch):
    """The sf-matt-pocock steps from a planned batch to its runs, against the fake runpane."""

    def propose(self, picks=None, session=True, plan=PLAN):
        self.add_run('entry', 'Build the map in #401')
        state = self.state()
        if picks is not None:
            state['picks'] = picks
        self.save(state)
        return self.step('propose', 'entry', session=session, batch=plan)

    def scratch(self):
        return self.root / 'scratch-entry'

    def launched_refs(self):
        return [entry['prompt'].split(':')[0] for entry in self.state()['launched']]

    def test_an_idea_produces_the_page_and_its_card_and_no_session(self):
        done = self.propose(picks=['Send it back with my note — "split the refund flow"'])
        self.assertEqual(done.returncode, 0, done.stderr)
        state = self.state()
        page = self.scratch() / 'proposal.html'
        self.assertEqual(state['pages'], [str(page)], 'the page opens beside the run')
        text = page.read_text()
        for ws in PLAN['members']:
            self.assertIn(ws['title'], text)
            self.assertIn(ws['why'][0]['quote'], text)
        for shown in ('grill round 2 answer q3', '2026-11-26 09:12', 'Size M', 'ThangVuNguyenViet/hackathon', 'Dark mode'):
            self.assertIn(shown, text)
        self.assertIn('o/r#402 Order export', text, 'a dependency is named with its title')
        (card,) = state['reports']
        self.assertEqual(card[card.index('--question') + 1], 'Start these workstreams?')
        labels = [c['label'] for c in json.loads(card[card.index('--choices') + 1])]
        self.assertEqual(labels, ['Start all 3 workstreams', 'Pick which to start', 'Send it back with my note'])
        self.assertEqual(state['launched'], [], 'no Session, Pane or run from an idea')
        self.assertFalse((self.scratch() / 'approval.json').exists())
        self.assertIn('split the refund flow', (self.scratch() / proposals.FEEDBACK).read_text())
        self.assertNotEqual(self.step('is-approved', 'entry').returncode, 0, 'sent back: the profile returns to the planner')
        self.assertNotEqual(self.step('launch', 'entry').returncode, 0, 'and launch refuses with no approval')
        self.assertEqual(self.state()['launched'], [])

    def test_start_all_starts_every_workstream(self):
        self.assertEqual(self.propose().returncode, 0)
        self.assertEqual(self.step('is-approved', 'entry').returncode, 0)
        self.completing([('o/r#402', 10, 'a' * 40), ('o/r#403', 11, 'b' * 40), ('o/r#404', 12, 'c' * 40)])
        done = self.step('launch', 'entry')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(self.launched_refs()), ['o/r#402', 'o/r#403', 'o/r#404'])
        approval = json.loads((self.scratch() / 'approval.json').read_text())['id']
        self.assertEqual(self.batch()['approval'], approval)

    def test_picking_some_starts_exactly_the_approved_ones(self):
        picks = ['Pick which to start', 'Start · Later · Drop']
        self.assertEqual(self.propose(picks=picks).returncode, 0)
        cards = self.state()['reports']
        self.assertEqual(len(cards), 2, 'the card, then one Start/Later/Drop question per workstream')
        questions = json.loads(cards[1][cards[1].index('--questions') + 1])
        self.assertEqual([q['title'] for q in questions], ['o/r#402: Order export', 'o/r#403: Refund flow', 'o/r#404: Audit log'])
        self.assertEqual([c['label'] for c in questions[0]['choices']], ['Start', 'Later', 'Drop'])
        self.completing([('o/r#402', 10, 'a' * 40)])
        done = self.step('launch', 'entry')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.launched_refs(), ['o/r#402'], 'Later and Drop start nothing')
        self.assertEqual(self.batch()['not_started'], {'o/r#403': 'later', 'o/r#404': 'drop'})
        self.assertIn('o/r#404 | not started: you marked it drop', (self.scratch() / 'remains.md').read_text())

    def test_a_plan_changed_after_approval_is_not_approved(self):
        self.assertEqual(self.propose().returncode, 0)
        changed = {**PLAN, 'members': PLAN['members'] + [member('o/r#405', 'Extra')]}
        (self.scratch() / 'batch.json').write_text(json.dumps(changed))
        done = self.step('launch', 'entry')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('changed after it was approved', done.stderr)
        self.assertEqual(self.state()['launched'], [])

    def test_a_plan_without_the_persons_words_goes_back_to_the_planner_with_no_card(self):
        bare = {'members': [{'ref': 'o/r#402', 'kind': 'build', 'note': ''}]}
        done = self.propose(plan=bare)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn('reports', self.state())
        feedback = (self.scratch() / proposals.FEEDBACK).read_text()
        self.assertIn("why quotes the person's words", feedback)
        self.assertNotEqual(self.step('is-approved', 'entry').returncode, 0)

    def test_the_typed_card_approves_only_on_your_recommended_answer(self):
        self.add_run('entry', 'Build #402', history=[{'step': 'propose-typed', 'answer': 'Start nothing now', 'by': 'you'}])
        self.step('propose', 'entry', batch=PLAN, session=True)  # writes batch.json; the card itself is answered below
        (self.scratch() / 'approval.json').unlink(missing_ok=True)
        self.assertNotEqual(self.step('approve-typed', 'entry').returncode, 0)
        state = self.state()
        state['runs'][-1]['history'] = [{'step': 'propose-typed', 'answer': 'Start all of them', 'by': 'autopilot'}]
        self.save(state)
        self.assertNotEqual(self.step('approve-typed', 'entry').returncode, 0, 'only your answer approves')
        state['runs'][-1]['history'][0]['by'] = 'you'
        self.save(state)
        self.assertEqual(self.step('approve-typed', 'entry').returncode, 0)
        self.assertEqual(self.step('is-approved', 'entry').returncode, 0)


for _name in dir(test_matt_batch.MattBatch):  # Flow borrows MattBatch's fakes and helpers, not its tests
    if _name.startswith('test_') and _name not in Flow.__dict__:
        setattr(Flow, _name, None)


class JustDoIt(unittest.TestCase):
    """ "just do it" skips the grill and the spec, never the approval: do-it writes a proposal of one, and launches nothing."""

    def test_do_it_proposes_the_request_and_launches_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'bin').mkdir()
            fake = root / 'bin' / 'runpane'
            fake.write_text(test_matt_batch.FAKE_RUNPANE)
            fake.chmod(0o755)
            run = {'id': 'abcd1234ef', 'paneId': 'p1', 'prompt': 'just do it: rename the Settings tab to Account', 'state': 'running',
                   'createdAt': '2026-11-26T09:00:00Z', 'history': [], 'updatedAt': '1'}  # fmt: skip
            (root / 'state.json').write_text(json.dumps({'runs': [run], 'launched': []}))
            env = {**os.environ, 'FAKE_STATE': str(root / 'state.json'), 'PANE_RUNPANE_BIN': str(fake), 'PANE_SESSION_ID': 'p1',
                   'PANE_SCRATCH_DIR': str(root / 'scratch'), 'PANE_WORKSPACE_PATH': str(root / 'hackathon')}  # fmt: skip
            done = subprocess.run([str(ROUTE), 'do-it'], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads((root / 'state.json').read_text())['launched'], [])
            plan = json.loads((root / 'scratch' / 'batch.json').read_text())
            proposal = {'workstreams': [{**m, 'id': m['ref']} for m in plan['members']]}
            self.assertEqual(proposals.problems(proposal), [], 'the request is a complete proposal of one')
            self.assertEqual(plan['members'][0]['why'][0]['quote'], 'just do it: rename the Settings tab to Account')


class Guard(unittest.TestCase):
    """The one guard: proposals.require, called by workers.launch before any runpane call."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = mock.patch.dict(os.environ, {'SF_APPROVALS_DIR': str(self.root / 'approvals'), 'FAKE_LOG': str(self.root / 'log')})
        env.start()
        self.addCleanup(env.stop)
        self.bin = self.root / 'runpane'
        self.bin.write_text(
            textwrap.dedent("""\
            #!/usr/bin/env python3
            import json, os, sys
            open(os.environ['FAKE_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')
            print(json.dumps({'ok': True, 'run': {'id': 'run-1', 'paneId': 'pane-1', 'sessionId': 's'}}))
        """)
        )
        self.bin.chmod(0o755)

    def calls(self):
        log = self.root / 'log'
        return log.read_text().splitlines() if log.exists() else []

    def launch(self, approval, workstream='o/r#402'):
        return workers.launch(str(self.bin), 'sf-matt-ticket', 'build it', approval=approval, workstream=workstream)

    def test_no_approval_id_is_refused_before_pane_is_asked(self):
        for missing in (None, '', 'yes', 'A-1'):
            with self.assertRaises(proposals.NotApproved) as refused:
                self.launch(missing)
            self.assertIn('no approval id', str(refused.exception))
        self.assertEqual(self.calls(), [])

    def test_an_unrecorded_id_is_refused(self):
        with self.assertRaises(proposals.NotApproved) as refused:
            self.launch('A-261126101010-abcdef')
        self.assertIn('is not recorded', str(refused.exception))
        self.assertEqual(self.calls(), [])

    def test_a_workstream_marked_later_or_dropped_or_not_named_is_refused(self):
        stub = {'workstreams': [{**member(r, r), 'id': r} for r in ('o/r#402', 'o/r#403')]}
        found = proposals.record(stub, {'o/r#402': 'later', 'o/r#403': 'drop'}, via='test', by='you')
        for stream, said in (('o/r#402', 'marks it later'), ('o/r#403', 'marks it drop'), ('o/r#999', 'does not name it')):
            with self.assertRaises(proposals.NotApproved) as refused:
                self.launch(found['id'], stream)
            self.assertIn(said, str(refused.exception))
        self.assertEqual(self.calls(), [])

    def test_an_approved_workstream_launches_and_is_marked_started(self):
        found = proposals.from_answer('o/r#402', 'Order export', 'start it', 'test', 'now', 'you', 'test')
        _, done = self.launch(found['id'])
        self.assertEqual(done.returncode, 0)
        self.assertEqual(json.loads(self.calls()[0])[:3], ['profiles', 'launch', 'sf-matt-ticket'])
        self.assertEqual(proposals.load(found['id'])['started'], {'o/r#402': 'run-1'})

    def test_only_the_persons_answer_is_an_approval(self):
        for by in ('autopilot', 'orchestrator', '', None):
            with self.assertRaises(proposals.NotApproved):
                proposals.from_answer('x', 'x', 'yes', 'card', 'now', by, 'test')

    def test_the_card_the_person_answered_is_the_approval_and_anything_else_is_not(self):
        folder = self.root / 'scratch'
        hand_off = review_card.card('review', ('proceed', 'hand it off'), [('again', 'Again', ''), ('done', 'Done', '')])
        review_card.write(folder, hand_off, '', 'orchestrator', answer={'answer': 'x'}, key='done')
        with self.assertRaises(proposals.NotApproved):
            proposals.from_card(folder, {}, 'h', 'Hand off', 'proceed', 'decide', 'card', 'Hand it off')
        review_card.handed(hand_off, folder, '')  # handed to the typed ask: the run's history must hold your answer
        typed = {'history': [{'step': 'decide', 'answer': 'Hand it off', 'by': 'you', 'at': 'now'}]}
        self.assertEqual(
            proposals.from_card(folder, typed, 'h', 'Hand off', 'proceed', 'decide', 'card', 'Hand it off')['verdicts'], {'h': 'start'}
        )
        review_card.write(folder, hand_off, '', 'notify', answer={'answer': 'x'}, key='proceed')
        self.assertEqual(proposals.from_card(folder, {}, 'h2', 'Hand off', 'proceed', 'decide', 'card', 'Hand it off')['by'], 'you')


class EveryLauncherIsGuarded(unittest.TestCase):
    """Every place software-factory starts a Session, Pane or run goes through the guard: no step calls runpane's launch, `sessions
    create`, `todos create` or `panes create` itself, and each launch passes an approval."""

    LAUNCHERS = ('matt-batch', 'sf-step', 'research-handoff', 'arch-report', 'matt-route', 'grill-cards', 'spec-cards')

    def test_no_step_creates_a_session_pane_run_or_todo_by_hand(self):
        banned = ("'profiles', 'launch'", "'sessions', 'create'", "'todos', 'create'", "'panes', 'create'", "'panels', 'create'")
        for name in self.LAUNCHERS:
            text = (ROOT / 'pane' / 'steps' / name).read_text()
            for call in banned:
                self.assertNotIn(call, text, f'{name} calls runpane {call} itself; go through pane/workers.py and its approval')

    def test_every_workers_launch_passes_an_approval(self):
        for name in self.LAUNCHERS:
            text = (ROOT / 'pane' / 'steps' / name).read_text()
            for call in text.split('workers.launch(')[1:]:
                self.assertIn('approval=', call.split(')')[0] + call[:400], f'{name}: a workers.launch without approval=')

    def test_the_loop_harness_requires_an_approval_before_it_launches(self):
        text = (ROOT / 'loop' / 'scripts' / 'harness.py').read_text()
        start = text[text.index('    def start(self') :]
        self.assertLess(start.index('proposals.require('), start.index('self.call('))

    def test_the_profile_proposes_before_it_launches(self):
        text = (ROOT / 'pane' / 'profiles' / 'sf-matt-pocock.profile.yaml').read_text()
        self.assertIn('outcomes: { batch ready: propose, none left: end }', text)
        self.assertRegex(text, r'do-it:\n    run: .*\n    title: .*\n    outcomes: \{ proposed: propose')
        self.assertRegex(text, r'is-approved:\n    run: .*\n    title: .*\n    outcomes: \{ "yes": launch, "no": plan-batch \}')
        self.assertEqual(review_card.profile_problems(ROOT / 'pane' / 'profiles' / 'sf-matt-pocock.profile.yaml'), [])


if __name__ == '__main__':
    unittest.main()
