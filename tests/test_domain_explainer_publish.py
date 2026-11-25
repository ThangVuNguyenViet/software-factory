"""The domain-explainer's page stays in the repository's ignored folder, and its publish step shows it in Pane and asks on a card, with no AO command and no Artifact tool."""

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
        environment = dict(os.environ)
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

    def test_the_page_stays_in_the_repository_ignored_folder(self):
        folder = self.prepare('test-only-explainer-case')
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.assertEqual(folder, ROOT / 'explainers' / 'test-only-explainer-case')
        ignored = subprocess.run(['git', '-C', str(ROOT), 'check-ignore', '-q', str(folder)], check=False)
        self.assertEqual(ignored.returncode, 0)

    def test_publish_uses_pane_panels_and_a_card(self):
        publish = (SKILL / 'assets' / 'publish.md').read_text()
        verdict = (ROOT / 'skills' / 'propose' / 'assets' / 'verdict.md').read_text()
        for text in (publish, verdict):
            self.assertIn('runpane panels open --file', text)
            self.assertIn('runpane notify --ui options', text)
            self.assertNotRegex(text, r'\bao (artifact|report|render)\b')
            self.assertNotIn('Artifact tool', text)


if __name__ == '__main__':
    unittest.main()
