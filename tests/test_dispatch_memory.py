"""#567, ADR 0023: a task's memory lives in the issue and git. `dispatch state` writes the state comment; a primary thread that is gone
is replaced by a fresh session briefed only from the issue, its state comments, the PR and git; a gate without a state comment shows in
`dispatch status`."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import fmt, ledger  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch, issue, worker_block  # noqa: E402

PRIMARY = 'ctx_abc123def456'
STATE = ledger.STATE_MARK + '\nState at grill, 2026-12-04.\nDecided: "Go, CSV only"\nDone: design doc approved\nNext: build the export button\nNotes: keep the header sticky'


def state_comment(n=60):
    return {'body': STATE, 'url': f'https://x/issues/7#issuecomment-{n}'}


class StateCommand(Dispatch):
    def test_state_writes_one_comment_with_decided_done_next_and_notes(self):
        self.seed(issue())
        done = self.run_cli('state', f'{REPO}#7', '--at', 'grill', '--decided', '"Go, CSV only"', '--done', 'design doc approved',
                            '--next', 'build the export button', '--notes', 'keep the header sticky')
        self.assertEqual(done.returncode, 0, done.stderr)
        body = self.calls('gh', 'issue', 'comment')[-1][-1]
        self.assertTrue(body.startswith(ledger.STATE_MARK))
        for part in ('State at grill', 'Decided: "Go, CSV only"', 'Done: design doc approved', 'Next: build the export button',
                     'Notes: keep the header sticky'):
            self.assertIn(part, body)

    def test_state_without_decided_done_or_next_is_refused(self):
        self.seed(issue())
        done = self.run_cli('state', f'{REPO}#7', '--at', 'grill', '--decided', 'x')
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.calls('gh', 'issue', 'comment'), [])

    def test_parse_reads_the_state_comments_in_order(self):
        task = ledger.parse_task(REPO, issue(extra=[state_comment()]))
        self.assertEqual([s['at'] for s in task.states], ['grill'])
        self.assertIn('build the export button', task.states[0]['text'])


class StatusReportsMissingStateComments(Dispatch):
    def test_an_approved_gate_without_a_state_comment_is_reported_and_the_block_stays_readable(self):
        self.seed(issue(step='build', labels=['approved:grill']))
        out = self.run_cli('status').stdout
        self.assertIn('State comment missing at the grill gate', out)
        self.assertEqual(fmt.check(out.strip()), [])

    def test_a_gate_with_its_state_comment_is_not_reported(self):
        self.seed(issue(step='build', labels=['approved:grill'], extra=[state_comment()]))
        self.assertNotIn('State comment missing', self.run_cli('status').stdout)


class ColdResume(Dispatch):
    """The implementor is deleted mid-way: the task resumes cold from the issue alone and reaches the same next step (ADR 0023, 0024)."""

    def task(self, deleted):
        self.seed(issue(step='build', labels=['approved:grill'], extra=[state_comment(), worker_block((PRIMARY, 'build', 'started'))]))
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'deleted': [PRIMARY] if deleted else [], 'workers': {
            PRIMARY: {'dispatchId': PRIMARY, 'runId': 'run_0123456789ab', 'state': 'ready', 'stage': 'input_accepted',
                      'liveness': 'live', 'terminal': 'term_1'}}}
        self.state_file.write_text(json.dumps(db))

    def brief(self):
        start = self.starts()[0]
        return Path(start[start.index('--spec-file') + 1]).read_text()

    def test_warm_and_cold_reach_the_same_next_step(self):
        self.task(deleted=False)
        warm = [a['action'] for a in self.actions(self.run_cli('tick'))]
        self.task(deleted=True)
        cold = self.run_cli('tick')
        self.assertEqual(cold.returncode, 0, cold.stderr)
        self.assertEqual(warm, ['resume-worker'])
        self.assertEqual([(a['action'], a.get('why')) for a in self.actions(cold)], [('start-worker', 'cold')])
        self.assertEqual(self.calls('orca', 'orchestration', 'send'), [])

    def test_the_cold_brief_comes_from_the_issue_state_comments_the_pr_and_git_only(self):
        self.task(deleted=True)
        self.run_cli('tick')
        brief = self.brief()
        self.assertIn('previous session for this role is gone', brief)
        self.assertIn('one implementor', brief)
        self.assertIn(f'gh issue view 7 -R {REPO} --comments', brief)
        self.assertIn('Next: build the export button', brief)      # the latest state comment, verbatim
        self.assertIn('https://x/pull/9', brief)
        self.assertIn('git log', brief)
        self.assertNotIn('session file', brief.replace('no session file', ''))

    def test_the_fresh_session_is_the_new_primary_thread_and_keeps_what_was_reported_done(self):
        self.task(deleted=True)
        self.run_cli('tick')
        comment = next(c['body'] for c in self.db()['issues'][0]['comments'] if ledger.WORKERS_MARK in c['body'])
        refs = json.loads(comment.split('```json\n')[1].split('\n```')[0])['workers']
        self.assertEqual(len(refs), 1)
        self.assertNotEqual(refs[0]['dispatch'], PRIMARY)
        again = self.run_cli('tick')                  # the new thread was told about the step in its brief: nothing more to send
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'])



class VerifierCountsItsRounds(unittest.TestCase):
    def test_the_verifier_brief_and_resume_message_call_verify_failed(self):
        from dispatcher import workers
        task = ledger.parse_task(REPO, issue(step='verify'))
        for text in (workers.brief(task, 'verifier', 'verify'), workers.message(task, 'verify', 'verifier')):
            self.assertIn('dispatch verify-failed', text)
        self.assertNotIn('verify-failed', workers.brief(task, 'build', 'build'))


if __name__ == '__main__':
    unittest.main()
