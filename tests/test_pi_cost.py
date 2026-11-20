"""bin/loop pi-cost: a Pi step's tokens by model, read from Pi's own session file (sf#270). Fixtures are synthetic Pi sessions."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'libexec' / 'pi-cost'
SESSIONS = ROOT / 'tests' / 'fixtures' / 'pi-sessions'
TWO_MODELS = 'a6e6b4f1-0000-4000-8000-000000000001'
STILL_WRITING = 'b7c8d9e0-0000-4000-8000-000000000002'
NO_TURNS = 'c1c1c1c1-0000-4000-8000-000000000003'


def run(*args, env=None):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        check=False,
        text=True,
        env={**os.environ, **(env or {})},
    )
    return proc.returncode, json.loads(proc.stdout) if proc.stdout.strip() else None, proc.stderr


def by_model(report):
    return {row['model']: row for row in report['byModel']}


class TokensByModel(unittest.TestCase):
    def test_every_billed_call_counts_once_under_its_model(self):
        code, report, _ = run(TWO_MODELS, '--sessions-dir', str(SESSIONS))
        self.assertEqual(code, 0)
        self.assertEqual(report['status'], 'ok')
        self.assertEqual(report['resumeId'], TWO_MODELS)
        self.assertTrue(report['file'].endswith(f'_{TWO_MODELS}.jsonl'))
        rows = by_model(report)
        self.assertEqual(sorted(rows), ['claude-haiku-5-5', 'claude-sonnet-5-5'])

        # Two assistant turns; the second is written twice in the file and counts once.
        haiku = rows['claude-haiku-5-5']
        self.assertEqual(haiku['provider'], 'anthropic')
        self.assertEqual(
            (haiku['input'], haiku['output'], haiku['cacheRead'], haiku['cacheWrite'], haiku['totalTokens']),
            (6, 276, 28550, 28850, 57682),
        )
        self.assertEqual(haiku['messageCount'], 2)
        self.assertEqual(haiku['bySource'], {'message': 2})
        self.assertAlmostEqual(haiku['cost'], 0.00659985)

        # One turn, one cache warm and one compaction; the compaction has no model of its own and bills the session's model.
        sonnet = rows['claude-sonnet-5-5']
        self.assertEqual(
            (sonnet['input'], sonnet['output'], sonnet['cacheRead'], sonnet['cacheWrite'], sonnet['totalTokens']),
            (16, 1601, 40000, 81000, 122617),
        )
        self.assertEqual(sonnet['messageCount'], 3)
        self.assertEqual(sonnet['bySource'], {'message': 1, 'cache_warm': 1, 'compaction': 1})
        self.assertAlmostEqual(sonnet['cost'], 0.426063)

        self.assertEqual(report['totalTokens'], 57682 + 122617)
        self.assertEqual(report['messageCount'], 5)
        self.assertEqual((report['input'], report['output'], report['cacheRead'], report['cacheWrite']), (22, 1877, 68550, 109850))
        self.assertAlmostEqual(report['cost'], 0.00659985 + 0.426063)

    def test_a_session_file_path_reads_the_same_as_its_resume_id(self):
        path = next(SESSIONS.glob(f'*/*_{TWO_MODELS}.jsonl'))
        _, by_path, _ = run(str(path))
        _, by_id, _ = run(TWO_MODELS, '--sessions-dir', str(SESSIONS))
        self.assertEqual(by_path, by_id)

    def test_the_agent_dir_comes_from_pi_coding_agent_dir(self):
        with tempfile.TemporaryDirectory() as agent:
            shutil.copytree(SESSIONS, Path(agent) / 'sessions')
            code, report, _ = run(TWO_MODELS, env={'PI_CODING_AGENT_DIR': agent})
        self.assertEqual(code, 0)
        self.assertEqual(report['totalTokens'], 180299)

    def test_a_session_with_no_turns_yet_is_zero(self):
        code, report, _ = run(NO_TURNS, '--sessions-dir', str(SESSIONS))
        self.assertEqual(code, 0)
        self.assertEqual(report['status'], 'ok')
        self.assertEqual((report['totalTokens'], report['messageCount'], report['cost'], report['byModel']), (0, 0, 0, []))


class NotZeroWhenNotThereYet(unittest.TestCase):
    def test_no_session_file_for_the_resume_id_is_pending_without_counts(self):
        code, report, _ = run('ffffffff-0000-4000-8000-00000000000f', '--sessions-dir', str(SESSIONS))
        self.assertEqual(code, 3)
        self.assertEqual(report['status'], 'pending')
        self.assertIsNone(report['file'])
        for field in ('totalTokens', 'messageCount', 'cost', 'byModel'):
            self.assertNotIn(field, report)

    def test_a_line_pi_is_still_writing_is_left_out_and_marks_the_read_partial(self):
        code, report, _ = run(STILL_WRITING, '--sessions-dir', str(SESSIONS))
        self.assertEqual(code, 0)
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(report['totalTokens'], 1053)
        self.assertEqual(report['messageCount'], 1)


class Refusals(unittest.TestCase):
    def test_two_files_for_one_resume_id_is_an_error_not_a_guess(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = next(SESSIONS.glob(f'*/*_{TWO_MODELS}.jsonl'))
            for folder in ('--one--', '--two--'):
                (Path(tmp) / folder).mkdir()
                shutil.copy(source, Path(tmp) / folder / source.name)
            code, report, err = run(TWO_MODELS, '--sessions-dir', tmp)
        self.assertEqual(code, 2)
        self.assertIsNone(report)
        self.assertIn('2 session files', err)

    def test_a_file_whose_header_names_another_session_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = next(SESSIONS.glob(f'*/*_{TWO_MODELS}.jsonl'))
            (Path(tmp) / '--x--').mkdir()
            shutil.copy(source, Path(tmp) / '--x--' / f'2026-11-19T00-00-00-000Z_{NO_TURNS}.jsonl')
            code, _, err = run(NO_TURNS, '--sessions-dir', tmp)
        self.assertEqual(code, 2)
        self.assertIn(TWO_MODELS, err)

    def test_a_broken_line_before_the_last_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            lines = next(SESSIONS.glob(f'*/*_{TWO_MODELS}.jsonl')).read_text().splitlines()
            lines[3] = lines[3][:20]
            path = Path(tmp) / f'2026-11-19T00-00-00-000Z_{TWO_MODELS}.jsonl'
            path.write_text('\n'.join(lines) + '\n')
            code, _, err = run(str(path))
        self.assertEqual(code, 2)
        self.assertIn('line 4', err)

    def test_a_named_file_that_does_not_exist_is_an_error(self):
        code, _, err = run(str(SESSIONS / 'nope.jsonl'))
        self.assertEqual(code, 2)
        self.assertIn('nope.jsonl', err)


class Core(unittest.TestCase):
    def test_the_reader_knows_no_workbench(self):
        self.assertNotIn('runpane', SCRIPT.read_text())

    def test_it_is_a_loop_step(self):
        sys.path.insert(0, str(ROOT / 'libexec'))
        import steps

        self.assertEqual(steps.ENTRIES['loop']['pi-cost'], 'pi-cost')
        self.assertIn('pi-cost', steps.NEW_STEPS)


if __name__ == '__main__':
    unittest.main()
