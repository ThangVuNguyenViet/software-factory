"""The domain-explainer's page lands where AO can publish it, and its publish step names AO's commands, not Claude's Artifact tool."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / 'skills' / 'domain-explainer'
PREPARE = SKILL / 'scripts' / 'prepare.py'


class DomainExplainerPublish(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix='explainer-publish-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)

    def prepare(self, case, **env):
        environment = {key: value for key, value in os.environ.items() if key not in ('AO_SESSION_ID', 'AO_DATA_DIR')}
        environment.update(env, PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run(
            [sys.executable, str(PREPARE)],
            input=json.dumps({'state': {'case': case, 'brief': 'b'}}),
            text=True,
            capture_output=True,
            cwd=PREPARE.parent,
            env=environment,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return Path(json.loads(result.stdout)['folder'])

    def test_in_an_ao_session_the_page_goes_to_the_session_artifact_folder(self):
        folder = self.prepare('sc-4', AO_SESSION_ID='software-factory-9', AO_DATA_DIR=str(self.data))
        self.assertEqual(folder, self.data / 'artifacts' / 'software-factory-9' / 'explainers' / 'sc-4')
        self.assertTrue(folder.is_dir())

    def test_outside_ao_it_stays_in_the_repository_ignored_folder(self):
        folder = self.prepare('test-only-explainer-case')
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.assertEqual(folder, ROOT / 'explainers' / 'test-only-explainer-case')
        ignored = subprocess.run(['git', '-C', str(ROOT), 'check-ignore', '-q', str(folder)], check=False)
        self.assertEqual(ignored.returncode, 0)

    def test_publish_uses_ao_artifacts_and_not_the_artifact_tool(self):
        publish = (SKILL / 'assets' / 'publish.md').read_text()
        self.assertIn('ao artifact add {page}', publish)
        self.assertIn('ao report --checkpoint --artifact {page}', publish)
        self.assertIn('ao render {page}', publish)
        for path in [SKILL / 'assets' / 'publish.md', ROOT / 'skills' / 'propose' / 'assets' / 'verdict.md']:
            self.assertNotIn('Artifact tool', path.read_text(), path)


if __name__ == '__main__':
    unittest.main()
