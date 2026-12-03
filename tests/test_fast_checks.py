"""libexec/fast-checks (sf#336) runs a repo's own deterministic checks before a push: the ship.json steps marked static,
else package.json's lint and typecheck; one line on a pass, the failing check's tail on a failure."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

STEP = Path(__file__).resolve().parent.parent / 'libexec' / 'fast-checks'


class FastChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)

    def run_checks(self):
        return subprocess.run([str(STEP), '--repo', str(self.repo)], capture_output=True, text=True, check=False)

    def test_static_ship_steps_run_and_a_pass_is_one_line(self):
        steps = [{'name': 'lint', 'run': 'echo lots of output; echo "$SHIP_BASE" > base.txt', 'static': True},
                 {'name': 'full gate', 'run': 'exit 9'}]  # fmt: skip
        (self.repo / 'ship.json').write_text(json.dumps({'steps': steps}))
        done = self.run_checks()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertRegex(done.stdout.strip(), r'^fast checks: 1 passed in \d+s \(slowest: lint \d+s\)$')
        self.assertEqual((self.repo / 'base.txt').read_text().strip(), 'origin/main')

    def test_a_failure_names_the_check_and_shows_only_its_tail(self):
        steps = [{'name': 'ok', 'run': 'true', 'static': True},
                 {'name': 'ESLint', 'run': 'for i in $(seq 1 100); do echo line $i; done; exit 3', 'static': True},
                 {'name': 'never reached', 'run': 'touch reached', 'static': True}]  # fmt: skip
        (self.repo / 'ship.json').write_text(json.dumps({'steps': steps}))
        done = self.run_checks()
        self.assertEqual(done.returncode, 0)  # advisory (owner, 2026-12-03): the failure is a warning
        self.assertIn('WARNING "ESLint" failed (exit 3', done.stdout)
        self.assertIn('line 100', done.stdout)
        self.assertNotIn('line 60\n', done.stdout)
        self.assertFalse((self.repo / 'reached').exists())

    def test_without_ship_json_the_package_lint_and_typecheck_run(self):
        (self.repo / 'package.json').write_text(json.dumps({'scripts': {'lint': 'exit 0', 'build': 'exit 1'}}))
        self.assertEqual(json.loads((self.repo / 'package.json').read_text())['scripts']['lint'], 'exit 0')
        done = self.run_checks()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn('1 passed', done.stdout)

    def test_a_run_inside_a_git_hook_leaves_the_repo_config_unchanged(self):
        """sf#372: a hook exports GIT_DIR; a step running `git init` in a temp dir wrote core.bare=true into the real config."""
        repo = self.repo / 'work'
        git = ['git', '-c', 'user.email=t@t', '-c', 'user.name=t']
        subprocess.run([*git, 'init', '-q', str(repo)], check=True)
        subprocess.run([*git, '-C', str(repo), 'commit', '-q', '--allow-empty', '-m', 'x'], check=True)
        linked = self.repo / 'linked'
        subprocess.run([*git, '-C', str(repo), 'worktree', 'add', '-q', '--detach', str(linked)], check=True)
        config = repo / '.git' / 'config'
        git_dir = subprocess.run(
            [*git, '-C', str(linked), 'rev-parse', '--absolute-git-dir'], capture_output=True, text=True, check=True
        ).stdout.strip()
        before = config.read_text()
        step = {'name': 'init', 'run': 'cd "$(mktemp -d)" && git init -q', 'static': True}
        (linked / 'ship.json').write_text(json.dumps({'steps': [step]}))
        env = {**os.environ, 'GIT_DIR': git_dir}
        done = subprocess.run([str(STEP), '--repo', str(linked)], capture_output=True, text=True, check=False, env=env)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(config.read_text(), before)

    def test_nothing_declared_passes(self):
        done = self.run_checks()
        self.assertEqual(done.returncode, 0)
        self.assertIn('none declared', done.stdout)


if __name__ == '__main__':
    unittest.main()
