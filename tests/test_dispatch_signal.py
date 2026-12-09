"""sf#830 (carehub ADR-0020, carehub#1238 Q2, Q4, Q6): a signal ticket the night watch files is a settled bug. Driven through bin/dispatch
with the fake gh and orca of test_dispatch_tracer: intake settles it with no grill, at most 3 signal builds start per 24 hours per
repository with Serious first, "still firing" after the merge starts one more fix on the same ticket, and a second miss is a page for the
owner. Only the loop closes a signal ticket, so the dispatcher's merge leaves it open."""

import datetime
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import askpage, ledger, minute, signals  # noqa: E402
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

SIGNAL = ['night-watch', 'signal']


def ago(hours: float) -> str:
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)).strftime('%Y-%m-%dT%H:%M:%SZ')


def note(body: str, hours: float, n: int = 0) -> dict:
    return {'body': body, 'createdAt': ago(hours), 'url': f'https://x/issues/1#issuecomment-{900 + n}'}


def started(hours: float, n: int = 0) -> dict:
    """The comment the dispatcher writes when it starts a signal build."""
    return note(f'{signals.BUILD_MARK}\nSignal build started.', hours, n)


def body(tier: str) -> str:
    """The body the night watch writes (carehub services/night-watch/src/tickets.mjs, signalBody)."""
    return (f'Tier: {tier}\nWhat: TypeError in the reply worker\nKey: posthog:err-1\nRelease when filed: r-41\n'
            'Times in the last 24 hours: 9\nFirst seen: 2026-12-08T01:00:00Z\nUsual gap between occurrences: 40 minutes\n\n'
            'Stack:\n```\napps/api/src/reply.ts:88 sendReply\n```\n\n'
            'A settled bug (ADR-0020): reproduce in a failing test first; the PR says Refs #n, never Fixes #n.')


def queued(number: int, tier: str = 'Serious', labels=SIGNAL, comments=()) -> dict:
    """A signal ticket as the night watch files it: its two labels, no step label, no dispatcher comment."""
    return {'number': number, 'title': f'Night watch: posthog:err-{number}', 'body': body(tier),
            'labels': [{'name': name} for name in labels], 'comments': list(comments)}


class Intake(Dispatch):
    def step_of(self, number):
        steps = [name for name in self.labels(number) if name.startswith('step:')]
        return steps[0] if steps else None

    def test_a_signal_ticket_is_settled_at_intake_and_its_implementor_starts_never_a_grill(self):
        self.seed(queued(7))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue({'step:build', 'approved:grill'} <= self.labels(7), self.labels(7))
        self.assertEqual(self.started_names(), ['app-7-build'])
        task = ledger.parse_task(REPO, self.db()['issues'][0])
        self.assertIn('grill', task.approvals)          # the approval stands with its answer comment, not the label alone
        answers = [c['body'] for c in self.db()['issues'][0]['comments'] if c['body'].startswith('Approved grill by')]
        self.assertTrue(answers and 'ADR-0020' in answers[0], answers)

    def test_an_issue_with_only_one_of_the_two_labels_is_not_a_signal_ticket(self):
        self.seed(queued(7, labels=['signal']))
        self.run_cli('tick')
        self.assertEqual(self.labels(7), {'signal'})
        self.assertEqual(self.starts(), [])

    def test_at_most_three_start_and_serious_goes_before_degraded(self):
        self.seed(queued(7, 'Degraded'), queued(8, 'Degraded'), queued(9, 'Serious'), queued(10, 'Serious'))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(self.started_names()), ['app-10-build', 'app-7-build', 'app-9-build'])
        self.assertIsNone(self.step_of(8))              # the fourth waits in the queue, untouched
        again = self.run_cli('tick')
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIsNone(self.step_of(8))

    def test_builds_started_in_the_last_24_hours_count_and_older_ones_do_not(self):
        earlier = issue(number=5, step='build', labels=['approved:grill', *SIGNAL], body=body('Serious'),
                        comments=[block([worker('build', 'build')]), started(2, 1)])
        closed = {**queued(4, comments=[started(3, 2)]), 'closed': True}
        old = {**queued(3, comments=[started(30, 3)]), 'closed': True}
        self.seed(earlier, closed, old, queued(7), queued(8))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.step_of(7), 'step:build')
        self.assertIsNone(self.step_of(8))


class AfterTheMerge(Dispatch):
    def done_ticket(self, *history):
        return issue(step='done', labels=['approved:grill', 'approved:merge', *SIGNAL], body=body('Serious'),
                     comments=[block([worker('build', 'build', done=True)], {'pr': '12', 'review-page': '/tmp/page'}), *history])

    def test_the_dispatchers_merge_leaves_a_signal_ticket_open_for_the_loop(self):
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge', *SIGNAL], body=body('Serious'),
                        comments=[block([], {'pr': '12', 'review-page': '/tmp/page'})]), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])
        self.assertIn('step:done', self.labels())
        self.assertFalse(self.db()['issues'][0].get('closed'))

    def test_still_firing_starts_one_more_fix_on_the_same_ticket_and_the_owner_merges_it_again(self):
        self.seed(self.done_ticket(started(60, 1), note('Still firing: 14 times in the 24-hour watch window on release r-42.', 1, 2)),
                  prs={'12': {**pr(), 'state': 'MERGED'}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('step:build', self.labels())
        task = ledger.parse_task(REPO, self.db()['issues'][0])
        self.assertNotIn('pr', task.artifacts)                    # the merged PR is history; the new fix is a new PR
        self.assertNotIn('merge', task.approvals)                 # the owner's Merge of the first fix does not merge the second
        told = self.calls('orca', 'orchestration', 'send') + self.starts()
        self.assertEqual(len(told), 1, done.stdout)
        self.assertFalse(self.db()['issues'][0].get('closed'))

    def test_a_reopened_ticket_gets_a_fix_too(self):
        self.seed(self.done_ticket(started(200, 1), note('The error came back after this ticket was closed.\n\n' + body('Serious'), 1, 2)),
                  prs={'12': {**pr(), 'state': 'MERGED'}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('step:build', self.labels())

    def test_a_second_miss_goes_to_the_owner_as_a_page_and_starts_nothing(self):
        self.seed(self.done_ticket(started(80, 1), note('Still firing: 14 times.', 50, 2), started(49, 3),
                                   note('Still firing: 6 times.', 1, 4)),
                  prs={'12': {**pr(), 'state': 'MERGED'}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(ledger.STOPPED, self.labels())
        self.assertIn('step:done', self.labels())
        self.assertEqual(self.starts() + self.calls('orca', 'orchestration', 'send'), [])
        asks = [a for a in askpage.all_asks(self.home) if a['kind'] == 'stopped' and a['task'] == f'{REPO}#7']
        self.assertEqual(len(asks), 1)
        again = self.run_cli('tick')                              # it stays with the owner: no third fix on its own
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.starts() + self.calls('orca', 'orchestration', 'send'), [])


    def test_a_rework_cap_send_back_during_the_second_fix_still_leaves_the_second_miss_to_the_owner(self):
        # critic on PR 899: the owner's Send back on a rework-cap page is not his Send back on the second-miss page
        self.seed(self.done_ticket(started(80, 1), note('Still firing: 14 times.', 50, 2), started(49, 3),
                                   note(ledger.RESET, 30, 4), note('Still firing: 6 times.', 1, 5)),
                  prs={'12': {**pr(), 'state': 'MERGED'}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(ledger.STOPPED, self.labels())
        self.assertEqual(self.starts() + self.calls('orca', 'orchestration', 'send'), [])


# what the night watch writes on a signal ticket whose fix stalled before production (carehub services/night-watch/src/releases.mjs)
STALLED = ('Night watch: PR #12 merged 7 hours ago and is not on production. Production runs r-41 (deployed 2026-12-08T01:00:00Z). '
           'Signal tickets: #7.\n\nThe owner has been told. This ticket stays stuck until a release with the fix runs on production.')


class ReleaseStalled(Dispatch):
    """sf#898 (carehub#1238 Q5): the night watch labels a signal ticket release-stalled while its merged fix is not on production, and
    takes the label off once it is. The dispatcher shows the task stuck in Needs you and on its status while the label is there, with the
    night watch's latest comment as the why, and starts nothing for it."""
    KEY = f'release-stalled:{REPO}#7'

    def ticket(self, labels=('release-stalled',)):
        return issue(step='done', labels=['approved:grill', 'approved:merge', *SIGNAL, *labels], body=body('Serious'),
                     comments=[block([worker('build', 'build', done=True)], {'pr': '12', 'review-page': '/tmp/page'}), started(9, 1),
                               note('Night watch: Release r-40 failed on production. It carries PR #11. Signal tickets: #7.', 30, 2),
                               note(STALLED, 1, 3)])

    def opens(self, items=()):
        return [op for op in self.minute(items) if op['op'] == 'open' and op['key'] == self.KEY]

    def minute(self, items=()):
        return minute.plan(list(items), minute.pages(self.home), {}, minute.sent(self.home))

    def test_a_labelled_ticket_is_stuck_in_needs_you_and_on_status_with_the_night_watchs_latest_word(self):
        self.seed(self.ticket(), prs={'12': {**pr(), 'state': 'MERGED'}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        opens = self.opens()
        self.assertEqual(len(opens), 1, self.minute())
        self.assertIn('Stuck', opens[0]['line'])
        self.assertIn('PR #12 merged 7 hours ago and is not on production', opens[0]['line'])
        self.assertNotIn('r-40', opens[0]['line'])              # the latest comment, not an older one
        self.assertEqual(self.starts() + self.calls('orca', 'orchestration', 'send'), [])     # the owner was told by the night watch
        shown = self.run_cli('status')
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn('Stuck', shown.stdout)
        self.assertIn('PR #12 merged 7 hours ago and is not on production', shown.stdout)

    def test_the_line_goes_when_the_night_watch_takes_the_label_off(self):
        self.seed(self.ticket(), prs={'12': {**pr(), 'state': 'MERGED'}})
        self.assertEqual(self.run_cli('tick').returncode, 0)
        self.assertEqual(len(self.opens()), 1)
        shown = [{'number': 5, 'status': 'needs_you', 'title': 'x', 'links': [{'kind': 'url', 'ref': self.opens()[0]['url']}]}]
        self.assertEqual(self.opens(shown), [])
        db = self.db()
        db['issues'][0]['labels'] = [l for l in db['issues'][0]['labels'] if l['name'] != 'release-stalled']
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.opens(shown), [])
        self.assertEqual([(o['op'], o['item']) for o in self.minute(shown)], [('close', '5')])
        shown = self.run_cli('status')
        self.assertNotIn('Stuck', shown.stdout)
        self.assertEqual(self.starts() + self.calls('orca', 'orchestration', 'send'), [])


if __name__ == '__main__':
    unittest.main()
