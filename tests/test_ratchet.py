"""bin/ship ratchet: its parsers on output recorded from the real linters, and the ratchet itself run on a temporary folder."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

RATCHET = Path(__file__).resolve().parent.parent / 'libexec' / 'ratchet'
FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'ratchet'

_loader = SourceFileLoader('ratchet', str(RATCHET))
ratchet = module_from_spec(spec_from_loader('ratchet', _loader))
_loader.exec_module(ratchet)


def keys(findings):
    return sorted((f['file'], f['rule'], f['line']) for f in findings)


class Parsers(unittest.TestCase):
    """Each fixture is a linter's real output on a small sample, with the sample's folder renamed /work."""

    def parse(self, fmt, fixture):
        return ratchet.parse(fmt, (FIXTURES / fixture).read_text(), Path('/work'))

    def test_eslint_json(self):
        found = self.parse('eslint', 'eslint.json')
        self.assertEqual(
            keys(found),
            [
                ('src/app.js', 'eqeqeq', 3),
                ('src/app.js', 'no-unused-vars', 1),
                ('src/app.js', 'no-var', 2),
                ('src/broken.js', 'parse-error', 2),
            ],
        )
        self.assertIn("'unused' is assigned a value but never used", next(f['message'] for f in found if f['rule'] == 'no-unused-vars'))

    def test_ruff_json(self):
        found = self.parse('ruff', 'ruff.json')
        self.assertEqual(keys(found), [('app.py', 'E711', 5), ('app.py', 'F401', 1), ('app.py', 'F401', 2)])
        self.assertIn('`os` imported but unused', found[0]['message'] + found[1]['message'] + found[2]['message'])

    def test_dart_analyze_machine(self):
        found = self.parse('dart', 'dart-machine.txt')
        self.assertEqual(
            keys(found),
            [
                ('lib/main.dart', 'AVOID_PRINT', 5),
                ('lib/main.dart', 'INVALID_ASSIGNMENT', 6),
                ('lib/main.dart', 'UNUSED_IMPORT', 1),
                ('lib/main.dart', 'UNUSED_LOCAL_VARIABLE', 4),
                ('lib/main.dart', 'UNUSED_LOCAL_VARIABLE', 6),
            ],
        )

    def test_dart_message_keeps_an_escaped_pipe(self):
        line = 'INFO|LINT|SOME_RULE|/work/lib/a.dart|3|1|2|Use a \\| b instead.'
        self.assertEqual(ratchet.parse('dart', line, Path('/work'))[0]['message'], 'Use a | b instead.')

    def test_clippy_json(self):
        found = self.parse('clippy', 'clippy.jsonl')
        self.assertEqual(
            keys(found),
            [
                ('src/main.rs', 'clippy::bool_comparison', 5),
                ('src/main.rs', 'clippy::len_zero', 3),
                ('src/main.rs', 'clippy::useless_vec', 2),
                ('src/main.rs', 'unused_variables', 4),
            ],
        )

    def test_unparseable_output_is_an_error_not_zero_findings(self):
        with self.assertRaises(ratchet.Unparseable):
            ratchet.parse('eslint', 'Oops: config not found', Path('/work'))


class Ratchet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'src').mkdir()
        (self.root / 'src/app.js').write_text('const unused = 1;\nvar a = 2;\nif (a == 3) console.log(a);\n')
        self.baseline = self.root / 'baseline.json'
        self.env = {**os.environ, 'RATCHET_TODAY': '2026-11-08'}

    def tearDown(self):
        self.tmp.cleanup()

    def output(self, *messages):
        """An eslint report of `messages` for src/app.js, as the command the ratchet runs prints it."""
        report = [
            {
                'filePath': str(self.root / 'src/app.js'),
                'messages': [{'ruleId': rule, 'line': line, 'message': f'{rule} at {line}', 'severity': 2} for rule, line in messages],
            }
        ]
        path = self.root / 'out.json'
        path.write_text(json.dumps(report))
        return path

    def run_ratchet(self, out, *extra):
        return subprocess.run(
            [
                sys.executable,
                str(RATCHET),
                '--name',
                'eslint',
                '--baseline',
                str(self.baseline),
                '--root',
                str(self.root),
                *extra,
                '--',
                'cat',
                str(out),
            ],
            text=True,
            capture_output=True,
            env=self.env,
        )

    def write_baseline(self, findings):
        self.baseline.write_text(json.dumps({'linter': 'eslint', 'findings': findings}))

    def test_a_first_update_writes_the_baseline_and_then_the_same_findings_pass(self):
        out = self.output(('no-var', 2), ('eqeqeq', 3))
        self.assertEqual(self.run_ratchet(out, '--update').returncode, 0)
        self.assertEqual(json.loads(self.baseline.read_text())['findings'], {'src/app.js': {'eqeqeq': 1, 'no-var': 1}})
        self.assertEqual(self.run_ratchet(out).returncode, 0)

    def test_a_new_finding_warns_and_is_printed_with_the_linter_message(self):
        self.write_baseline({'src/app.js': {'no-var': 1}})
        done = self.run_ratchet(self.output(('no-var', 2), ('eqeqeq', 3)))
        self.assertEqual(done.returncode, 0)  # advisory (owner, 2026-12-03): warns, never fails
        self.assertIn('warning (advisory)', done.stdout)
        self.assertIn('src/app.js:3 eqeqeq: eqeqeq at 3', done.stdout)
        self.assertNotIn('no-var at 2', done.stdout)

    def test_findings_are_keyed_by_file_and_rule_so_moved_lines_still_pass(self):
        self.write_baseline({'src/app.js': {'no-var': 1}})
        self.assertEqual(self.run_ratchet(self.output(('no-var', 40))).returncode, 0)

    def test_one_more_of_a_known_rule_in_the_same_file_warns(self):
        self.write_baseline({'src/app.js': {'no-var': 1}})
        done = self.run_ratchet(self.output(('no-var', 2), ('no-var', 9)))
        self.assertEqual(done.returncode, 0)
        self.assertIn('2 now, 1 in the baseline', done.stdout)

    def test_a_removed_finding_passes_and_asks_to_shrink_the_baseline(self):
        self.write_baseline({'src/app.js': {'no-var': 1, 'eqeqeq': 1}})
        done = self.run_ratchet(self.output(('no-var', 2)))
        self.assertEqual(done.returncode, 0)
        self.assertIn('--update', done.stdout)
        self.assertIn('1 fewer', done.stdout)

    def test_update_warns_when_the_baseline_grows_without_a_reason_and_writes_it_anyway(self):
        self.write_baseline({'src/app.js': {'no-var': 1}})
        out = self.output(('no-var', 2), ('eqeqeq', 3))
        warned = self.run_ratchet(out, '--update')
        self.assertEqual(warned.returncode, 0)  # advisory (owner, 2026-12-03)
        self.assertIn('--allow-grow', warned.stdout)
        self.assertEqual(json.loads(self.baseline.read_text())['findings'], {'src/app.js': {'eqeqeq': 1, 'no-var': 1}})
        self.write_baseline({'src/app.js': {'no-var': 1}})
        self.assertEqual(self.run_ratchet(out, '--update', '--allow-grow', 'eqeqeq is new in eslint 9').returncode, 0)
        grown = json.loads(self.baseline.read_text())
        self.assertEqual(grown['findings'], {'src/app.js': {'eqeqeq': 1, 'no-var': 1}})
        self.assertEqual(grown['grown'][-1]['reason'], 'eqeqeq is new in eslint 9')

    def test_a_suppression_with_a_reason_and_a_future_date_hides_its_finding(self):
        (self.root / 'src/app.js').write_text(
            'const unused = 1;\n// ratchet-ignore eqeqeq until 2026-12-31: legacy API compares loosely\nif (a == 3) x();\n'
        )
        self.write_baseline({})
        self.assertEqual(self.run_ratchet(self.output(('eqeqeq', 3))).returncode, 0)

    def test_an_expired_suppression_warns(self):
        (self.root / 'src/app.js').write_text(
            'const unused = 1;\n// ratchet-ignore eqeqeq until 2026-11-01: legacy API compares loosely\nif (a == 3) x();\n'
        )
        self.write_baseline({})
        done = self.run_ratchet(self.output(('eqeqeq', 3)))
        self.assertEqual(done.returncode, 0)
        self.assertIn('expired on 2026-11-01', done.stdout)

    def test_a_suppression_without_a_reason_or_date_warns(self):
        (self.root / 'src/app.js').write_text('const unused = 1;\nif (a == 3) x(); // ratchet-ignore eqeqeq\n')
        self.write_baseline({})
        done = self.run_ratchet(self.output(('eqeqeq', 2)))
        self.assertEqual(done.returncode, 0)
        self.assertIn('needs a date and a reason', done.stdout)

    def test_a_linter_that_crashes_without_findings_warns(self):
        self.write_baseline({})
        done = subprocess.run(
            [
                sys.executable,
                str(RATCHET),
                '--name',
                'eslint',
                '--baseline',
                str(self.baseline),
                '--root',
                str(self.root),
                '--',
                'sh',
                '-c',
                'echo "config not found" >&2; exit 2',
            ],
            text=True,
            capture_output=True,
            env=self.env,
        )
        self.assertEqual(done.returncode, 0)
        self.assertIn('config not found', done.stderr)
        self.assertIn('warning (advisory)', done.stdout)


if __name__ == '__main__':
    unittest.main()
