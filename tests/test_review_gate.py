"""bin/ship review-gate: the `ao-review` status on a PR's exact head, the ledger record the merge reaction reads, and the owner's opt-out.
AO and GitHub are fakes; nothing is posted for real."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import after_merge


def load_gate():
    loader = importlib.machinery.SourceFileLoader('review_gate', str(ROOT / 'libexec' / 'review-gate'))
    spec = importlib.util.spec_from_loader('review_gate', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


gate = load_gate()
A, B = 'a' * 40, 'b' * 40
URL = 'https://github.com/o/r/pull/7'


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.posted, self.reviews, self.head = [], [], A

        def run(*command, timeout=60):
            if command[1:3] == ('review', 'ls'):
                return subprocess.CompletedProcess(command, 0, json.dumps({'reviews': self.reviews}), '')
            if command[1:4] == ('api', '-X', 'POST'):
                fields = dict(arg.split('=', 1) for arg in command if '=' in arg)
                self.posted.append((command[4].rsplit('/', 1)[-1], fields['state'], fields['context'], fields['description']))
                return subprocess.CompletedProcess(command, 0, '{}', '')
            return subprocess.CompletedProcess(command, 1, '', 'unexpected')

        for name, value in {'run': run, 'ghcache': mock.Mock(pull_state_or_raise=lambda *a, **k: self.pull())}.items():
            patched = mock.patch.object(gate, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def pull(self):
        return {'url': URL, 'state': 'OPEN', 'headRefOid': self.head}

    def review(self, status, sha=A):
        self.reviews = [{'prUrl': URL, 'targetSha': sha, 'status': status}]

    def test_every_unfinished_state_is_pending(self):
        for status in ('running', 'needs_review', 'ineligible'):
            self.review(status)
            self.assertEqual(gate.post('o/r', 7)['status'], 'pending', status)
        self.reviews = []
        self.assertEqual(gate.post('o/r', 7)['review'], 'none')
        self.assertEqual({p[1] for p in self.posted}, {'pending'})
        self.assertEqual({p[2] for p in self.posted}, {'ao-review'})

    def test_a_finished_review_is_success_and_changes_asked_is_failure(self):
        self.review('up_to_date')
        self.assertEqual(gate.post('o/r', 7)['status'], 'success')
        self.review('changes_requested')
        self.assertEqual(gate.post('o/r', 7)['status'], 'failure')

    def test_a_review_of_an_older_head_does_not_count(self):
        self.review('up_to_date', sha=B)
        done = gate.post('o/r', 7)
        self.assertEqual((done['review'], done['status']), ('none', 'pending'))
        self.assertEqual(self.posted[-1][0], A)  # the status goes on the current head

    def test_the_owner_can_waive_one_head_and_a_new_push_needs_a_review_again(self):
        self.review('ineligible')
        gate.post('o/r', 7)
        gate.opt_out('o/r', 7, A)
        self.assertEqual(self.posted[-1][1:], ('success', 'ao-review', 'Code review waived by the owner for this commit'))
        self.assertTrue(gate.finished('o/r', 7, A))
        self.head = B
        self.assertEqual(gate.post('o/r', 7)['status'], 'pending')
        self.assertFalse(gate.finished('o/r', 7, B))

    def test_the_merge_reaction_reads_what_the_gate_recorded(self):
        self.review('running')
        gate.post('o/r', 7)
        self.assertEqual(after_merge.recorded_review('o/r', 7, A), 'running')
        self.assertEqual(after_merge.recorded_review('o/r', 7, B), 'none')
        gate.opt_out('o/r', 7, A)
        self.assertEqual(after_merge.recorded_review('o/r', 7, A), 'waived')
        self.assertIsNone(after_merge.review_line('waived'))

    def test_a_merge_after_an_unfinished_review_gets_the_loud_line_and_nothing_else(self):
        self.review('running')
        gate.post('o/r', 7)
        pull = {'headRefName': 'x', 'headRefOid': A, 'mergeCommit': {'oid': 'm' * 40}, 'closingIssuesReferences': []}
        with mock.patch.object(after_merge, 'settle_seen', return_value={'closed': []}):
            done = after_merge.settle('o/r', 7, pull, A, Path('/c'))
        self.assertEqual(done['review_warning'], 'Merged without a finished code review (state: running).')
        self.assertNotIn('revert', json.dumps(done).lower())

    def test_a_closed_pr_gets_no_status(self):
        self.pull = lambda: {'url': URL, 'state': 'MERGED', 'headRefOid': A}
        self.assertIn('skipped', gate.post('o/r', 7))
        self.assertEqual(self.posted, [])


if __name__ == '__main__':
    unittest.main()
