"""lint/check_cli_docs.py (sf#845, folded into sf#755): a bin/ or libexec/ script's docstring and --help name only flags its parser takes and
paths that exist, and a command a dispatcher brief quotes passes only flags that (sub)command takes."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'lint'))
import check_cli_docs as lint  # noqa: E402


class CliDocs(unittest.TestCase):
    def test_every_flag_and_path_the_repos_scripts_and_briefs_name_is_real(self):
        self.assertGreaterEqual(len(lint.scripts()), 15)
        found = lint.drift()
        self.assertEqual(found, [], '\n'.join(found))

    def test_a_docstring_naming_an_input_the_code_cannot_read_is_named(self):
        # #650: critic-decide's docstring named --fix-of before its parser took it
        with tempfile.TemporaryDirectory(dir=ROOT / 'tests') as tmp:
            script = Path(tmp) / 'decide'
            script.write_text('#!/usr/bin/env python3\n"""decide --pr N [--fix-of SHA]: see sdlc/roles/review.md and sdlc/roles/nowhere.md;\n'
                              'GitHub is read with `gh pr view --json files` (not ours)."""\nimport argparse\n'
                              "p = argparse.ArgumentParser(description='--pr names the PR (or --head)')\np.add_argument('--pr')\n"
                              'p.parse_args()\n')
            got = lint.probe(script)
            drift = [line.split(': ', 1)[1].split(':', 1)[0] for line in lint.doc_drift(script, got)]
        self.assertEqual(drift, ['names --fix-of, which it does not take', 'names --head, which it does not take',
                                 'names sdlc/roles/nowhere.md, which does not exist'])

    def test_a_brief_passing_a_flag_its_subcommand_does_not_take_is_named(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'tests') as tmp:
            brief = Path(tmp) / 'brief.py'
            brief.write_text("B = ('then run `bin/dispatch worker-done {n} --role build --pr 3 --head x` and '\n"
                             "     '`bin/dispatch bench compare --task t`')\n")
            drift = lint.brief_drift(brief, {'dispatch': {'options': {'': ['--help'], 'worker-done': ['--role', '--pr'],
                                                                 'bench': [], 'bench compare': ['--task']}}})
        self.assertEqual([d.rsplit(' passes ', 1)[1] for d in drift], ['--head, which bin/dispatch worker-done does not take'])


if __name__ == '__main__':
    unittest.main()
