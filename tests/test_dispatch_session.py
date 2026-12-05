"""`dispatch session "<owner request>"` (owner, 5 Dec 2026): walkthroughs, deep dives and research are one worker in GOD's own chat Run, briefed
in his words and opened for him at once; no issue, steps or gates. Its page opens in his Chrome with `dispatch session-open`."""

import json
import unittest

from tests.test_dispatch_tracer import Dispatch


class Session(Dispatch):
    def test_one_worker_in_the_callers_run_with_the_owners_words_opened_for_him(self):
        self.seed()
        done = self.run_cli('session', 'Walk me through how carehub syncs orders, I want to see where it stalls')
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        [start] = self.starts()
        self.assertNotIn('--run', start)                  # GOD's chat Run, never the dispatcher's
        from pathlib import Path
        brief = Path(start[start.index('--spec-file') + 1]).read_text()
        self.assertIn('> Walk me through how carehub syncs orders, I want to see where it stalls', brief)
        self.assertIn(f'session-open {out["id"]}', brief)
        self.assertIn('step:grill', brief)                # what comes out of it becomes a product task
        self.assertTrue(out['opened'])
        self.assertTrue(self.calls('orca', 'terminal', 'switch'))
        self.assertEqual(self.calls('gh'), [])             # no issue, no labels, no gates
        log = [json.loads(l) for l in (self.home / 'sessions.jsonl').read_text().splitlines()]
        self.assertEqual(log[0]['dispatch'], out['dispatch'])

    def test_its_page_opens_in_chrome(self):
        self.seed()
        sid = json.loads(self.run_cli('session', 'Research how peers price per seat').stdout)['id']
        done = self.run_cli('session-open', sid, '--url', 'http://localhost:4317/?t=x')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(any('localhost:4317' in ' '.join(c) for c in self.calls('open')))
        self.assertEqual(self.run_cli('session-open', 'snope', '--url', 'http://x').returncode, 1)

    def test_file_change_files_a_step_grill_issue_linked_to_the_session(self):
        self.seed()
        sid = json.loads(self.run_cli('session', 'Deep dive on the checkout flow').stdout)['id']
        shot = self.root / 'shot.png'
        shot.write_bytes(b'png')
        done = self.run_cli('file-change', 'Make the Pay button sticky on mobile', '--repo', 'acme/app', '--from', sid, '--file', str(shot))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.strip().startswith('https://'))
        [made] = self.db()['issues']
        self.assertEqual([l['name'] for l in made['labels']], ['step:grill'])
        self.assertIn('Make the Pay button sticky on mobile', made['body'])
        self.assertIn(f'GOD session {sid} ("Deep dive on the checkout flow")', made['body'])
        self.assertIn(str(shot.resolve()), made['body'])

    def test_the_session_brief_says_changes_go_through_file_change(self):
        self.seed()
        self.run_cli('session', 'Explain the sync')
        [start] = self.starts()
        from pathlib import Path
        brief = Path(start[start.index('--spec-file') + 1]).read_text()
        self.assertIn('bin/dispatch file-change', brief)
        self.assertIn('never an edit you push', brief)


if __name__ == '__main__':
    unittest.main()
