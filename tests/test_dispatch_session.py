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


if __name__ == '__main__':
    unittest.main()
