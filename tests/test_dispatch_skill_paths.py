"""A brief that names a skill carries the skill's SKILL.md path (paino#165's design session, 6 Dec 2026, could not find
batch-grill-me or triage: Pi does not list skills that set disable-model-invocation)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dispatcher import workers  # noqa: E402



class SkillPaths(unittest.TestCase):
    def test_each_named_skill_gets_its_path_once(self):
        out = workers.with_skill_paths('Grill with `batch-grill-me`, then /to-tickets; the pr skill writes the body; `triage` again.\n')
        self.assertIn('batch-grill-me: ~/.agents/skills/batch-grill-me/SKILL.md', out)
        self.assertIn('to-tickets: ~/.agents/skills/to-tickets/SKILL.md', out)
        self.assertIn('pr: ~/.agents/skills/pr/SKILL.md', out)
        self.assertEqual(out.count('triage/SKILL.md'), 1)

    def test_a_longer_name_does_not_name_its_prefix(self):
        self.assertEqual(workers.named_skills('run /implement-spec now'), ['implement-spec'])
        self.assertEqual(workers.named_skills('read prototype.md and the pr body'), [])

    def test_text_naming_no_skill_is_unchanged(self):
        self.assertEqual(workers.with_skill_paths('Build it.\n'), 'Build it.\n')


if __name__ == '__main__':
    unittest.main()
