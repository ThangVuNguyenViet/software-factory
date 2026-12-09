"""The simple core's decide (ADR 0046), on the paths and rules of models/factory/Factory.tla: one state, one worker, an answer acts
once, every lease ends with release, a restart keeps the branch, and a merge only at the head the owner named with its checks green.
Random walks over every event check the rules on thousands of paths; the named tests are the model's paths a reader would ask about."""
import json
import random
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dispatcher import core  # noqa: E402
from dispatcher.core import Lease, Task  # noqa: E402


class World:
    """A task and its PR as the issue and GitHub would read them, moved only through core.decide."""

    def __init__(self):
        self.task = Task(repo='o/app', number=7, title='t', state='design', branch='factory/app-7', lease=Lease('ctx_0', 'design', 'factory/app-7'))
        self.leases = ['factory/app-7']
        self.starts, self.merged, self.merged_ok, self.ci = 0, False, False, {}

    def apply(self, event):
        effects = core.decide(self.task, event)
        t = self.task
        for e in effects:
            if e[0] == 'start':
                self.starts += 1
                if t.lease is not None and e[1] == 'build' and not any(x[0] in ('stop', 'release') for x in effects):
                    # a new worker while the old lease runs: only legal when the old worker already finished (done event)
                    pass
            if e[0] == 'merge':
                self.merged = True
                self.merged_ok = t.approved == t.head and self.ci.get(t.head) == 'green' and t.state == 'waiting-merge'
        new = core.after(t, effects)
        for e in effects:
            if e[0] == 'start':
                new = replace(new, lease=Lease(f'ctx_{self.starts}', e[1], new.branch or e[2]))
                self.leases.append(new.lease.branch)
            if e[0] == 'merge':
                new = core.after(new, core.decide(new, {'kind': 'merged'}))
        if event['kind'] == 'ci' and effects:
            self.ci[event['head']] = event['result']
        self.task = new
        return effects


def events(w: World, rnd: random.Random):
    t = w.task
    heads = ['h1', 'h2', 'h3']
    return [
        {'kind': 'worker-done', 'role': 'design', 'page': '/p'},
        {'kind': 'worker-done', 'role': 'build', 'pr': 5, 'head': rnd.choice(heads)},
        {'kind': 'answer', 'gate': rnd.choice(['spec', 'change', 'merge', 'back', 'hold']), 'head': rnd.choice(heads + [t.head])},
        {'kind': 'ci', 'head': rnd.choice(heads + [t.head]), 'result': rnd.choice(['green', 'red', 'stuck'])},
        {'kind': 'push', 'head': rnd.choice(heads)},
        {'kind': 'merge-ready'},
        {'kind': 'lease-expired', 'nudge': rnd.random() < .5},
        {'kind': 'merged'} if rnd.random() < .05 else {'kind': 'merge-ready'},
        {'kind': 'closed'} if rnd.random() < .05 else {'kind': 'merge-ready'},
    ]


class Rules(unittest.TestCase):
    def test_every_rule_holds_on_random_paths(self):
        for seed in range(3000):
            rnd = random.Random(seed)
            w = World()
            for _ in range(40):
                e = rnd.choice(events(w, rnd))
                effects = w.apply(e)
                labels = [x for x in effects if x[0] == 'label']
                self.assertLessEqual(len(labels), 1, (seed, e, effects))                          # OneState
                self.assertLessEqual(sum(x[0] == 'start' for x in effects), 1, (seed, e))          # OneWorker per event
                if w.task.state in ('done', 'stopped') and labels:
                    self.assertIsNone(w.task.lease, (seed, e, effects))                           # LeaseEnds
                if w.merged:
                    self.assertTrue(w.merged_ok, (seed, e, w.task))                                 # MergeSafe
                    break
            self.assertLessEqual(len(set(w.leases)), 1, seed)                                       # SameBranch

    def test_the_happy_path(self):
        w = World()
        self.assertEqual(w.apply({'kind': 'worker-done', 'role': 'design', 'page': '/spec'})[0], ('label', 'waiting-spec'))
        self.assertIn('start', [x[0] for x in w.apply({'kind': 'answer', 'gate': 'spec'})])
        self.assertEqual(w.task.state, 'build')
        w.apply({'kind': 'worker-done', 'role': 'build', 'pr': 5, 'head': 'h1'})
        self.assertEqual((w.task.state, w.task.pr, w.task.head), ('checks', 5, 'h1'))
        self.assertIn(('page', 'review'), w.apply({'kind': 'ci', 'head': 'h1', 'result': 'green'}))
        self.assertEqual(w.apply({'kind': 'merge-ready'}), [])                  # no Merge from the owner yet: nothing merges
        w.apply({'kind': 'answer', 'gate': 'merge', 'head': 'h1'})
        self.assertEqual(w.apply({'kind': 'merge-ready'})[0], ('merge', 5, 'h1'))
        self.assertTrue(w.merged_ok)

    def test_an_answer_that_arrives_twice_acts_once(self):
        w = World()
        w.apply({'kind': 'worker-done', 'role': 'design'})
        first = w.apply({'kind': 'answer', 'gate': 'spec'})
        self.assertEqual(w.apply({'kind': 'answer', 'gate': 'spec'}), [])
        self.assertEqual(sum(x[0] == 'start' for x in first), 1)

    def test_a_merge_for_an_old_head_never_merges_the_new_one(self):
        w = World()
        w.task = replace(w.task, state='waiting-merge', pr=5, head='h1', lease=None)
        w.ci['h1'] = 'green'
        w.apply({'kind': 'push', 'head': 'h2'})
        self.assertEqual(w.task.state, 'checks')
        w.apply({'kind': 'ci', 'head': 'h2', 'result': 'green'})
        w.apply({'kind': 'answer', 'gate': 'merge', 'head': 'h1'})
        self.assertEqual(w.apply({'kind': 'merge-ready'}), [])

    def test_stuck_ci_runs_our_own_checks_and_never_blocks(self):
        t = Task(repo='o/app', number=7, state='checks', pr=5, head='h1')
        self.assertEqual(core.decide(t, {'kind': 'ci', 'head': 'h1', 'result': 'stuck'}), [('checks', 'h1')])
        self.assertEqual(core.ci_result({'statusCheckRollup': []}, 'h1', 0), 'stuck')
        self.assertEqual(core.ci_result({'statusCheckRollup': [{'status': 'QUEUED', 'startedAt': '2026-12-09T00:00:00Z'}]}, 'h1',
                                        core._epoch('2026-12-09T01:00:00Z')), 'stuck')
        self.assertIsNone(core.ci_result({'statusCheckRollup': [{'status': 'IN_PROGRESS', 'startedAt': '2026-12-09T00:00:00Z'}]}, 'h1',
                                         core._epoch('2026-12-09T00:10:00Z')))
        ours = {'statusCheckRollup': [{'conclusion': 'CANCELLED'}],
                'comments': [{'body': '<!-- factory-checks-started {"head": "h1"} -->'}]}
        self.assertIsNone(core.ci_result(ours, 'h1', 0))
        ours['comments'].append({'body': '<!-- factory-checks {"head": "h1", "ok": true} -->'})
        self.assertEqual(core.ci_result(ours, 'h1', 0), 'green')
        self.assertEqual(core.ci_result(ours, 'h2', 0), 'stuck')       # our check names its head; a new head is checked again

    def test_rework_cap_stops_and_releases(self):
        t = Task(repo='o/app', number=7, state='checks', pr=5, head='h1', reworks=core.MAX_REWORK, lease=Lease('c', 'build', 'b'))
        effects = core.decide(t, {'kind': 'ci', 'head': 'h1', 'result': 'red'})
        self.assertEqual(effects[0], ('label', 'stopped'))
        self.assertIn(('release',), effects)

    def test_a_lost_worker_gets_one_nudge_then_a_new_worker_on_the_same_branch(self):
        t = Task(repo='o/app', number=7, state='build', branch='factory/app-7', lease=Lease('ctx_1', 'build', 'factory/app-7'))
        nudge = core.decide(t, {'kind': 'lease-expired', 'nudge': True})
        self.assertEqual(nudge[0], ('nudge', 'ctx_1'))
        self.assertEqual(core.decide(core.after(t, nudge), {'kind': 'lease-expired', 'nudge': True}), [])
        restart = core.decide(t, {'kind': 'lease-expired'})
        self.assertEqual([x[0] for x in restart], ['stop', 'start'])
        self.assertEqual(restart[1][2], 'factory/app-7')

    def test_the_issue_is_the_store(self):
        c = [{'body': core.record('lease', dispatch='ctx_1', role='design', branch='')},
             {'body': core.record('done', role='design', page='/p')},
             {'body': core.record('move', to='waiting-spec', because='design done')},
             {'body': core.record('answer', gate='spec', head='')}]
        t = core.parse('o/app', {'number': 7, 'labels': [{'name': 'state:waiting-spec'}], 'comments': c, 'state': 'OPEN'})
        self.assertEqual(t.state, 'waiting-spec')
        self.assertEqual([e['kind'] for e in t.events], ['answer'])     # the done before the move was acted on already
        self.assertIsNone(core.parse('o/app', {'number': 8, 'labels': [{'name': 'bug'}]}))
        self.assertEqual(json.loads(core.RECORD.search(c[0]['body']).group(1))['dispatch'], 'ctx_1')


    def test_a_worker_that_recorded_done_is_never_restarted(self):
        """The done record is the event; a settled worker that recorded it is finished, not lost (proof run, 9 Dec 2026: a done record
        read as kind 'done' started a second worker on six tasks)."""
        c = [{'body': core.record('lease', dispatch='ctx_1', role='build', branch='b')},
             {'body': core.record('done', role='build', pr=4, head='h1')}]
        t = core.parse('o/app', {'number': 1, 'labels': [{'name': 'state:build'}], 'comments': c, 'state': 'OPEN'})
        ev = core.events_of(t, 0, pr=lambda repo, n: {}, worker=lambda lease: {'gone': False, 'settled': True, 'idle': 0})
        self.assertEqual([e['kind'] for e in ev], ['worker-done', 'merge-ready'])
        effects = [x for e in ev for x in core.decide(t, e)]
        self.assertNotIn('start', [x[0] for x in effects])
        self.assertEqual(effects[0], ('label', 'checks'))


    def test_review_notes_keep_their_nested_fences(self):
        from dispatcher import pageserver
        body = 'Closes #1\n\n```system.md\n# Subtract\n\n```mermaid\nflowchart LR\n  a --> b\n```\n```\nafter'
        self.assertEqual(pageserver.system_notes(body), '# Subtract\n\n```mermaid\nflowchart LR\n  a --> b\n```')
        self.assertEqual(pageserver.system_notes(body.replace('```system.md', '````system.md').replace('```\nafter', '````\nafter')),
                         '# Subtract\n\n```mermaid\nflowchart LR\n  a --> b\n```')
        self.assertEqual(pageserver.system_notes('no notes'), '')


    def test_a_conflict_goes_back_to_build_and_the_merge_carries_to_the_fixed_head(self):
        t = Task(repo='o/app', number=7, state='waiting-merge', pr=5, head='h1', approved='h1', reworks=core.MAX_REWORK)
        effects = core.decide(t, {'kind': 'conflict'})
        self.assertEqual(effects[0], ('label', 'build'))                    # no stop at the rework cap: a conflict is no rework
        t = replace(core.after(t, effects), carry='h1')
        t = core.after(t, core.decide(t, {'kind': 'worker-done', 'role': 'build', 'pr': 5, 'head': 'h2'}))
        self.assertEqual((t.state, t.head, t.approved), ('checks', 'h2', 'h2'))
        self.assertEqual(core.decide(t, {'kind': 'merge-ready'}), [])        # its checks still run first
        t = core.after(t, core.decide(t, {'kind': 'ci', 'head': 'h2', 'result': 'green'}))
        self.assertEqual(core.decide(t, {'kind': 'merge-ready'}), [('merge', 5, 'h2')])


    def test_a_merge_that_closes_the_issue_is_done_not_stopped(self):
        """Proof run, 9 Dec 2026: the merge's "Closes #5" closed the issue, and the closed issue was read first, so a merged task stopped."""
        t = Task(repo='o/app', number=5, state='waiting-merge', pr=10, head='h1', open=False)
        ev = core.events_of(t, 0, pr=lambda repo, n: {'mergedAt': '2026-12-09T04:13:06Z'}, worker=None)
        self.assertEqual(ev[0]['kind'], 'merged')
        self.assertEqual(core.decide(t, ev[0])[0], ('label', 'done'))


    def test_the_last_move_is_the_state_whatever_the_label_says(self):
        c = [{'body': core.record('move', to='build', because='conflict')}, {'body': core.record('carry', head='h1')}]
        t = core.parse('o/app', {'number': 9, 'labels': [{'name': 'state:waiting-merge'}], 'comments': c, 'state': 'OPEN'})
        self.assertEqual((t.state, t.carry), ('build', 'h1'))


if __name__ == '__main__':
    unittest.main()
