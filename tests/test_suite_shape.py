"""The suite runs each test once (sf#845, folded into sf#755): a TestCase that subclasses another class with test_ methods runs those
tests again under its own name, which doubles the run time and the noise of a failure (on #650 the critic saw the same tests run twice).
A shared setUp lives in a base class with no tests of its own."""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def reruns(folder: Path) -> list:
    """'<file>: <Class> runs the tests of <Base> again' for every class whose base in the same file has test_ methods."""
    out = []
    for f in sorted(folder.glob('test_*.py')):
        classes = {c.name: c for c in ast.parse(f.read_text()).body if isinstance(c, ast.ClassDef)}
        tested = {n for n, c in classes.items() if any(isinstance(x, ast.FunctionDef) and x.name.startswith('test') for x in c.body)}
        for name, c in classes.items():
            for base in c.bases:
                if isinstance(base, ast.Name) and base.id in tested:
                    out.append(f'{f.relative_to(ROOT)}: {name} runs the tests of {base.id} again')
    return out


class SuiteShape(unittest.TestCase):
    def test_no_test_class_runs_another_classs_tests_again(self):
        found = reruns(ROOT / 'tests')
        self.assertEqual(found, [], '\n'.join(found))


if __name__ == '__main__':
    unittest.main()
