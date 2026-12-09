"""sf#877 repro: the 8 Dec stop report of GOD's ad hoc worker ctx_f12c60bf0848 (no dispatcher task owns it) through bin/dispatch event."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.test_dispatch_fixes import Fixes  # noqa

REAL = '''──── From: STRUCTWORKER_BE92A5E6-8FEB-4387-B8B5-0E130F548BD6 (structworker_be92a5e6-8feb-4387-b8b5-0e130f548bd6) [HIGH] (escalation) ────
Subject: Worker stopped without reporting
Worker structworker_be92a5e6-8feb-4387-b8b5-0e130f548bd6 ended its turn without sending worker_done for task "Goal: get the open PRs in Braise-Lab/carehub and ThangVuNguyenViet/software-f..." (task_de57dfc27e4a).
The Dispatch is still open. Answer it with your Orca CLI's `orchestration send --to dispatch:ctx_f12c60bf0848 --subject "<topic>" --body "<guidance>"`, retry it, or stop the worker.
If it is idle on purpose, leave it: its later idle turns are not reported until you write to it.
Last output:
Waiting on the background check runs (bg2 carehub, bg3 sf#876).
Full output: orchestration worker-read --dispatch ctx_f12c60bf0848
[Payload: {"taskId":"task_de57dfc27e4a","dispatchId":"ctx_f12c60bf0848","handle":"structworker_be92a5e6-8feb-4387-b8b5-0e130f548bd6","stopReason":"finished"}]
────────────────────────────────────────────────────────────
'''

class Repro(Fixes):
    def test_stop_of_a_worker_no_task_owns_files_no_fix_issue(self):
        self.started()
        done = self.run_stdin(REAL)
        print(done.stdout)
        self.assertEqual(self.fixes(), [], 'a stop of GOD\'s own ad hoc worker filed a factory fix issue')

if __name__ == '__main__':
    unittest.main(defaultTest='Repro')
