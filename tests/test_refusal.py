"""sf#881 (ADR 0043, docs/account-refusal-stop-design.md): the dispatcher's record of workers the AI account refused. A refused worker is
resumed every 15 minutes while the refusal lasts, and after 30 minutes its machine is one line on the owner's waiting list, gone when no
worker there waits any more. Times are passed in, as the tick passes its clock."""
import tempfile
import unittest
from pathlib import Path

from dispatcher import refusal

T0 = 1_765_174_680.0        # 8 Dec 2026, 06:18 UTC: sf#800's build on brother-vm refused
MIN = 60


class Refusal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def test_a_resume_is_due_every_15_minutes_and_not_before(self):
        refusal.note(self.state, 'brother-vm', 'ctx_c8fc4a004441', 'o/r#800', now=T0)
        self.assertEqual(refusal.due(self.state, now=T0 + 14 * MIN), [])
        self.assertEqual(refusal.due(self.state, now=T0 + 15 * MIN), ['ctx_c8fc4a004441'])
        refusal.resumed(self.state, 'ctx_c8fc4a004441', now=T0 + 15 * MIN)
        self.assertEqual(refusal.due(self.state, now=T0 + 29 * MIN), [])
        self.assertEqual(refusal.due(self.state, now=T0 + 30 * MIN), ['ctx_c8fc4a004441'])

    def test_after_30_minutes_one_line_per_machine_names_it_and_counts_its_tasks(self):
        refusal.note(self.state, 'brother-vm', 'ctx_c8fc4a004441', 'o/r#800', now=T0)
        refusal.note(self.state, 'brother-vm', 'ctx_b6f60caff046', 'o/c#1255', now=T0 + 6 * MIN)
        refusal.note(self.state, 'local', 'ctx_111111111111', 'o/r#900', now=T0 + 10 * MIN)
        self.assertEqual(refusal.lines(self.state, now=T0 + 29 * MIN), [])
        self.assertEqual(refusal.lines(self.state, now=T0 + 30 * MIN), [{'machine': 'brother-vm', 'since': T0, 'tasks': 2}])
        self.assertEqual(refusal.lines(self.state, now=T0 + 40 * MIN),
                         [{'machine': 'brother-vm', 'since': T0, 'tasks': 2}, {'machine': 'local', 'since': T0 + 10 * MIN, 'tasks': 1}])

    def test_a_refusal_after_a_resume_keeps_the_first_refused_time(self):
        refusal.note(self.state, 'brother-vm', 'ctx_c8fc4a004441', 'o/r#800', now=T0)
        refusal.resumed(self.state, 'ctx_c8fc4a004441', now=T0 + 15 * MIN)
        refusal.note(self.state, 'brother-vm', 'ctx_c8fc4a004441', 'o/r#800', now=T0 + 16 * MIN)     # the resume was refused too
        self.assertEqual(refusal.lines(self.state, now=T0 + 30 * MIN), [{'machine': 'brother-vm', 'since': T0, 'tasks': 1}])
        self.assertEqual(refusal.due(self.state, now=T0 + 30 * MIN), ['ctx_c8fc4a004441'])

    def test_a_worker_that_answers_leaves_the_wait_and_its_machines_line_goes_with_the_last_one(self):
        refusal.note(self.state, 'brother-vm', 'ctx_c8fc4a004441', 'o/r#800', now=T0)
        refusal.note(self.state, 'brother-vm', 'ctx_b6f60caff046', 'o/c#1255', now=T0)
        refusal.cleared(self.state, 'ctx_c8fc4a004441')
        self.assertEqual(refusal.due(self.state, now=T0 + 31 * MIN), ['ctx_b6f60caff046'])
        self.assertEqual(refusal.lines(self.state, now=T0 + 31 * MIN), [{'machine': 'brother-vm', 'since': T0, 'tasks': 1}])
        refusal.cleared(self.state, 'ctx_b6f60caff046')
        self.assertEqual(refusal.due(self.state, now=T0 + 31 * MIN), [])
        self.assertEqual(refusal.lines(self.state, now=T0 + 31 * MIN), [])
        refusal.note(self.state, 'brother-vm', 'ctx_b6f60caff046', 'o/c#1255', now=T0 + 60 * MIN)    # a new refusal starts a new wait
        self.assertEqual(refusal.lines(self.state, now=T0 + 80 * MIN), [])


if __name__ == '__main__':
    unittest.main()
