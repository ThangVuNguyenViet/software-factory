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
            self.assertEqual(ui.session_facts(d), {'ui-session': 'screens'})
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
        self.at('prototype', [], artifacts={'ui-session': 'screens'})
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'prototype')
        self.assertEqual(done.returncode, 2)
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'prototype', '--preview', 'http://localhost:4400/?t=p')
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_cli('tick')
        acts = self.actions(done)
        self.assertIn(('post-card', 'prototype'), [(a['action'], a.get('gate')) for a in acts], done.stderr)
        opened = self.calls('open')
        self.assertTrue(any('localhost:4400' in ' '.join(c) for c in opened), opened)


if __name__ == '__main__':
    unittest.main()
