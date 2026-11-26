"""sf-improve-architecture (sf#378): an on-demand profile, outside the ticket loop, whose HTML report opens beside the run."""

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'arch-report'
PROFILES = ROOT / 'pane' / 'profiles'

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    log = os.environ['FAKE_LOG']
    args = [a for a in sys.argv[1:] if a != '--json']
    open(log, 'a').write(json.dumps(args) + '\\n')
    if args[:2] == ['todos', 'list']:
        print(json.dumps({'ok': True, 'todos': [{'ref': 'T-9', 'title': 'Architecture review of the inbox', 'state': 'open'}]}))
    elif args[:2] == ['panels', 'open']:
        if os.environ.get('FAKE_PANELS_FAIL'):
            print(json.dumps({'ok': False, 'error': {'message': 'the daemon is not running'}}))
            sys.exit(1)
        print(json.dumps({'ok': True, 'panelId': 'panel-1', 'filePath': args[args.index('--file') + 1]}))
    else:
        print(json.dumps({'ok': True}))
""")


class Report(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fake = self.root / 'runpane'
        self.fake.write_text(FAKE_RUNPANE)
        self.fake.chmod(0o755)
        self.log = self.root / 'log'

    def open(self, html, **env):
        report = self.root / 'architecture-review.html'
        if html is not None:
            report.write_text(html)
        env = {**os.environ, 'PANE_RUNPANE_BIN': str(self.fake), 'FAKE_LOG': str(self.log), 'PANE_SCRATCH_DIR': str(self.root), **env}
        return subprocess.run([str(STEP), 'open'], capture_output=True, text=True, env=env, check=False)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_a_finished_page_opens_beside_the_run_and_is_attached_to_the_todo(self):
        done = self.open('<!doctype html><html><body>' + 'candidate ' * 80 + '</body></html>')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        calls = self.calls()
        opened = next(c for c in calls if c[:2] == ['panels', 'open'])
        self.assertEqual(opened[opened.index('--file') + 1], str(self.root / 'architecture-review.html'))
        record = json.loads((self.root / 'page-opened.json').read_text())
        self.assertEqual((record['panelId'], record['page']), ('panel-1', str(self.root / 'architecture-review.html')))
        self.assertTrue(any(c[:3] == ['todos', 'attach', 'T-9'] for c in calls), calls)

    def test_a_missing_or_unfinished_report_fails_so_the_owner_is_asked(self):
        self.assertEqual(self.open(None).returncode, 1)
        self.assertEqual(self.open('<html></html>').returncode, 1)
        self.assertEqual(self.calls(), [])

    def test_a_report_pane_did_not_open_fails_the_run_with_a_note(self):
        done = self.open('<!doctype html><html><body>' + 'candidate ' * 80 + '</body></html>', FAKE_PANELS_FAIL='1')
        self.assertEqual(done.returncode, 1)
        self.assertFalse((self.root / 'page-opened.json').exists())
        (failed,) = [c for c in self.calls() if c[:1] == ['report']]
        self.assertEqual(failed[failed.index('--state') + 1], 'failed')
        self.assertIn('was not opened', failed[failed.index('--summary') + 1])


class Profile(unittest.TestCase):
    def test_it_is_a_task_of_its_own_and_no_ticket_loop_profile_names_it(self):
        for profile in PROFILES.glob('*.profile.yaml'):
            if profile.name != 'sf-improve-architecture.profile.yaml':
                self.assertNotIn('improve-codebase-architecture', profile.read_text(), profile.name)

    def test_the_report_is_opened_by_code(self):
        text = (PROFILES / 'sf-improve-architecture.profile.yaml').read_text()
        self.assertRegex(text, r'open:\n    run: .*arch-report" open')


if __name__ == '__main__':
    unittest.main()
