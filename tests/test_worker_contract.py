"""The worker contract (docs/agents/worker-contract.md): a brief software-factory writes ends with exactly one pointer to the doc instead
of repeating its rules, and no brief, template or profile prompt holds a no-op line such as "Read-only, change nothing"."""

import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import worker_contract

SKIP_PARTS = {'node_modules', 'evals', 'research', 'fixtures'}
TEMPLATES = [
    *sorted((ROOT / 'procedures').glob('*/assets/*.md')),
    *sorted((ROOT / 'skills').glob('*/assets/*.md')),
    *sorted((ROOT / 'loop' / 'assets').glob('*.md')),
    *sorted((ROOT / 'pane' / 'profiles').glob('*.yaml')),
    *sorted((ROOT / 'pane' / 'steps').iterdir()),
]


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


class Pointer(unittest.TestCase):
    def test_the_doc_covers_every_rule_the_session_footer_held(self):
        doc = worker_contract.DOC.read_text()
        for rule in ('Never commit on main', 'the person merges', 'pane/batch_page.py', 'runpane panels open', 'runpane report --state ready',
                     'Are these changes good?', 'Do what is recommended:', 'runpane report --state blocked', 'Never end silently',
                     'rebase on origin/main', 'Reuse'):  # fmt: skip
            self.assertIn(rule, doc)
        self.assertFalse(worker_contract.no_ops(doc))

    def test_a_brief_gets_exactly_one_pointer_last_even_when_it_already_had_some(self):
        text = worker_contract.with_pointer(worker_contract.with_pointer('Build #12.\n' + worker_contract.POINTER + '\nthen more'))
        self.assertEqual(worker_contract.pointers(text), 1)
        self.assertEqual(text.rstrip().splitlines()[-1], worker_contract.POINTER)
        self.assertIn('then more', text)


class GeneratedBriefs(unittest.TestCase):
    def assertBrief(self, text):
        self.assertEqual(worker_contract.pointers(text), 1, text)
        self.assertEqual(worker_contract.no_ops(text), [], text)

    def test_every_profile_launch_prompt(self):
        # workers.launch is the one way software-factory starts a worker (matt-batch, sf-step changes, research-handoff).
        import workers

        handoff = load('research_handoff', ROOT / 'pane' / 'steps' / 'research-handoff')
        for prompt in (
            'o/r#12: build it.\nBatch: b1\nMember: o/r#12',
            handoff.build_prompt({'research.md': '/tmp/r.md'}, run={'prompt': 'x'}),
        ):
            seen = []

            def call(binary, *args, timeout=120, seen=seen):
                seen.append(list(args))
                return {}, subprocess.CompletedProcess(args, 1, '', 'refused')

            with mock.patch.object(workers, 'call', call), mock.patch.object(workers.proposals, 'require', lambda *a: None):
                workers.launch('runpane', 'sf-matt-ticket', prompt, approval='a1', workstream='w1', session='s1')
            self.assertBrief(seen[0][seen[0].index('--prompt') + 1])

    def test_the_sf_ticket_step_briefs(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['PANE_SCRATCH_DIR'] = tmp
            try:
                step = load('sf_step', ROOT / 'pane' / 'steps' / 'sf-step')
            finally:
                del os.environ['PANE_SCRATCH_DIR']
            state = {'repo': 'o/r', 'number': 12, 'ticket': {'title': 'T', 'body': 'B'}, 'inflight': {}, 'method': 'tdd', 'summary': 's',
                     'diff': 'd', 'report': '/tmp/report'}  # fmt: skip
            assets = step.assets()
            step.brief('survey.md', step.render(assets['build'], state) + step.handoff(state) + step.PANE_NOTE)
            step.brief('review.md', step.render(assets['review'].split('## The method')[0], state) + step.handoff(state))
            step.brief('qa.md', 'Try the change end to end.' + step.handoff(state))
            for name in ('survey.md', 'review.md', 'qa.md'):
                self.assertBrief((Path(tmp) / name).read_text())
            for name in ('graphs', 'ui-review'):
                self.assertEqual(worker_contract.no_ops(step.render(assets[name], state)), [], name)

    def test_the_router_question(self):
        route = load('matt_route_contract', ROOT / 'pane' / 'steps' / 'matt-route')
        self.assertEqual(worker_contract.no_ops(route.judge_prompt('sf-matt-pocock', 'Build #3')), [])


class NoOpLines(unittest.TestCase):
    def test_no_template_or_profile_prompt_holds_a_no_op_line(self):
        found = {
            str(path.relative_to(ROOT)): worker_contract.no_ops(path.read_text())
            for path in TEMPLATES
            if path.is_file() and not SKIP_PARTS & set(path.parts) and path.suffix != '.pyc'
        }
        self.assertEqual({path: phrases for path, phrases in found.items() if phrases}, {})

    def test_the_check_catches_the_phrases_it_removes(self):
        for line in ('Read-only, change nothing.', 'Review it; change nothing.', 'You change nothing: your answer is the review.'):
            self.assertTrue(worker_contract.no_ops(line), line)

    def test_an_answer_on_the_persons_card_is_not_a_no_op(self):
        self.assertEqual(worker_contract.no_ops('"Keep the report; change nothing now": end'), [])


if __name__ == '__main__':
    unittest.main()
