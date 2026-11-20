"""ao/owner-rules.md lists every rule of the two rules files factory-setup installs, and bin/sdlc rule-table --strict accepts it.

A rule added to ao/orchestrator-rules.md or ao/worker-rules.md without its row fails here, and so does a row whose enforcer or test
was removed (through the same --strict check the gate runs).
"""

import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / 'ao' / 'owner-rules.md'


def rules_in(path):
    """The numbered or bulleted rules of a rules file, per section: O for the orchestrator file, W and C for the worker file's sections."""
    counts = {}
    section = None
    for line in path.read_text().splitlines():
        if line.startswith('# '):
            section = 'C' if 'merge conflicts' in line else ('O' if 'orchestrator' in path.name else 'W')
        elif section and re.match(r'^(\d+\.|-) ', line):
            counts[section] = counts.get(section, 0) + 1
    return counts


def rows():
    return re.findall(r'^\| ([OWC])(\d+) ', TABLE.read_text(), re.MULTILINE)


class OwnerRules(unittest.TestCase):
    def test_every_rule_has_a_row(self):
        wanted = {**rules_in(ROOT / 'ao/orchestrator-rules.md'), **rules_in(ROOT / 'ao/worker-rules.md')}
        have = {}
        for section, number in rows():
            have.setdefault(section, set()).add(int(number))
        self.assertEqual(
            have,
            {section: set(range(1, n + 1)) for section, n in wanted.items()},
            'a rule in ao/orchestrator-rules.md or ao/worker-rules.md has no row in ao/owner-rules.md',
        )
        self.assertEqual(len(rows()), len(set(rows())), 'a rule has two rows')

    def test_the_table_passes_strict(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / 'libexec/rule-table'), '--strict', str(TABLE)], capture_output=True, text=True, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_gate_checks_it(self):
        self.assertIn('bin/sdlc rule-table --strict ao/owner-rules.md', (ROOT / 'ship.json').read_text())


if __name__ == '__main__':
    unittest.main()
