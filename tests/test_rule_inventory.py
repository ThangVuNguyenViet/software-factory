"""bin/sdlc rule-inventory: per project, where the owner's rules live, which have a rule table, and whether AO points at the rules files."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

INVENTORY = Path(__file__).resolve().parent.parent / 'libexec' / 'rule-inventory'


class RuleInventory(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        (self.folder / 'home').mkdir()
        (self.folder / 'home/AGENTS.md').write_text('# Global\n\n- Never merge without review.\n- Use scripts.\n')
        configured = self.folder / 'configured'
        (configured / 'ao').mkdir(parents=True)
        (configured / 'ao/orchestrator-rules.md').write_text('1. Research first.\n')
        (configured / 'ao/worker-rules.md').write_text('- Report milestones.\n')
        (configured / 'AGENTS.md').write_text('| Rule | Enforced by |\n| --- | --- |\n| A | none |\n| B | `x/y.sh` |\n')
        bare = self.folder / 'bare'
        bare.mkdir()
        (bare / 'AGENTS.md').write_text('- Start tickets yourself.\n')
        projects = {
            'configured': {
                'id': 'configured',
                'path': str(configured),
                'config': {'orchestratorRulesFile': 'ao/orchestrator-rules.md', 'agentRulesFile': 'ao/worker-rules.md'},
            },
            'bare': {'id': 'bare', 'path': str(bare)},
        }
        fake = self.folder / 'ao'
        fake.write_text(
            f'#!{sys.executable}\nimport json, sys\nprojects = {json.dumps(projects)}\n'
            "if sys.argv[1:3] == ['project', 'ls']: print(json.dumps({'projects': [{'id': k} for k in projects]}))\n"
            "else: print(json.dumps({'status': 'ok', 'project': projects[sys.argv[3]]}))\n"
        )
        fake.chmod(0o755)
        self.env = {**os.environ, 'AO': str(fake), 'RULE_INVENTORY_HOME': str(self.folder / 'home')}

    def run_inventory(self, *args):
        return subprocess.run([sys.executable, str(INVENTORY), *args], capture_output=True, text=True, env=self.env, check=False)

    def test_names_the_projects_that_lack_the_rules_files(self):
        result = self.run_inventory()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('configured: rules files configured', result.stdout)
        self.assertIn('bare: lacks orchestratorRulesFile, agentRulesFile', result.stdout)

    def test_tells_prose_only_files_from_tables(self):
        data = json.loads(self.run_inventory('--json').stdout)
        home = data['shared'][0]
        self.assertEqual((home['ruleLines'], home['table']), (2, False))
        configured = next(p for p in data['projects'] if p['project'] == 'configured')
        agents = configured['files'][0]
        self.assertEqual((agents['rows'], agents['none']), (2, 1))
        self.assertEqual(len(configured['files']), 3)


if __name__ == '__main__':
    unittest.main()
