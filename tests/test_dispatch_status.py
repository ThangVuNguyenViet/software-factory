"""#522: the launchd timer and `dispatch status`, driven through bin/dispatch with fake gh, orca and launchctl on PATH."""
import json
import plistlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import fmt  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch, issue  # noqa: E402

FAKE_LAUNCHCTL = '#!/usr/bin/env python3\nimport json, os, sys\ns=os.environ["FAKE_STATE"]; d=json.load(open(s)); d["calls"].append(["launchctl"]+sys.argv[1:]); json.dump(d, open(s,"w"))\n'


class StatusAndTimer(Dispatch):
    def setUp(self):
        super().setUp()
        (self.bin / 'launchctl').write_text(FAKE_LAUNCHCTL)
        (self.bin / 'launchctl').chmod(0o755)
        self.agents = self.root / 'LaunchAgents'

    def plist(self):
        return plistlib.loads((self.agents / 'com.software-factory.dispatch.plist').read_bytes())

    def test_install_writes_a_plist_that_ticks_at_login_and_every_ten_minutes(self):
        self.seed()
        done = self.run_cli('launchd', 'install', '--plist-dir', str(self.agents))
        self.assertEqual(done.returncode, 0, done.stderr)
        p = self.plist()
        self.assertTrue(p['RunAtLoad'])
        self.assertEqual(p['StartInterval'], 600)
        self.assertEqual(Path(p['ProgramArguments'][1]).name, 'dispatch')
        self.assertEqual(p['ProgramArguments'][-1], 'ensure-loop')    # it keeps the Orca terminal loop alive (dispatcher/host.py)
        self.assertEqual(self.calls('launchctl', 'bootstrap')[0][3], str(self.agents / 'com.software-factory.dispatch.plist'))

    def test_install_twice_leaves_one_plist(self):
        self.seed()
        for _ in range(2):
            self.assertEqual(self.run_cli('launchd', 'install', '--plist-dir', str(self.agents)).returncode, 0)
        self.assertEqual(len(list(self.agents.glob('*.plist'))), 1)

    def test_uninstall_unloads_and_removes_it_and_is_safe_to_repeat(self):
        self.seed()
        self.run_cli('launchd', 'install', '--plist-dir', str(self.agents))
        self.assertEqual(self.run_cli('launchd', 'uninstall', '--plist-dir', str(self.agents)).returncode, 0)
        self.assertEqual(list(self.agents.glob('*.plist')), [])
        self.assertTrue(self.calls('launchctl', 'bootout'))
        again = self.run_cli('launchd', 'uninstall', '--plist-dir', str(self.agents))
        self.assertEqual((again.returncode, again.stdout.strip()), (0, 'not installed'))

    def test_status_shows_each_task_step_machine_and_what_it_waits_on_and_passes_fmt_check(self):
        self.seed(issue(7, step='grill'), issue(8, step='build', labels=['approved:grill'], title='Fix the header'))
        self.run_cli('tick')                      # starts the build worker on 8
        done = self.run_cli('status')
        self.assertEqual(done.returncode, 0, done.stderr)
        blocks = done.stdout.strip().split('\n\n')
        self.assertEqual(len(blocks), 2)
        self.assertRegex(blocks[0], r'Step: grill\. Machine: (brother-vm|local)\.')     # placement follows dispatcher.yaml's capacities
        self.assertIn('Waiting on: the grill thread has not said its page is up (dispatch grill-ready).', blocks[0])
        self.assertRegex(blocks[1], r'Step: build\. Machine: (brother-vm|local)\.')
        self.assertIn('Waiting on: the build worker to finish.', blocks[1])
        self.assertIn(f'Refs: {REPO}#8, ctx_abc123def457', blocks[1])
        for b in blocks:
            self.assertEqual(fmt.check(b), [], b)

    def test_status_with_nothing_open(self):
        self.seed()
        self.assertEqual(self.run_cli('status').stdout.strip(), 'No open tasks.')

    def test_status_still_passes_with_a_long_title(self):
        self.seed(issue(7, title='Make the export button work for every table in the workspace, including the ones people have '
                                  'pinned to the sidebar, with the same column order as the screen and a stable file name'))
        for b in self.run_cli('status').stdout.strip().split('\n\n'):
            self.assertEqual(fmt.check(b), [], b)


class FmtCheck(unittest.TestCase):
    def test_flags_the_known_failures(self):
        self.assertTrue(fmt.check('Do (1) this and (2) that.'))
        self.assertTrue(fmt.check(' '.join(['word'] * 61)))
        self.assertTrue(fmt.check('\n'.join(f'- a{i}' for i in range(6))))
        self.assertTrue(fmt.check('See ctx_abc123def456 for it.'))
        self.assertTrue(fmt.check('Look at ~/review-staging/x/index.html now.'))
        self.assertTrue(fmt.check('Commit e616db9 broke it.'))

    def test_passes_a_card_with_ids_on_the_refs_line(self):
        self.assertEqual(fmt.check('Merged.\n- one\n- two\nRefs: ctx_abc123def456, ~/x/y, e616db9'), [])


if __name__ == '__main__':
    unittest.main()
