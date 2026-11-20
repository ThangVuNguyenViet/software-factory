"""The gate ledger (sf#319): every `bin/ship gate` call, early returns included, records why it ran (first, fix, main-merge, rerun)
keyed by repo, branch, PR and head, and `ship gate-report` shows the count per change with its causes and flags the waste."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / 'bin'
SHIP = BIN / 'ship'
sys.path.insert(0, str(BIN.parent / 'libexec'))
import gate_ledger


class GateCauses(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo, self.report, self.ran = root / 'repo', root / 'report', root / 'ran'
        self.ledger = root / 'causes.jsonl'
        self.repo.mkdir()
        sysctl = root / 'sysctl'
        sysctl.write_text('#!/bin/sh\necho 1\n')
        sysctl.chmod(0o755)
        self.env = {
            **os.environ,
            'SHIP_SYSCTL': str(sysctl),
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'SHIP_GATE_CACHE': str(root / 'cache'),
            'SHIP_GATE_CAUSES': str(self.ledger),
            'SHIP_MEMORY_POLL_SECONDS': '0.1',
            'SHIP_DETACH': '0',
            'SHIP_REPO': 'o/r',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        for name in ('SHIP_GATE_NOW', 'SHIP_PR'):
            self.env.pop(name, None)
        self.git('init', '-q', '-b', 'main')
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': 'tests', 'run': f'echo tests >> {self.ran}'}]}))
        (self.repo / 'a.py').write_text('a = 1\n')
        (self.repo / 'b.py').write_text('b = 1\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('switch', '-qc', 'work')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, path, text):
        (self.repo / path).write_text(text)
        self.git('add', '.')
        self.git('commit', '-qm', f'change {path}')

    def gate(self, *extra):
        return subprocess.run(
            [str(SHIP), 'gate', '--report', str(self.report), '--base', 'main', '--pr', '7', *extra],
            cwd=self.repo, env=self.env, text=True, capture_output=True, check=False,
        )  # fmt: skip

    def lines(self):
        return [json.loads(line) for line in self.ledger.read_text().splitlines()]

    def report_(self, *args):
        return subprocess.run(
            [sys.executable, str(BIN.parent / 'libexec' / 'gate-report'), *args], env=self.env, text=True, capture_output=True, check=False
        )

    def test_each_gate_call_records_its_cause_and_what_ran(self):
        self.commit('a.py', 'a = 2\n')
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(self.gate().returncode, 0)  # the same head again: answered from gate.json
        self.commit('a.py', 'a = 3\n')  # a fix: a new change id
        self.assertEqual(self.gate().returncode, 0)
        # main moves on a file the PR leaves alone, and is merged into the PR: the PR's own diff is unchanged.
        self.git('switch', '-q', 'main')
        self.commit('b.py', 'b = 2\n')
        self.git('switch', '-q', 'work')
        self.git('merge', '-q', '--no-edit', 'main')
        done = self.gate()
        self.assertEqual(done.returncode, 0, done.stderr)
        # Only main moved, and not where the change is: the full steps are carried (sf#320), and nothing warns.
        self.assertNotIn('only main moved', done.stderr)
        got = [(line['cause'], line['ran']) for line in self.lines()]
        self.assertEqual(got, [('first', 'full'), ('rerun', 'cached'), ('fix', 'full'), ('main-merge', 'carried')])
        last = self.lines()[-1]
        self.assertEqual((last['repo'], last['branch'], last['pr'], last['head']), ('o/r', 'work', '7', self.git('rev-parse', 'HEAD')))
        self.assertEqual(last['changeId'], self.lines()[2]['changeId'])
        self.assertNotEqual(last['mergeBase'], self.lines()[2]['mergeBase'])

    def test_static_and_full_gates_are_counted_apart(self):
        self.commit('a.py', 'a = 2\n')
        config = json.loads((self.repo / 'ship.json').read_text())
        config['steps'].append({'name': 'lint', 'run': 'true', 'static': True})
        self.commit('ship.json', json.dumps(config))
        self.assertEqual(self.gate('--static').returncode, 0)
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual([(line['cause'], line['ran']) for line in self.lines()], [('first', 'static'), ('first', 'full')])

    def test_the_report_counts_per_pr_and_its_check_fails_on_a_full_main_merge_run(self):
        # With the gate cache off nothing is carried, so a main merge runs the full suite again: the waste the check exists to catch.
        self.env['SHIP_GATE_CACHE'] = 'off'
        self.commit('a.py', 'a = 2\n')
        self.gate()
        self.assertEqual(self.report_('--check').returncode, 0)
        self.git('switch', '-q', 'main')
        self.commit('b.py', 'b = 2\n')
        self.git('switch', '-q', 'work')
        self.git('merge', '-q', '--no-edit', 'main')
        self.assertIn('only main moved', self.gate().stderr)
        shown = self.report_('--check')
        self.assertEqual(shown.returncode, 1, shown.stdout + shown.stderr)
        self.assertIn('| o/r | PR 7 | 2 | first 1, main-merge 1 |', shown.stdout)
        self.assertIn('a main merge alone ran the full gate', shown.stderr)
        data = json.loads(self.report_('--json', '--max-runs', '1').stdout)
        self.assertEqual(data['rows'][0]['executed'], 2)
        self.assertEqual(data['warnings'], ['o/r PR 7: 2 gate runs, over 1'])


    def test_a_heavy_gate_run_is_recorded_apart_from_the_gate(self):
        self.commit('a.py', 'a = 2\n')
        self.gate()
        run = [sys.executable, str(BIN.parent / 'libexec' / 'gate-run'), '--label', 'capture', '--pr', '7', '--', 'true']
        for _ in range(2):
            done = subprocess.run(run, cwd=self.repo, env={**self.env, 'SHIP_BASE': 'main'}, text=True, capture_output=True, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
        got = [(line['ran'], line.get('label'), line['cause']) for line in self.lines()]
        self.assertEqual(got, [('full', None, 'first'), ('gate-run', 'capture', 'first'), ('gate-run', 'capture', 'rerun')])
        self.assertEqual(json.loads(self.report_('--json').stdout)['rows'][0]['executed'], 3)


class Causes(unittest.TestCase):
    """cause() on its own: a detached rebase worktree with no branch or PR is matched by its change id."""

    def entry(self, **fields):
        return {'repo': 'o/r', 'static': False, 'branch': 'HEAD', 'pr': None, **fields}

    def test_a_detached_head_falls_back_to_the_change_id(self):
        earlier = [self.entry(branch='work', head='h1', changeId='c1', mergeBase='m1')]
        self.assertEqual(gate_ledger.cause(self.entry(head='h2', changeId='c1', mergeBase='m2'), earlier), 'main-merge')
        self.assertEqual(gate_ledger.cause(self.entry(head='h3', changeId='c9', mergeBase='m2'), earlier), 'first')

    def test_a_reworded_commit_on_the_same_base_is_a_rerun(self):
        earlier = [self.entry(branch='work', head='h1', changeId='c1', mergeBase='m1')]
        self.assertEqual(gate_ledger.cause(self.entry(branch='work', head='h2', changeId='c1', mergeBase='m1'), earlier), 'rerun')


if __name__ == '__main__':
    unittest.main()
