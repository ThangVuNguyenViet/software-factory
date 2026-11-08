"""bin/rule-table: reads the rule table of an AGENTS.md and checks that every enforcer it names still exists."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RULE_TABLE = Path(__file__).resolve().parent.parent / 'bin' / 'rule-table'

TABLE = """# AGENTS.md

Some prose.

## Rules and what enforces them

| Rule | Enforced by |
| --- | --- |
| Every commit names a ticket | `scripts/hooks/commit-msg` runs `scripts/check-ticket.mjs` |
| Never commit on main | `scripts/hooks/pre-commit` |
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
        for path in ('scripts/hooks/commit-msg', 'scripts/check-ticket.mjs', 'scripts/hooks/pre-commit'):
            (self.folder / path).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / path).write_text('')

    def run_table(self, text, *args):
        (self.folder / 'AGENTS.md').write_text(text)
        return subprocess.run(
            [sys.executable, str(RULE_TABLE), *args, str(self.folder / 'AGENTS.md')],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, 'HOME': str(self.folder)},
        )

    def test_lists_the_rules_nothing_enforces(self):
        result = self.run_table(TABLE, '--check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('4 rules, 2 enforced', result.stdout)
        self.assertIn('- Ask the owner only for decisions', result.stdout)
        self.assertIn('- Studio copy states only what the person needs', result.stdout)
        self.assertNotIn('Never commit on main\n', result.stdout.split('Enforced by none')[-1])

    def test_check_fails_when_an_enforcer_no_longer_exists(self):
        (self.folder / 'scripts/check-ticket.mjs').unlink()
        result = self.run_table(TABLE, '--check')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Every commit names a ticket', result.stderr)
        self.assertIn('scripts/check-ticket.mjs does not exist', result.stderr)

    def test_without_check_a_missing_enforcer_is_reported_but_passes(self):
        (self.folder / 'scripts/hooks/pre-commit').unlink()
        result = self.run_table(TABLE)
        self.assertEqual(result.returncode, 0)
        self.assertIn('scripts/hooks/pre-commit does not exist', result.stderr)

    def test_an_enforcer_must_name_a_path_or_none(self):
        result = self.run_table(TABLE.replace('`scripts/hooks/pre-commit`', 'the pre-commit hook'), '--check')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Never commit on main', result.stderr)
        self.assertIn('name the script, lint or test in backticks, or none', result.stderr)

    def test_a_file_without_the_table_fails_the_check(self):
        result = self.run_table('# AGENTS.md\n\nNo table here.\n', '--check')
        self.assertEqual(result.returncode, 1)
        self.assertIn('no table with the columns "Rule | Enforced by"', result.stderr)

    def test_line_numbers_anchors_and_home_paths_resolve(self):
        (self.folder / 'Workspace/tool/bin').mkdir(parents=True)
        (self.folder / 'Workspace/tool/bin/ship').write_text('')
        text = TABLE.replace('`scripts/hooks/pre-commit`', '`scripts/hooks/pre-commit:12`, `~/Workspace/tool/bin/ship merge`')
        text = text.replace('`scripts/hooks/commit-msg`', '`scripts/hooks/commit-msg#L3`')
        result = self.run_table(text, '--check')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_words_in_backticks_that_are_not_paths_are_ignored(self):
        text = TABLE.replace('`scripts/hooks/pre-commit`', '`scripts/hooks/pre-commit` refuses `HEAD` on `main`')
        result = self.run_table(text, '--check')
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
