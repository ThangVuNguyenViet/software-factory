"""libexec/train_progress.py (sf#413): one line per merge-train stage in a known status file and a JSON beside it, and the same line as
the Session's progress note through `runpane sessions update` (never `runpane notify`, never a report), silent without runpane."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))

import train_progress

SESSION = '__orchestration_session_00000000-0000-0000-0000-000000000413__'


def fake_runpane(folder):
    """A runpane that records its argv and stdin, one JSON line per call."""
    log = folder / 'runpane.jsonl'
    path = folder / 'runpane'
    path.write_text(
        '#!/usr/bin/env python3\n'
        'import json, sys\n'
        f'open({str(log)!r}, "a").write(json.dumps({{"argv": sys.argv[1:], "stdin": sys.stdin.read()}}) + "\\n")\n'
        'print(json.dumps({"ok": True}))\n'
    )
    path.chmod(0o755)
    return path, log


class Progress(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runpane, self.log = fake_runpane(self.root)
        self.env = {'LOCAL_CI_DIR': str(self.root / 'state'), 'PANE_RUNPANE_BIN': str(self.runpane), 'LOCAL_CI_SESSION': SESSION}

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_each_stage_is_one_line_in_the_status_file_and_the_json_names_the_current_pr_and_stage(self):
        with mock.patch.dict(os.environ, self.env):
            progress = train_progress.Progress('o/r')
            progress.rebasing(3)
            progress.testing('train', 2, 3, 'tests', prs=[3, 8])
            progress.testing(8, 1, 3, 'lint', prs=[3, 8], bisect=True)
            progress.merged(3, 'a' * 40)
            progress.stopped(8, 'fails at tests')
        folder = self.root / 'state' / 'trains' / 'o__r'
        lines = [line.split(' ', 1)[1] for line in (folder / 'progress.txt').read_text().splitlines()]
        self.assertEqual(
            lines,
            [
                'rebasing #3',
                'testing train 2/3 tests (#3 #8)',
                'testing #8 1/3 lint (bisect: #3 #8)',
                f'merged #3 at {"a" * 9}',
                'stopped #8: fails at tests',
            ],
        )
        status = json.loads((folder / 'progress.json').read_text())
        self.assertEqual(
            (status['repo'], status['stage'], status['pr'], status['line']), ('o/r', 'stopped', 8, 'stopped #8: fails at tests')
        )
        self.assertEqual(status['why'], 'fails at tests')
        self.assertEqual([entry['line'] for entry in status['lines']], lines)
        self.assertTrue(status['at'].endswith('Z'))
        self.assertEqual(train_progress.current('o/r', env=self.env)['line'], 'stopped #8: fails at tests')

    def test_the_line_is_the_sessions_progress_note_never_a_notify_or_a_report(self):
        with mock.patch.dict(os.environ, self.env):
            train_progress.Progress('o/r').rebasing(3)
        calls = self.calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(calls[0]['argv'][:4], ['sessions', 'update', '--session', SESSION])
        self.assertEqual(json.loads(calls[0]['stdin']), {'nextAction': 'Merge train o/r: rebasing #3'})
        self.assertFalse([c for c in calls if c['argv'][0] in ('notify', 'report')])

    def test_the_session_is_the_callers_when_none_is_named(self):
        env = {k: v for k, v in self.env.items() if k != 'LOCAL_CI_SESSION'}
        with mock.patch.dict(os.environ, {**env, 'PANE_SESSION_DIR': f'/x/sessions/{SESSION}'}):
            os.environ.pop('LOCAL_CI_SESSION', None)
            os.environ.pop('PANE_ORCHESTRATION_SESSION_ID', None)
            train_progress.Progress('o/r').rebasing(3)
        self.assertEqual(self.calls()[0]['argv'][3], SESSION)

    def test_no_session_or_no_runpane_still_writes_the_files_and_says_nothing(self):
        for env in ({**self.env, 'LOCAL_CI_SESSION': ''}, {**self.env, 'PANE_RUNPANE_BIN': str(self.root / 'missing-runpane')}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                train_progress.Progress('o/r').rebasing(5)
                self.assertEqual(train_progress.current('o/r')['line'], 'rebasing #5')
        self.assertEqual(self.calls(), [])


if __name__ == '__main__':
    unittest.main()
