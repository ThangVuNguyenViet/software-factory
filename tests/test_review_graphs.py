"""libexec/review_graphs.py (T-5, owner 2026-11-27: "the agent should look at the diff and choose the suitable chart, and anything Mermaid
must be drawn with archify"): the diff decides which archify chart types a review page needs (a new API call a sequence, a migration
an ERD, a new module an architecture, a state change a lifecycle and a /statechart check); the reviewer's answer is checked against
that list and archify's own schema; every graph is finalized by archify, and the statechart report goes on the page."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import review_graphs

FIXTURES = ROOT / 'tests' / 'fixtures' / 'graphs'
PR = {'number': 9, 'url': 'https://github.com/o/r/pull/9', 'title': 'Cards', 'ref': 'o/r#76', 'head': 'a' * 40,
      'review': '## Spec\n\n- None.', 'diff': ''}  # fmt: skip


def fixture(name):
    return (FIXTURES / name).read_text()


def types(diff):
    return [need['type'] for need in review_graphs.required(diff)]


class Required(unittest.TestCase):
    """The deterministic half of the choice: the kinds of change in the diff, and the chart each one needs."""

    def test_a_new_api_call_needs_a_sequence(self):
        self.assertEqual(types(fixture('api-call.diff')), ['sequence'])

    def test_a_migration_needs_an_erd(self):
        self.assertEqual(types(fixture('migration.diff')), ['erd'])

    def test_a_new_module_needs_an_architecture(self):
        self.assertEqual(types(fixture('new-module.diff')), ['architecture'])

    def test_a_state_change_needs_a_lifecycle_and_a_statechart_check(self):
        needs = review_graphs.required(fixture('state-change.diff'))
        self.assertEqual([n['type'] for n in needs], ['lifecycle'])
        self.assertTrue(needs[0]['statechart'])
        self.assertIn('loop/scripts/unblocker.py', needs[0]['files'])

    def test_a_change_with_nothing_behind_the_screens_needs_no_graph(self):
        self.assertEqual(types(fixture('docs-only.diff')), [])

    def test_each_need_says_why_in_words(self):
        for need in review_graphs.required(fixture('api-call.diff') + fixture('migration.diff')):
            self.assertTrue(need['why'])


SEQUENCE = {
    'schema_version': 1, 'diagram_type': 'sequence',
    'meta': {'title': 'A card is posted', 'output': 'graph.html', 'quality_profile': 'showcase'},
    'participants': [{'id': 'step', 'type': 'backend', 'label': 'Run step'}, {'id': 'pane', 'type': 'external', 'label': 'Pane'}],
    'messages': [{'id': 'post', 'from': 'step', 'to': 'pane', 'y': 170, 'label': 'post the card'},
                 {'id': 'id', 'from': 'pane', 'to': 'step', 'y': 210, 'label': 'card id', 'variant': 'return'}],
}  # fmt: skip
SPEC = """---- MODULE Ticket ----
VARIABLES status, answered
vars == <<status, answered>>
Init == status = "waiting" /\\ answered = FALSE
Answer == status = "waiting" /\\ answered' = TRUE /\\ UNCHANGED status
Park == status = "waiting" /\\ status' = "parked" /\\ UNCHANGED answered
Free == status = "waiting" /\\ status' = "workable" /\\ UNCHANGED answered
Done == status \\in {"parked", "workable"} /\\ UNCHANGED vars
Next == Answer \\/ Park \\/ Free \\/ Done
WorkableOnlyAnswered == status = "workable" => answered
====
"""
CFG = 'INIT Init\nNEXT Next\nINVARIANT WorkableOnlyAnswered\n'
VIEW = """export const state = (v) => (v.status === "waiting" ? (v.answered ? "Answered" : "Waiting on the person") : v.status === "parked" ? "Parked" : "Workable");
export const step = (a) => ({ Answer: "the person answers", Park: "no answer comes", Free: "the unblocker frees it", Done: null })[a] ?? a;
export const title = "A blocked ticket";
"""


class Problems(unittest.TestCase):
    """What is wrong with the reviewer's answer before anything is drawn: a needed type left out, a candidate that is not archify's
    schema, a state change with no statechart model."""

    def test_an_answer_that_covers_the_need_has_no_problems(self):
        answer = {'graphs': [{'type': 'sequence', 'title': 'Posting', 'candidate': SEQUENCE}]}
        self.assertEqual(review_graphs.problems(answer, review_graphs.required(fixture('api-call.diff')), command=None), [])

    def test_a_missing_type_is_named(self):
        found = review_graphs.problems({'graphs': []}, review_graphs.required(fixture('migration.diff')), command=None)
        self.assertTrue(any('erd' in p for p in found), found)

    def test_a_candidate_whose_type_differs_from_its_diagram_type_is_refused(self):
        wrong = dict(SEQUENCE, diagram_type='workflow')
        found = review_graphs.problems({'graphs': [{'type': 'sequence', 'candidate': wrong}]}, [], command=None)
        self.assertTrue(any('diagram_type' in p for p in found), found)

    def test_a_type_outside_archify_is_refused(self):
        found = review_graphs.problems({'graphs': [{'type': 'pie', 'candidate': {}}]}, [], command=None)
        self.assertTrue(any('pie' in p for p in found), found)

    def test_a_state_change_without_a_statechart_model_is_named(self):
        need = review_graphs.required(fixture('state-change.diff'))
        found = review_graphs.problems({'graphs': [{'type': 'lifecycle', 'candidate': {'diagram_type': 'lifecycle'}}]}, need, command=None)
        self.assertTrue(any('statechart' in p for p in found), found)

    def test_the_answer_may_come_as_text(self):
        self.assertEqual(review_graphs.parse(json.dumps({'graphs': [{'type': 'sequence'}]}))['graphs'][0]['type'], 'sequence')
        self.assertEqual(review_graphs.parse('Here it is: {"graphs": []} done'), {'graphs': []})
        self.assertEqual(review_graphs.parse('no json'), {'graphs': []})


@unittest.skipUnless(review_graphs.archify(), 'archify is not installed on this Mac')
class SchemaValidation(unittest.TestCase):
    def test_archify_validate_refuses_a_broken_candidate(self):
        broken = dict(SEQUENCE, participants=SEQUENCE['participants'][:1])
        found = review_graphs.problems({'graphs': [{'type': 'sequence', 'candidate': broken}]}, [])
        self.assertTrue(any('sequence' in p and 'archify' in p for p in found), found)

    def test_archify_validate_takes_a_good_one(self):
        self.assertEqual(review_graphs.problems({'graphs': [{'type': 'sequence', 'candidate': SEQUENCE}]}, []), [])


class StatechartChart(unittest.TestCase):
    """statechart's Mermaid chart becomes an archify lifecycle by code: the Legend and the title go, a state that breaks a rule is a
    failure state."""

    CHART = '---\ntitle: "A PR"\n---\nstateDiagram-v2\n  state "Legend" as legend {\n    lg0: Breaks R in some cases\n  }\n' \
            '  class lg0 mayBreak\n  s0: Open\n  s1: In review\n  s2: Merged\n  [*] --> s0\n  s0 --> s1: you push\n' \
            '  s1 --> s2: someone merges\n  classDef mayBreak fill:#fff\n  class s2 mayBreak\n  class s0 bugPath\n'  # fmt: skip

    def test_the_chart_becomes_a_lifecycle_with_the_broken_state_marked(self):
        found = review_graphs.statechart_lifecycle(self.CHART, 'A PR')
        self.assertEqual(found['diagram_type'], 'lifecycle')
        by_label = {s['label']: s for s in found['states']}
        self.assertNotIn('Breaks R in some cases', by_label)
        self.assertEqual(by_label['Merged']['type'], 'failure')
        self.assertIn('you push', [t.get('label') for t in found['transitions']])


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class Cli(unittest.TestCase):
    def test_required_prints_the_types_of_a_diff(self):
        import subprocess

        done = subprocess.run([sys.executable, str(ROOT / 'libexec' / 'review_graphs.py'), 'required', '--diff', str(FIXTURES / 'migration.diff')],
                              capture_output=True, text=True, check=False)  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([n['type'] for n in json.loads(done.stdout)], ['erd'])

    def test_check_exits_1_naming_what_is_missing(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'graphs.json').write_text('{"graphs": []}')
            done = subprocess.run([sys.executable, str(ROOT / 'libexec' / 'review_graphs.py'), 'check', '--diff', str(FIXTURES / 'migration.diff'),
                                   '--graphs', str(Path(tmp) / 'graphs.json')], capture_output=True, text=True, check=False)  # fmt: skip
        self.assertEqual(done.returncode, 1)
        self.assertIn('erd', done.stdout)


if __name__ == '__main__':
    unittest.main()
