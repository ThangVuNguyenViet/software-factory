"""Screens are decided by code (owner, 5 Dec 2026: "decided by code, not by a label"): ship.json ui.globs (or the default globs) against the
PR's real files and the design session; a UI PR without an approved prototype goes back to the prototype step; a UI PR's build needs a
recorded design check (design-os-designer evidence); the prototype step hands over a preview url."""

import json
import os
import unittest
from pathlib import Path

from tests.test_dispatch_tracer import REPO, Dispatch, issue, worker_block
from dispatcher import checks, ledger, ui

PRIMARY = 'ctx_abc123def456'


class Globs(unittest.TestCase):
    def test_default_globs_take_screens_and_leave_tests_and_code(self):
        files = ['lib/src/presentation/home_screen.dart', 'lib/src/data/repo.dart', 'web/src/App.tsx', 'web/src/App.test.tsx',
                 'test/widgets/home_test.dart', 'styles/site.css', 'server/main.py', 'lib/features/cart/widgets/badge.dart']
        self.assertEqual(ui.ui_files(files, ui.DEFAULT_GLOBS),
                         ['lib/src/presentation/home_screen.dart', 'web/src/App.tsx', 'styles/site.css', 'lib/features/cart/widgets/badge.dart'])

    def test_research_and_review_pages_are_not_screens(self):
        # the 5 Dec replay: paino#126, #128, #130, #139, #148 changed only docs/research or plans html
        files = ['docs/research/omr-verdict-2026-11-28.html', 'plans/reports/x/diagrams/journey.html', 'docs/reviews/pr-148.html',
                 'web/src/App.tsx']
        self.assertEqual(ui.ui_files(files, ui.DEFAULT_GLOBS), ['web/src/App.tsx'])

    def test_a_repo_with_ui_globs_uses_them_and_an_empty_list_means_no_screens(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'ship.json').write_text(json.dumps({'ui': {'globs': ['apps/web/src/**/*.{tsx,css}']}}))
            globs = ui.globs_for('x/y', Path(d))
            self.assertEqual(ui.ui_files(['apps/web/src/a.tsx', 'other/b.tsx'], globs), ['apps/web/src/a.tsx'])
            (Path(d) / 'ship.json').write_text(json.dumps({'ui': {'globs': []}}))
            self.assertEqual(ui.ui_files(['a.tsx'], ui.globs_for('x/y', Path(d))), [])
            (Path(d) / 'ship.json').write_text(json.dumps({'steps': []}))
            self.assertEqual(ui.globs_for('x/y', Path(d)), ui.DEFAULT_GLOBS)

    def test_session_facts(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'state.json').write_text(json.dumps({'today': {'kind': 'graph'}}))
            self.assertEqual(ui.session_facts(d), {})
            (Path(d) / 'state.json').write_text(json.dumps({'today': {'kind': 'screens'}}))
            self.assertEqual(ui.session_facts(d), {})      # today's screens are context, not a UI change (paino#144, 6 Dec 2026)
            (Path(d) / 'state.json').write_text(json.dumps({'visual': {'kind': 'prototype', 'version': 3}}))
            self.assertEqual(ui.session_facts(d), {'ui-session': 'prototype', 'prototype-shown': '3'})
            (Path(d) / 'state.json').write_text(json.dumps({'visual': {'kind': 'diagram', 'version': 3}}))
            self.assertEqual(ui.session_facts(d), {})


class UiPr(Dispatch):
    def at(self, step, files, labels=('approved:grill',), artifacts=None):
        block = worker_block((PRIMARY, 'grill', 'grill'))
        data = json.loads(block['body'].split('```json\n')[1].split('\n```')[0])
        data['workers'][0]['finished'] = ['build']
        data['artifacts'] = {'pr': '2', **(artifacts or {})}
        block['body'] = ledger.WORKERS_MARK + '\n```json\n' + json.dumps(data) + '\n```'
        self.seed(issue(step=step, labels=list(labels), extra=[block]), prs={'2': {'head': 'a' * 40, 'files': files, 'diff': 'x'}})

    def test_a_pr_that_changes_ui_files_without_a_prototype_goes_back_to_the_prototype_step(self):
        self.at('verify', ['web/src/Export.tsx', 'server/api.py'])
        done = self.run_cli('tick')
        acts = self.actions(done)
        self.assertEqual((acts[0]['action'], acts[0]['to']), ('revert', 'prototype'), done.stderr)
        self.assertIn('ui', self.labels())          # for people to see
        self.assertIn('step:prototype', self.labels())
        task = ledger.parse_task(REPO, self.db()['issues'][0])
        self.assertEqual(task.artifacts['ui-files'], 'web/src/Export.tsx')
        self.assertNotIn('build', task.workers[0].finished)     # the build runs again after the prototype

    def test_a_task_at_the_prototype_step_with_no_screens_moves_on(self):
        # paino#144 (6 Dec 2026): its ui marking was cleared at the prototype step, and it waited there for good
        self.seed(issue(step='prototype', labels=['approved:grill'], extra=[worker_block((PRIMARY, 'grill', 'grill'))]))
        done = self.run_cli('tick')
        self.assertIn(('move', 'build'), [(a['action'], a.get('to')) for a in self.actions(done)], done.stderr)

    def test_a_pr_without_ui_files_stays(self):
        self.at('verify', ['server/api.py', 'web/src/Export.test.tsx'])
        done = self.run_cli('tick')
        self.assertNotIn('revert', [a['action'] for a in self.actions(done)], done.stderr)
        self.assertNotIn('ui', self.labels())

    def test_a_ui_pr_with_the_prototype_approved_goes_on(self):
        self.at('verify', ['web/src/Export.tsx'], labels=('approved:grill', 'approved:prototype'))
        done = self.run_cli('tick')
        self.assertNotIn('revert', [a['action'] for a in self.actions(done)], done.stderr)

    def test_worker_done_for_a_ui_pr_needs_the_design_check(self):
        self.at('build', ['web/src/Export.tsx'], labels=('approved:grill', 'approved:prototype'))
        self.critic_decided()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '2', '--review-page', self.built_page())
        self.assertEqual(done.returncode, 2)
        self.assertIn('design-check', done.stderr)
        self.assertIn('impeccable', done.stderr)

    def evidence(self, sheet=True, skill='design-os-designer'):
        folder = self.root / 'evidence'
        folder.mkdir(exist_ok=True)
        (folder / 'manifest.json').write_text(json.dumps({'schema': 1, 'skill': skill}))
        if sheet:
            (folder / 'look-sheet.png').write_bytes(b'png')
        fake = self.root / 'designer'
        fake.mkdir(exist_ok=True)
        (fake / 'validate.mjs').write_text('console.log("ok")\n')
        return str(folder), str(fake)

    def test_design_check_records_the_evidence_then_worker_done_passes(self):
        self.at('build', ['web/src/Export.tsx'], labels=('approved:grill', 'approved:prototype'))
        self.critic_decided()
        self.evidenced('2')
        folder, fake = self.evidence()
        os.environ['DESIGN_OS_DESIGNER'] = fake
        self.addCleanup(os.environ.pop, 'DESIGN_OS_DESIGNER', None)
        done = self.run_cli('design-check', f'{REPO}#7', '--evidence', folder)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('validate=ok', ledger.parse_task(REPO, self.db()['issues'][0]).artifacts['design-check'])
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '2', '--review-page', self.built_page())
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_design_check_refuses_without_the_look_sheet_or_a_designer_manifest(self):
        folder, fake = self.evidence(sheet=False)
        os.environ['DESIGN_OS_DESIGNER'] = fake
        self.addCleanup(os.environ.pop, 'DESIGN_OS_DESIGNER', None)
        self.assertIn('look-sheet.png', checks.design_check(folder)['problem'])
        folder, _ = self.evidence(skill='other')
        self.assertIn('design-os-designer', checks.design_check(folder)['problem'])

    def test_design_check_refuses_when_validate_fails(self):
        folder, fake = self.evidence()
        Path(fake, 'validate.mjs').write_text('console.log("gate: contrast 2.1 on .btn"); process.exitCode = 1\n')
        os.environ['DESIGN_OS_DESIGNER'] = fake
        self.addCleanup(os.environ.pop, 'DESIGN_OS_DESIGNER', None)
        self.assertIn('contrast', checks.design_check(folder)['problem'])

    def test_the_prototype_step_needs_a_preview_and_its_gate_opens_it(self):
        self.at('prototype', [], artifacts={'ui-guess': 'yes'})
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'prototype')
        self.assertEqual(done.returncode, 2)
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'prototype', '--preview', 'http://localhost:4400/?t=p')
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_cli('tick')
        acts = self.actions(done)
        self.assertIn(('gate-open', 'prototype'), [(a['action'], a.get('gate')) for a in acts], done.stderr)
        opened = self.calls('open')
        self.assertTrue(any('localhost:4400' in ' '.join(c) for c in opened), opened)


if __name__ == '__main__':
    unittest.main()


class OnboardingRegression(Dispatch):
    """carehub#1153-1162, 5 Dec 2026: children of a design session that drew the prototypes were sent to a second prototype, a
    backend task was guessed UI, a second prototype session started, and the parent sat in the queue as a task."""

    def parent(self, session):
        block = {'body': ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': [], 'artifacts': {'grill-session': str(session)}})
                 + '\n```', 'url': 'https://x/issues/3#issuecomment-31'}
        return issue(number=3, title='Onboarding v1 (design session)', body='Tickets: #7 scout pipeline, #8 batch move', extra=[block])

    def child(self, number=7, title='Scout pipeline', body='Build the scout. parent #3', step='grill'):
        return issue(number=number, step=step, labels=['approved:grill'], title=title, body=body)

    def session(self, kind='prototype'):
        d = self.root / 'session'
        d.mkdir(exist_ok=True)
        (d / 'state.json').write_text(json.dumps({'visual': {'kind': kind, 'version': 1}}))
        return d

    def test_the_parent_sessions_prototype_covers_the_child_and_it_goes_to_build_with_one_session(self):
        self.seed(self.parent(self.session()), self.child())
        for _ in range(3):
            done = self.run_cli('tick')
        self.assertIn('approved:prototype', self.labels(7))
        self.assertIn('step:build', self.labels(7), done.stdout)
        self.assertEqual(len(self.starts()), 1, self.started_names())          # one session for the task, never a prototype of its own
        self.assertNotIn('prototype', ' '.join(self.started_names()))
        self.assertFalse([c for c in self.db()['calls'] if c[0] == 'classifier'])

    def test_the_parent_is_a_tracker_and_never_runs(self):
        self.seed(self.parent(self.session()), self.child())
        self.run_cli('tick')
        self.assertFalse([a for a in self.actions(self.run_cli('tick')) if a.get('task', '').endswith('#3')])
        self.assertNotIn('3', ' '.join(self.started_names()).replace('-7-', ''))

    def test_a_backend_task_with_no_screen_word_is_not_ui_and_the_model_is_not_asked(self):
        self.seed(self.child(title='Offline model work moves to the Batch API', body='Submit and collect batches for the nightly loop.'))
        self.run_cli('tick')
        self.assertFalse([c for c in self.db()['calls'] if c[0] == 'classifier'])
        self.assertIn('step:build', self.labels(7))

    def test_two_workers_blocks_read_as_one_and_no_second_session_starts(self):
        first = {'body': ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': [], 'artifacts': {'fold-guess': 'none'}}) + '\n```',
                 'url': 'https://x/issues/7#issuecomment-41'}
        second = worker_block((PRIMARY, 'prototype', 'prototype'))
        task = ledger.parse_task(REPO, issue(step='prototype', labels=['approved:grill'], extra=[first, second]))
        self.assertEqual([w.dispatch for w in task.workers], [PRIMARY])
        self.assertEqual(task.workers_comment, 41)
        self.assertEqual(task.artifacts.get('fold-guess'), 'none')
