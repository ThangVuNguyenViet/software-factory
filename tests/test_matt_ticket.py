"""The code nodes of sf-matt-ticket (sf#336, owner 2026-11-26): `pane/steps/matt-ticket kind` decides UI or not from the changed paths against
ship.json ui.globs, so only a UI ticket loads the UI skills; `retest` reruns the changed-only fast checks. Both run in a real git repo."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'matt-ticket'
PROFILE = ROOT / 'pane' / 'profiles' / 'sf-matt-ticket.profile.yaml'
ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}


def git(folder, *args):
    return subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True, text=True, env={**os.environ, **ENV}).stdout


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        git(self.repo, 'init', '-q', '-b', 'main')
        self.write('ship.json', json.dumps({'steps': [], 'ui': {'globs': ['web/**', 'lib/**/*.dart']}}))
        self.write('README.md', 'x')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'base')
        git(self.repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        git(self.repo, 'checkout', '-qb', 'ticket')

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, name):
        self.write(name, 'changed')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', name)

    def step(self, *args):
        env = {**os.environ, 'PANE_WORKSPACE_PATH': str(self.repo), 'SOFTWARE_FACTORY': str(ROOT)}
        return subprocess.run([str(STEP), *args], capture_output=True, text=True, env=env, cwd=self.repo, check=False)


class Kind(Repo):
    def test_a_change_under_ui_globs_is_ui(self):
        self.commit('web/app/page.tsx')
        done = self.step('kind')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('ui', done.stdout)

    def test_the_glob_with_a_star_folder_matches_nested_dart_files(self):
        self.commit('lib/features/home/home_page.dart')
        self.assertEqual(self.step('kind').returncode, 0)

    def test_a_change_outside_ui_globs_is_plain(self):
        self.commit('server/api.py')
        done = self.step('kind')
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn('plain', done.stdout)

    def test_an_uncommitted_ui_file_counts(self):
        self.commit('server/api.py')
        self.write('web/new.tsx', 'x')
        self.assertEqual(self.step('kind').returncode, 0)

    def test_a_repo_without_ui_globs_is_plain(self):
        self.write('ship.json', json.dumps({'steps': []}))
        self.commit('web/app/page.tsx')
        self.assertEqual(self.step('kind').returncode, 1)

    def test_no_change_is_plain(self):
        self.assertEqual(self.step('kind').returncode, 1)


class Retest(Repo):
    def stub(self, code):
        path = self.repo / 'stub'
        path.write_text(f'#!/bin/sh\n{code}\n')
        path.chmod(0o755)
        return str(path)

    def retest(self, fast, vitest=None):
        env = {**os.environ, 'PANE_WORKSPACE_PATH': str(self.repo), 'MATT_TICKET_FAST_CHECKS': fast}
        if vitest:
            env['MATT_TICKET_RETEST'] = vitest
            self.write('package.json', json.dumps({'devDependencies': {'vitest': '1'}}))
        return subprocess.run([str(STEP), 'retest'], capture_output=True, text=True, env=env, cwd=self.repo, check=False)

    def test_passes_when_the_fast_checks_pass(self):
        done = self.retest(self.stub('echo fast checks: 3 passed'))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_failing_fast_check_fails_and_shows_its_tail(self):
        done = self.retest(self.stub('echo broken lint; exit 1'))
        self.assertEqual(done.returncode, 1)
        self.assertIn('broken lint', done.stdout)

    def test_the_changed_only_vitest_run_follows_the_fast_checks(self):
        ok = self.stub('exit 0')
        done = self.retest(ok, vitest=f'{self.stub("echo one test failed; exit 1")}')
        self.assertEqual(done.returncode, 1)
        self.assertIn('one test failed', done.stdout)


class Profile(unittest.TestCase):
    """The loop's order and which skills each agent loads, read from the profile text."""

    text = PROFILE.read_text()

    def agent(self, name):
        found = self.text.split('\nagents:')[1].split('\nflow:')[0]
        block = found.split(f'\n  {name}:')[1].split('\n  ')[0:6]
        return '\n'.join(block)

    def test_ui_skills_load_only_for_the_ui_agents(self):
        ui = self.agent('ui_polisher')
        self.assertIn('impeccable', ui)
        self.assertIn('design-os-designer', ui)
        self.assertIn('visual-critique', self.agent('ui_reviewer'))
        for plain in ('implementer', 'reviewer', 'deslopper'):
            for skill in ('impeccable', 'design-os-designer', 'visual-critique'):
                self.assertNotIn(skill, self.agent(plain), f'{plain} must not load {skill}')

    def test_no_agent_loads_the_skills_the_owner_ruled_out(self):
        for skill in ('taste-skill', 'designer-master', 'ui-ux-pro-max'):
            self.assertNotIn(skill, ' '.join(re.findall(r'skills: \[[^\]]*\]', self.text)))

    def test_deslop_runs_once_between_build_and_review(self):
        order = [
            line.split(':')[0].strip()
            for line in self.text.split('\nflow:')[1].split('\nsamples:')[0].split('\n')
            if line.startswith('  ') and not line.startswith('   ') and ':' in line
        ]
        for earlier, later in (('build', 'deslop'), ('deslop', 'retest'), ('retest', 'review')):
            self.assertLess(order.index(earlier), order.index(later), order)
        self.assertEqual(order.count('deslop'), 1)


if __name__ == '__main__':
    unittest.main()
