"""Stacked PRs (ADR 0028; owner, 6 Dec 2026): a blocked ticket starts when its blocker's PR is ready, not merged, on the blocker's branch;
the stack keeps itself current; the owner merges bottom-up."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import ledger, stack, workers  # noqa: E402

REPO = 'o/carehub'


def task(n, step='build', body='', artifacts=None, seen=''):
    return ledger.Task(id=f'{REPO}#{n}', repo=REPO, number=n, title=f'T{n}', body=body, step=step, ui=False, approvals=frozenset(),
                       artifacts=dict(artifacts or {}), seen=seen)


class FakeGh:
    def __init__(self, prs=None, issues=None, native=None):
        self.prs, self.issues, self.native, self.calls = prs or {}, issues or {}, native, []

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] == 'api':
            if self.native is None:
                raise RuntimeError('404')
            return json.dumps(self.native)
        if args[:2] == ('pr', 'view'):
            return json.dumps(self.prs[args[2]])
        if args[:2] == ('issue', 'view'):
            return self.issues.get(f'{args[4]}#{args[2]}', 'OPEN')
        if args[:2] == ('pr', 'edit'):
            return ''
        raise AssertionError(args)


BLOCKED = '## What to build\n\nThe inbox.\n\n## Blocked by\n\n- #10\n\n## Acceptance criteria\n\n- [ ] works'


class Edges(unittest.TestCase):
    def test_the_blocked_by_section_names_the_blockers(self):
        self.assertEqual(stack.from_body(task(11, body=BLOCKED)), [f'{REPO}#10'])
        self.assertEqual(stack.from_body(task(11, body='## Blocked by\n\nNone (can start immediately)')), [])
        self.assertEqual(stack.from_body(task(11, body='## Blocked by\n\n- o/other#3\n- https://github.com/o/x/issues/4')),
                         ['o/other#3', 'o/x#4'])
        self.assertEqual(stack.from_body(task(11, body='Fixes #9 in the text\n\n## Notes\n- #8')), [])

    def test_githubs_own_links_win_over_the_section(self):
        gh = FakeGh(native=[{'url': f'https://api.github.com/repos/{REPO}/issues/12', 'state': 'open'}])
        self.assertEqual(stack.blockers(task(11, body=BLOCKED), gh), [f'{REPO}#12'])
        self.assertEqual(stack.blockers(task(11, body=BLOCKED), FakeGh()), [f'{REPO}#10'])


class Plan(unittest.TestCase):
    def test_a_ticket_waits_while_its_blocker_is_still_being_built(self):
        p = stack.plan(task(11, body=BLOCKED), [task(10, step='build', artifacts={'pr': '20'}), task(11, body=BLOCKED)], FakeGh())
        self.assertEqual(p.kind, 'wait')
        self.assertIn(f'{REPO}#10 (at build)', p.why)

    def test_it_starts_stacked_when_the_blocker_is_ready_not_merged(self):
        gh = FakeGh(prs={'20': {'headRefName': 'me/carehub-10-build', 'headRefOid': 'a' * 40, 'state': 'OPEN'}})
        p = stack.plan(task(11, body=BLOCKED), [task(10, step='merge-gate', artifacts={'pr': 'https://x/pull/20'})], gh)
        self.assertEqual((p.kind, p.on, p.branch, p.pr), ('stack', f'{REPO}#10', 'me/carehub-10-build', '20'))

    def test_a_closed_blocker_or_none_starts_on_main(self):
        self.assertEqual(stack.plan(task(11, body=BLOCKED), [], FakeGh(issues={f'{REPO}#10': 'CLOSED'})).kind, 'main')
        self.assertEqual(stack.plan(task(11), [], FakeGh()).kind, 'main')

    def test_the_stacked_brief_and_start_use_the_base_branch(self):
        t = task(11, artifacts=stack.artifacts(stack.Plan('stack', on=f'{REPO}#10', branch='me/b', head='a' * 40, pr='20')))
        self.assertIn('--base me/b', stack.brief(t))
        self.assertIn('origin/me/b', stack.brief(t))
        self.assertIn('stacked on', workers.brief(t, 'build', 'build'))


class Upkeep(unittest.TestCase):
    def stacked(self, **more):
        return task(11, step='verify', artifacts={'pr': '21', 'stack-on': f'{REPO}#10', 'stack-base': 'me/b', 'stack-base-head': 'a' * 40,
                                                   'stack-base-pr': '20', **more})

    def test_a_merged_base_retargets_the_pr_to_main_once(self):
        gh = FakeGh(prs={'20': {'headRefOid': 'a' * 40, 'state': 'MERGED'}})
        up = stack.upkeep(self.stacked(), [], gh)
        self.assertEqual(up.kind, 'retarget')
        self.assertIn(('pr', 'edit', '21', '-R', REPO, '--base', 'main'), gh.calls)
        self.assertIn('Merge origin/main', up.text)
        self.assertEqual(stack.upkeep(self.stacked(**up.artifacts), [], gh).kind, 'none')

    def test_a_moved_base_head_tells_the_implementor_to_merge_it_once_per_head(self):
        gh = FakeGh(prs={'20': {'headRefOid': 'b' * 40, 'state': 'OPEN'}})
        up = stack.upkeep(self.stacked(), [], gh)
        self.assertEqual(up.kind, 'rebase')
        self.assertIn('origin/me/b', up.text)
        self.assertEqual(stack.upkeep(self.stacked(**up.artifacts), [], gh).kind, 'none')

    def test_the_owner_merges_bottom_up(self):
        base = task(10, step='merge-gate')
        self.assertIn('merge that one first', stack.merge_waits(self.stacked(), [base]))
        self.assertIsNone(stack.merge_waits(self.stacked(), []))
        self.assertIsNone(stack.merge_waits(self.stacked(**{'stack-retargeted': '1'}), [base]))

    def test_a_waiting_task_is_looked_at_again_when_its_blocker_changes(self):
        t = task(11, body=BLOCKED)
        self.assertNotEqual(stack.fingerprint_part(t, [task(10, seen='a')]), stack.fingerprint_part(t, [task(10, seen='b')]))


sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_tracer import Dispatch, issue as tracer_issue  # noqa: E402
from test_dispatch_merge import block, worker as merge_worker  # noqa: E402


class ThroughTheTick(Dispatch):
    def blocked(self):
        return tracer_issue(number=11, step='build', labels=['approved:grill'], body='## Blocked by\n\n- #10\n')

    def blocker(self, step):
        made = tracer_issue(number=10, step=step, labels=['approved:grill'], body='The base.')
        made['comments'].append(block([merge_worker('build', 'build')], {'pr': 'https://x/pull/20', 'review-page': '/tmp/p'}))
        return made

    def test_it_waits_while_the_blocker_builds_and_starts_stacked_once_ready(self):
        self.seed(self.blocker('build'), self.blocked(), prs={'20': {'head': 'a' * 40, 'files': ['a.py'], 'diff': '', 'branch': 'me/b'}})
        done = self.run_cli('tick')
        self.assertIn('blocked by', done.stderr + done.stdout)
        self.assertFalse([c for c in self.starts() if any('-11-' in x for x in c)])
        db = self.db()
        next(i for i in db['issues'] if i['number'] == 10)['labels'] = [{'name': 'step:merge-gate'}, {'name': 'approved:grill'}]
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick')
        start = [c for c in self.starts() if any('-11-' in x for x in c)]
        self.assertEqual(len(start), 1, self.starts())
        self.assertIn('origin/me/b', start[0][start[0].index('--base-branch') + 1])


if __name__ == '__main__':
    unittest.main()
