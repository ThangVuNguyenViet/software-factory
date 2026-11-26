"""bin/sdlc rule-table: reads the rule table of an AGENTS.md and checks that every enforcer it names still exists."""

import os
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

    def run_table(self, text, *args, today='2026-11-12'):
        (self.folder / 'AGENTS.md').write_text(text)
        return subprocess.run(
            [sys.executable, str(RULE_TABLE), *args, str(self.folder / 'AGENTS.md')],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, 'HOME': str(self.folder), 'RULE_TABLE_TODAY': today},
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

    def test_an_agents_md_that_points_at_its_table_is_checked_through_the_pointer(self):
        # hackathon#917: the table moves out of AGENTS.md into docs/agents/rule-table.md, AGENTS.md keeps one line pointing at it,
        # and its enforcer paths stay relative to the folder of the AGENTS.md that points, as they were before the move.
        (self.folder / 'docs/agents').mkdir(parents=True)
        (self.folder / 'docs/agents/rule-table.md').write_text(TABLE.replace('# AGENTS.md', '# Rule table'))
        pointer = '# AGENTS.md\n\nSee [the guide](docs/agents/guide.md).\n\n## Rules\n\nThe rules and what enforces each: [rule-table.md](docs/agents/rule-table.md).\n'
        result = self.run_table(pointer, '--check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('docs/agents/rule-table.md: 4 rules, 2 enforced', result.stdout)

    def test_a_moved_table_still_fails_when_an_enforcer_is_gone(self):
        (self.folder / 'docs/agents').mkdir(parents=True)
        (self.folder / 'docs/agents/rule-table.md').write_text(TABLE)
        (self.folder / 'scripts/check-ticket.mjs').unlink()
        result = self.run_table('# AGENTS.md\n\nRules: [rule-table.md](docs/agents/rule-table.md).\n', '--check')
        self.assertEqual(result.returncode, 1)
        self.assertIn('scripts/check-ticket.mjs does not exist', result.stderr)

    def test_a_pointer_to_a_file_without_the_table_fails(self):
        (self.folder / 'docs').mkdir()
        (self.folder / 'docs/rules.md').write_text('# Rules\n\nNo table.\n')
        result = self.run_table('# AGENTS.md\n\nRules: [rules.md](docs/rules.md).\n', '--check')
        self.assertEqual(result.returncode, 1)
        self.assertIn('no table with the columns "Rule | Enforced by"', result.stderr)

    def test_words_in_backticks_that_are_not_paths_are_ignored(self):
        text = TABLE.replace('`scripts/hooks/pre-commit`', '`scripts/hooks/pre-commit` refuses `HEAD` on `main`')
        result = self.run_table(text, '--check')
        self.assertEqual(result.returncode, 0, result.stderr)


STRICT = """# Owner rules

| Rule | Enforced by | Tested by |
| --- | --- | --- |
| Never commit on main | `scripts/hooks/pre-commit` | `tests/pre-commit.test.mjs` |
| Research before UI | none until 2026-12-01: the gate lands next | |
"""


class StrictRuleTable(unittest.TestCase):
    """--strict: what the owner wants enforced by the harness fails the gate when it is enforced by nothing."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        (self.folder / 'scripts/hooks').mkdir(parents=True)
        (self.folder / 'scripts/hooks/pre-commit').write_text('')
        (self.folder / 'tests').mkdir()
        (self.folder / 'tests/pre-commit.test.mjs').write_text("run('scripts/hooks/pre-commit')")

    def run_table(self, text, today='2026-11-12'):
        (self.folder / 'rules.md').write_text(text)
        return subprocess.run(
            [sys.executable, str(RULE_TABLE), '--strict', str(self.folder / 'rules.md')],
            check=False, capture_output=True, text=True, env={**os.environ, 'RULE_TABLE_TODAY': today},
        )  # fmt: skip

    def test_passes_with_tested_enforcers_and_dated_exceptions(self):
        result = self.run_table(STRICT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('2 rules, 1 enforced', result.stdout)

    def test_a_plain_none_fails(self):
        result = self.run_table(STRICT.replace('none until 2026-12-01: the gate lands next', 'none'))
        self.assertEqual(result.returncode, 1)
        self.assertIn('"Research before UI": enforced by none', result.stderr)

    def test_an_exception_fails_on_its_date(self):
        result = self.run_table(STRICT, today='2026-12-02')
        self.assertEqual(result.returncode, 1)
        self.assertIn('ran out on 2026-12-01', result.stderr)

    def test_an_exception_cannot_be_put_far_off(self):
        result = self.run_table(STRICT.replace('2026-12-01', '2027-06-01'))
        self.assertEqual(result.returncode, 1)
        self.assertIn('more than 30 days ahead', result.stderr)

    def test_an_enforced_rule_names_its_test(self):
        result = self.run_table(STRICT.replace('`tests/pre-commit.test.mjs`', ''))
        self.assertEqual(result.returncode, 1)
        self.assertIn('name the test that fails when its enforcer is removed', result.stderr)

    def test_the_test_must_exercise_the_enforcer(self):
        (self.folder / 'tests/pre-commit.test.mjs').write_text('assert.ok(true)')
        result = self.run_table(STRICT)
        self.assertEqual(result.returncode, 1)
        self.assertIn('does not mention pre-commit', result.stderr)

    def test_an_enforcer_whose_name_starts_with_none_is_still_an_enforcer(self):
        (self.folder / 'scripts/nonempty-check.sh').write_text('')
        (self.folder / 'tests/pre-commit.test.mjs').write_text("run('scripts/hooks/pre-commit'); run('nonempty-check.sh')")
        result = self.run_table(STRICT.replace('`scripts/hooks/pre-commit`', '`scripts/nonempty-check.sh`'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('2 rules, 1 enforced', result.stdout)

    def test_removing_the_enforcer_fails(self):
        (self.folder / 'scripts/hooks/pre-commit').unlink()
        result = self.run_table(STRICT)
        self.assertEqual(result.returncode, 1)
        self.assertIn('scripts/hooks/pre-commit does not exist', result.stderr)


if __name__ == '__main__':
    unittest.main()
