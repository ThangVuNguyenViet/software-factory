"""libexec/push-guard (owner, 5 Dec 2026): in a product repo a push must come from a dispatcher task's branch (it names an open issue with
a step: label); anything else is refused and told to use `dispatch file-change`. software-factory and repos outside dispatcher.yaml pass."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / 'libexec' / 'push-guard'
GH = r'''#!/usr/bin/env python3
import json, sys
n = sys.argv[3]
issues = {"12": {"state": "OPEN", "labels": [{"name": "step:build"}]}, "13": {"state": "CLOSED", "labels": [{"name": "step:done"}]},
          "14": {"state": "OPEN", "labels": []}}
if n not in issues:
    sys.stderr.write("no such issue"); sys.exit(1)
print(json.dumps(issues[n]))
'''
SHA = 'a' * 40


class PushGuard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'gh').write_text(GH)
        (self.root / 'gh').chmod(0o755)
        (self.root / 'dispatcher.yaml').write_text('repos:\n  - acme/app\n  - ThangVuNguyenViet/software-factory\nmachines: {}\n')

    def push(self, branch, url='https://github.com/acme/app.git', **env):
        line = f'refs/heads/{branch} {SHA} refs/heads/{branch} {"0" * 40}\n'
        return subprocess.run([str(GUARD), 'origin', url], input=line, capture_output=True, text=True,
                              env={**os.environ, 'GH_CLI_COMMAND': str(self.root / 'gh'), 'DISPATCH_CONFIG': str(self.root / 'dispatcher.yaml'),
                                   **env})

    def test_a_push_from_a_non_task_branch_in_a_product_repo_is_refused(self):
        for branch in ('fix-the-button', 'owner/app-13-build', 'owner/app-14-build', 'docs-tweak'):
            done = self.push(branch)
            self.assertEqual(done.returncode, 1, branch)
            self.assertIn('dispatch file-change', done.stderr)

    def test_a_push_from_a_task_branch_passes(self):
        self.assertEqual(self.push('ThangVuNguyenViet/app-12-build').returncode, 0)
        self.assertEqual(self.push('app-12-grill').returncode, 0)

    def test_software_factory_and_other_repos_pass(self):
        self.assertEqual(self.push('anything', 'git@github.com:ThangVuNguyenViet/software-factory.git').returncode, 0)
        self.assertEqual(self.push('anything', 'https://github.com/someone/else.git').returncode, 0)

    def test_the_documented_override(self):
        self.assertEqual(self.push('sdlc-sync-block', DISPATCH_PUSH_OK='sdlc-sync').returncode, 0)

    def test_the_hook_runs_the_guard(self):
        self.assertIn('push-guard', (ROOT / 'hooks' / 'pre-push').read_text())


if __name__ == '__main__':
    unittest.main()
