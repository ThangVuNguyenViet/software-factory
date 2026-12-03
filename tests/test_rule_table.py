"""bin/sdlc rule-table: reads the rule table of an AGENTS.md and says which rules nothing enforces. It checks nothing and never fails."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RULE_TABLE = Path(__file__).resolve().parent.parent / 'libexec' / 'rule-table'

TABLE = """# AGENTS.md

Some prose.

## Rules and what enforces them

| Rule | Enforced by |
| --- | --- |
| Every commit names a ticket | `scripts/hooks/commit-msg` runs `scripts/check-ticket.mjs` |
| Never commit on main | `scripts/hooks/pre-commit` that does not exist |
| Ask the owner only for decisions | none |
| Studio copy states only what the person needs | None |

## Later section

| Other | Table |
| --- | --- |
| not | read |
"""


class RuleTable(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def run_table(self, text, *args):
        path = self.folder / 'AGENTS.md'
        path.write_text(text)
        return subprocess.run([sys.executable, str(RULE_TABLE), *args, str(path)], capture_output=True, text=True, check=False)

    def test_lists_the_rules_nothing_enforces(self):
        done = self.run_table(TABLE)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('4 rules, 2 enforced', done.stdout)
        self.assertIn('- Ask the owner only for decisions', done.stdout)
        self.assertIn('- Studio copy states only what the person needs', done.stdout)
        self.assertNotIn('Every commit names a ticket\n', done.stdout)

    def test_a_missing_enforcer_or_a_file_without_the_table_never_fails(self):
        self.assertEqual(self.run_table(TABLE).returncode, 0)
        done = self.run_table('# AGENTS.md\n\nNo table here.\n')
        self.assertEqual(done.returncode, 0)
        self.assertIn('no table with the columns "Rule | Enforced by"', done.stdout)

    def test_the_removed_check_and_strict_flags_are_gone(self):
        self.assertNotEqual(self.run_table(TABLE, '--check').returncode, 0)
        self.assertNotEqual(self.run_table(TABLE, '--strict').returncode, 0)


if __name__ == '__main__':
    unittest.main()
