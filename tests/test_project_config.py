"""software-factory is a driven project too (sdlc/sdlc.json "driven": true), so its own ship.json must pass the project-config check the
start gate runs on its default branch (sf#257), against the procedures and agent config of this checkout."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import project_config


class OwnConfig(unittest.TestCase):
    def test_software_factorys_own_ship_json_is_a_valid_project_config(self):
        self.assertEqual(project_config.problems(json.loads((ROOT / 'ship.json').read_text()), ROOT), [])

    def test_the_profiles_agents_are_the_agents_a_project_may_tune(self):
        self.assertEqual(project_config.profile_agents(ROOT), ['implementer', 'code-reviewer', 'qa-lead'])

    def test_every_fixture_config_names_only_known_keys_or_fails_for_them(self):
        fixtures = ROOT / 'tests' / 'fixtures' / 'project-config'
        verdicts = {path.name: project_config.problems(json.loads(path.read_text()), ROOT) for path in fixtures.glob('*.json')}
        self.assertEqual(verdicts.pop('valid.json'), [])
        self.assertTrue(all(verdicts.values()), verdicts)


if __name__ == '__main__':
    unittest.main()
