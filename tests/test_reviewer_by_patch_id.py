"""Token retro 3: a reviewer agent runs once per patch-id. sf-matt-ticket's `seen` step sends the run to the reviewer agent (`new`) only when
the branch's change id (libexec/carry.py, `git patch-id --stable` of its diff over its merge base) has no stored review; `keep` stores the
reviewer's answer, graphs and drift list. A rebase onto a moved main with the same diff is `reused` and runs no agent; a changed diff runs
one. sf-ticket's `seen` and `asks` do the same for its code reviewer and the graphs ask. Real git repositories, a fake runpane."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MATT_TICKET = ROOT / 'pane' / 'steps' / 'matt-ticket'
ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    args = [a for a in sys.argv[1:] if a != '--json']
    if args[:2] == ['profiles', 'runs']:
        print(json.dumps({'runs': [{'id': 'r1', 'paneId': 'p1', 'state': 'running', 'harness': {}, 'prompt': 'o/r#1: build it',
                                    'history': json.load(open(os.environ['FAKE_HISTORY']))}]}))
    else:
        open(os.environ['FAKE_LOG'], 'a').write(json.dumps(args) + '\\n')
        flow = {'schema_version': 2, 'diagram_type': 'workflow', 'meta': {'title': 'a to b', 'output': 'graph.html'},
                'lanes': [{'id': 'l', 'label': 'Run'}], 'nodes': [{'id': 'a', 'lane': 'l', 'col': 0, 'type': 'backend', 'label': 'a'},
                {'id': 'b', 'lane': 'l', 'col': 1, 'type': 'backend', 'label': 'b'}], 'edges': [{'from': 'a', 'to': 'b'}]}
        print(json.dumps({'ok': True, 'answer': json.dumps({'graphs': json.dumps({'graphs': [{'type': 'workflow', 'title': 'a to b', 'candidate': flow}]})})}))
""")


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True, text=True, env={**os.environ, **ENV}).stdout


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo, self.scratch = self.root / 'repo', self.root / 'scratch'
        self.repo.mkdir()
        self.scratch.mkdir()
        fake = self.root / 'runpane'
        fake.write_text(FAKE_RUNPANE)
        fake.chmod(0o755)
        self.history, self.log = self.root / 'history.json', self.root / 'asks.log'
        self.history.write_text('[]')
        self.env = {**os.environ, **ENV, 'PANE_WORKSPACE_PATH': str(self.repo), 'PANE_SCRATCH_DIR': str(self.scratch),
                    'PANE_RUNPANE_BIN': str(fake), 'PANE_SESSION_ID': 'p1', 'SHIP_GATE_CACHE': str(self.root / 'cache'),
                    'FAKE_HISTORY': str(self.history), 'FAKE_LOG': str(self.log), 'SOFTWARE_FACTORY': str(ROOT)}  # fmt: skip
        self.write('ship.json', json.dumps({'steps': []}))
        self.write('a.py', ''.join(f'a{i} = {i}\n' for i in range(20)))
        self.write('b.py', 'b = 1\n')
        git(self.repo, 'init', '-q', '-b', 'main')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'base')
        git(self.repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        git(self.repo, 'checkout', '-qb', 'ticket')
        self.write('a.py', 'a0 = 100\n' + ''.join(f'a{i} = {i}\n' for i in range(1, 20)))
        git(self.repo, 'commit', '-qam', 'the ticket')

    def write(self, name, text):
        (self.repo / name).write_text(text)

    def step(self, name):
        return subprocess.run([str(MATT_TICKET), name], capture_output=True, text=True, env=self.env, cwd=self.repo, check=False)

    def reviewer_answered(self, took, summary, step='review'):
        history = json.loads(self.history.read_text())
        history.append({'step': step, 'took': took, 'by': 'agent', 'summary': summary, 'at': '2026-11-26T10:00:00Z'})
        self.history.write_text(json.dumps(history))

    def main_moves(self, name='b.py', text='b = 2\n'):
        """main gets a commit that leaves the branch's diff alone, and the branch is rebased onto it."""
        git(self.repo, 'checkout', '-q', 'main')
        self.write(name, text)
        git(self.repo, 'commit', '-qam', 'main moved')
        git(self.repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        git(self.repo, 'checkout', '-q', 'ticket')
        git(self.repo, 'rebase', '-q', 'main')

    def reviewed_once(self, took='approved', review='## Must-Fix\n\nNone.'):
        """The first round: no stored review, so the reviewer agent runs, and `keep` stores its answer with its graphs."""
        first = self.step('seen')
        self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
        (self.scratch / 'system.md').write_text('## Modules\n\n```mermaid\nflowchart TD\n  a --> b\n```\n')
        (self.scratch / 'drift.json').write_text(json.dumps({'items': []}))
        self.reviewer_answered(took, review)
        return self.step('keep')


class SamePatchIdRunsNoReviewer(Repo):
    def test_a_first_review_runs_the_agent_and_is_kept(self):
        kept = self.reviewed_once()
        self.assertEqual(kept.returncode, 0, kept.stdout + kept.stderr)
        self.assertIn('stored the review answer (approved)', kept.stdout)

    def test_a_rebase_with_the_same_diff_reuses_the_review_and_runs_no_agent(self):
        self.reviewed_once()
        head = git(self.repo, 'rev-parse', 'HEAD')
        self.main_moves()
        self.assertNotEqual(git(self.repo, 'rev-parse', 'HEAD'), head, 'the rebase made a new head')
        (self.scratch / 'system.md').unlink()
        again = self.step('seen')
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn('reused', again.stdout)
        self.assertIn('flowchart TD', (self.scratch / 'system.md').read_text(), 'the stored graphs are back for the page')
        self.assertEqual(json.loads((self.scratch / 'drift.json').read_text()), {'items': []})
        verdict = self.step('seen-verdict')
        self.assertEqual(verdict.returncode, 0, 'approved: on to the gate')

    def test_reused_findings_go_back_to_the_builder_without_an_agent(self):
        kept = self.reviewed_once('findings', '## Must-Fix\n\n- the timeout answers twice.')
        self.assertEqual(kept.returncode, 1)
        self.assertIn('the timeout answers twice', (self.scratch / 'sent-back.md').read_text())
        (self.scratch / 'sent-back.md').unlink()
        self.main_moves()
        self.assertEqual(self.step('seen').returncode, 0)
        verdict = self.step('seen-verdict')
        self.assertEqual(verdict.returncode, 1, 'findings: back to the build')
        self.assertIn('the timeout answers twice', (self.scratch / 'sent-back.md').read_text())

    def test_a_changed_diff_runs_the_agent(self):
        self.reviewed_once()
        self.write('a.py', 'a0 = 200\n' + ''.join(f'a{i} = {i}\n' for i in range(1, 20)))
        git(self.repo, 'commit', '-qam', 'the fix')
        again = self.step('seen')
        self.assertEqual(again.returncode, 1, again.stdout)
        self.assertIn('new', again.stdout)

    def test_uncommitted_work_runs_the_agent(self):
        self.reviewed_once()
        self.write('a.py', 'changed but not committed\n')
        self.assertEqual(self.step('seen').returncode, 1)

    def test_a_ui_reviewer_is_not_stood_in_for_by_a_plain_review(self):
        self.reviewed_once()
        self.write('ship.json', json.dumps({'steps': [], 'ui': {'globs': ['a.py']}}))
        git(self.repo, 'commit', '-qam', 'ui globs')
        git(self.repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD~1')
        # The diff changed too (ship.json), so this is new on two counts; the step check is in carry below.
        self.assertEqual(self.step('seen').returncode, 1)

    def test_the_cache_off_always_runs_the_agent(self):
        self.env['SHIP_GATE_CACHE'] = 'off'
        self.reviewed_once()
        self.main_moves()
        self.assertEqual(self.step('seen').returncode, 1)


class CarryReview(unittest.TestCase):
    def test_an_answer_from_another_reviewer_is_not_reused(self):
        import sys

        sys.path.insert(0, str(ROOT / 'libexec'))
        import carry

        with tempfile.TemporaryDirectory() as tmp:
            saved = os.environ.get('SHIP_GATE_CACHE')
            os.environ['SHIP_GATE_CACHE'] = tmp
            try:
                change = {'changeId': 'abc', 'mergeBase': 'm1', 'files': []}
                carry.keep_review(change, {'verdict': 'approved', 'review': 'ok', 'step': 'review'}, Path(tmp) / 'none')
                self.assertIsNotNone(carry.earlier_review(change, 'review'))
                self.assertIsNone(carry.earlier_review(change, 'review-ui'))
                self.assertIsNotNone(carry.earlier_review({**change, 'mergeBase': 'm2'}, 'review'), 'any merge base')
            finally:
                os.environ.pop('SHIP_GATE_CACHE') if saved is None else os.environ.update(SHIP_GATE_CACHE=saved)


def load_sf_step(env):
    os.environ.update(env)
    loader = importlib.machinery.SourceFileLoader('sf_step_patchid', str(ROOT / 'pane' / 'steps' / 'sf-step'))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('sf_step_patchid', loader))
    loader.exec_module(module)
    return module


class SfTicketSamePatchId(Repo):
    """sf-ticket: `seen` skips the code reviewer, and `asks` skips the graphs ask, on a change id already reviewed."""

    def setUp(self):
        super().setUp()
        saved, cwd = dict(os.environ), os.getcwd()
        self.addCleanup(lambda: (os.chdir(cwd), os.environ.clear(), os.environ.update(saved)))
        self.sf = load_sf_step({k: v for k, v in self.env.items() if k.startswith(('PANE_', 'SHIP_', 'FAKE_', 'SOFTWARE_'))})
        self.report = self.root / 'report'
        self.report.mkdir()

    def asks(self, state):
        state.update(report=str(self.report), repo='o/r', number=1)
        self.sf.asks(state)
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_first_round_runs_the_reviewer_and_the_graphs_ask_then_a_rebase_runs_neither(self):
        state = {}
        self.assertFalse(self.sf.seen(state), 'no stored review: the code reviewer runs')
        self.reviewer_answered('approved', '## Must-Fix\n\nNone.', step='code-review')
        self.assertEqual(len(self.asks(state)), 1, 'one graphs ask')
        self.main_moves()
        state = {}
        self.assertTrue(self.sf.seen(state), 'same patch-id: no code reviewer')
        self.history.write_text('[]')
        self.assertEqual(len(self.asks(state)), 1, 'still one: the graphs were reused')
        self.assertIn('a to b', (self.report / 'graphs.json').read_text())
        self.assertEqual(self.sf.code_review({'history': []}, state)['review'], '## Must-Fix\n\nNone.')

    def test_a_changed_diff_runs_the_reviewer_again(self):
        state = {}
        self.sf.seen(state)
        self.reviewer_answered('approved', 'ok', step='code-review')
        self.asks(state)
        self.write('a.py', 'a0 = 300\n')
        git(self.repo, 'commit', '-qam', 'more')
        self.assertFalse(self.sf.seen({}))


if __name__ == '__main__':
    unittest.main()
