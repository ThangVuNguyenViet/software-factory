"""The scoring helpers: which merged PRs get a scorer worker, and the line a scorer appends. No model call anywhere."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import score_sample

APPEND = ROOT / 'libexec' / 'score-append'
GOOD = {
    'role': 'S2 main',
    'task': 'task_x',
    'pr': 'o/r#4',
    'scores': {name: {'score': 4, 'why': 'ok'} for name in ('correctness', 'tests', 'scope', 'workflow', 'owner-corrections', 'tokens')},
    'failure': None,
    'note': 'n',
}


class Sampling(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Path(tmp.name)

    def decide(self, repo, pr, pick):
        folder = self.ledger / 'decisions'
        folder.mkdir(exist_ok=True)
        (folder / f'{repo.replace("/", "__")}#{pr}@{"a" * 40}.json').write_text(json.dumps({'pick': pick}))

    def test_one_in_four_by_pr_number(self):
        picked = [n for n in range(1, 13) if score_sample.instruction('o/r', n, 'f' * 40, self.ledger)]
        self.assertEqual(picked, [4, 8, 12])

    def test_a_sent_back_pr_is_always_picked_and_a_merged_one_is_not(self):
        self.decide('o/r', 7, 'Send back')
        self.decide('o/r', 9, 'Merge')
        self.assertIn('sent it back', score_sample.instruction('o/r', 7, 'f' * 40, self.ledger))
        self.assertEqual(score_sample.instruction('o/r', 9, 'f' * 40, self.ledger), '')

    def test_the_line_names_the_role_file_and_starts_nothing(self):
        line = score_sample.instruction('o/r', 4, 'abcdef123456' + '0' * 28, self.ledger)
        self.assertIn('sdlc/roles/score.md', line)
        self.assertIn('abcdef123', line)


class Append(unittest.TestCase):
    def run_append(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / 'scores.jsonl'
        done = subprocess.run(
            [str(APPEND)], input=text, capture_output=True, text=True, env={**os.environ, 'SF_SCORES': str(target)}, check=False
        )
        return done, target

    def test_a_good_line_is_appended_with_a_time_and_no_complaint(self):
        done, target = self.run_append(json.dumps(GOOD))
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        row = json.loads(target.read_text().splitlines()[0])
        self.assertEqual(row['task'], 'task_x')
        self.assertIn('at', row)

    def test_a_bad_score_is_written_and_named(self):
        bad = dict(GOOD, scores=dict(GOOD['scores'], tests={'score': 9, 'why': ''}))
        done, target = self.run_append(json.dumps(bad))
        self.assertEqual(done.returncode, 0)
        self.assertIn('tests: score 9', done.stderr)
        self.assertEqual(len(target.read_text().splitlines()), 1)

    def test_text_that_is_not_json_is_refused_and_nothing_is_written(self):
        done, target = self.run_append('five lines of prose')
        self.assertEqual(done.returncode, 1)
        self.assertFalse(target.exists())


if __name__ == '__main__':
    unittest.main()
