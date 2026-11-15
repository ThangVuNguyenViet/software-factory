"""bin/ship local-ci: the checks GitHub Actions used to run, run on this Mac against a real git origin, with a fake gh that records the
commit statuses it is asked to post."""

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
LOCAL_CI = ROOT / 'libexec' / 'local-ci'
GIT_ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}


def load():
    loader = importlib.machinery.SourceFileLoader('local_ci', str(LOCAL_CI))
    spec = importlib.util.spec_from_loader('local_ci', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


local_ci = load()


class Describe(unittest.TestCase):
    def test_a_pass_names_its_steps_and_a_failure_names_where(self):
        steps = [{'step': 'lint', 'exitCode': 0}, {'step': 'tests', 'exitCode': 2}, {'step': 'after', 'skipped': True}]
        self.assertEqual(local_ci.describe({'ok': True, 'steps': steps[:1]}), 'Ship gate passed on the Mac: lint')
        self.assertEqual(local_ci.describe({'ok': False, 'steps': steps}), 'Ship gate failed on the Mac at tests')
        self.assertTrue(local_ci.describe({'ok': True, 'staticOnly': True, 'steps': []}).startswith('Static checks passed'))

    def test_a_long_list_fits_githubs_140_characters(self):
        steps = [{'step': f'step number {n}', 'exitCode': 0} for n in range(30)]
        self.assertLessEqual(len(local_ci.describe({'ok': True, 'steps': steps})), 140)


class NoActions(unittest.TestCase):
    def test_a_workflow_fails_and_a_disabled_one_does_not(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '.github' / 'workflows-disabled').mkdir(parents=True)
            (root / '.github' / 'workflows-disabled' / 'ci.yml').write_text('on: push\n')
            self.assertEqual(local_ci.main(['no-actions', '--root', folder]), 0)
            (root / '.github' / 'workflows').mkdir()
            (root / '.github' / 'workflows' / 'ci.yml').write_text('on: push\n')
            self.assertEqual(local_ci.main(['no-actions', '--root', folder]), 1)

    def test_this_repository_has_none(self):
        self.assertEqual(local_ci.workflows_in(ROOT), [])


class OnAPullRequest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.root, self.origin, self.checkout = root, root / 'origin.git', root / 'checkout'
        self.statuses, self.pull = root / 'statuses.jsonl', root / 'pull.json'
        gh = root / 'bin' / 'gh'
        gh.parent.mkdir()
        # Answers the PR read from pull.json and records every status POST as one JSON line.
        gh.write_text(
            '#!/usr/bin/env python3\n'
            'import json, sys\n'
            'args = sys.argv[1:]\n'
            f'if "POST" in args:\n'
            '    fields = dict(a.split("=", 1) for a in args if "=" in a)\n'
            f'    open({str(self.statuses)!r}, "a").write(json.dumps({{"path": args[3], **fields}}) + "\\n")\n'
            '    sys.exit(0)\n'
            f'print(open({str(self.pull)!r}).read())\n'
        )
        gh.chmod(0o755)
        self.env = {
            **os.environ,
            **GIT_ENV,
            'LOCAL_CI_GH': str(gh),
            'LOCAL_CI_DIR': str(root / 'state'),
            'LOCAL_CI_CHECKOUTS': json.dumps({'o/r': str(self.checkout)}),
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'SHIP_LEDGER_DIR': str(root / 'ledger'),
        }
        self.git(root, 'init', '-q', '--bare', str(self.origin))
        self.git(root, 'clone', '-q', str(self.origin), str(self.checkout))
        self.git(self.checkout, 'switch', '-qc', 'main')
        (self.checkout / 'scripts').mkdir()
        (self.checkout / 'scripts' / 'mark.sh').write_text('echo main > "$1"\n')
        self.ship_json({'steps': [{'name': 'lint', 'run': 'true', 'static': True}, {'name': 'tests', 'run': 'true'}]})
        self.git(self.checkout, 'add', '.')
        self.git(self.checkout, 'commit', '-qm', 'base')
        self.git(self.checkout, 'push', '-q', 'origin', 'main')

    def git(self, cwd, *args):
        return subprocess.run(['git', *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def ship_json(self, config):
        (self.checkout / 'ship.json').write_text(json.dumps(config))

    def open_pr(self, lint='true', draft=False, mark='echo pr > "$1"\n'):
        """Pushes a PR head as refs/pull/7/head with the given static step, and has gh describe it."""
        self.git(self.checkout, 'switch', '-qc', 'work', 'main')
        self.ship_json({'steps': [{'name': 'lint', 'run': lint, 'static': True}, {'name': 'tests', 'run': 'true'}]})
        (self.checkout / 'scripts' / 'mark.sh').write_text(mark)
        (self.checkout / 'b.py').write_text('b = 2\n')
        self.git(self.checkout, 'add', '.')
        self.git(self.checkout, 'commit', '-qm', 'work')
        head = self.git(self.checkout, 'rev-parse', 'HEAD')
        self.git(self.checkout, 'push', '-q', 'origin', 'HEAD:refs/pull/7/head')
        self.git(self.checkout, 'switch', '-q', 'main')
        self.pull.write_text(
            json.dumps(
                {'state': 'open', 'draft': draft, 'head': {'sha': head}, 'base': {'ref': 'main', 'repo': {'default_branch': 'main'}}}
            )
        )
        return head

    def local_ci(self, *args):
        return subprocess.run(
            [sys.executable, str(LOCAL_CI), *args], cwd=self.root, env=self.env, text=True, capture_output=True, check=False
        )

    def posted(self):
        return [json.loads(line) for line in self.statuses.read_text().splitlines()] if self.statuses.exists() else []

    def test_a_push_gets_its_static_checks_posted_and_recorded_and_the_worktree_is_gone(self):
        head = self.open_pr()
        done = self.local_ci('run', '--repo', 'o/r', '--pr', '7')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual([(p['state'], p['context']) for p in self.posted()], [('pending', 'local/static'), ('success', 'local/static')])
        self.assertEqual(self.posted()[-1]['path'], f'repos/o/r/statuses/{head}')
        status = self.local_ci('status', '--repo', 'o/r', '--sha', head, '--context', 'local/static')
        self.assertEqual(status.returncode, 0)
        self.assertEqual(json.loads(status.stdout)['state'], 'success')
        self.assertEqual(len(self.git(self.checkout, 'worktree', 'list').splitlines()), 1)
        again = self.local_ci('run', '--repo', 'o/r', '--pr', '7')
        self.assertEqual(json.loads(again.stdout)['result'], 'skipped')
        self.assertEqual(len(self.posted()), 2)

    def test_a_failing_check_is_a_failure_on_the_pr(self):
        head = self.open_pr(lint='exit 4')
        done = self.local_ci('run', '--repo', 'o/r', '--pr', '7')
        self.assertEqual(done.returncode, 1)
        self.assertEqual(self.posted()[-1]['state'], 'failure')
        self.assertIn('at lint', self.posted()[-1]['description'])
        self.assertEqual(self.local_ci('status', '--repo', 'o/r', '--sha', head, '--context', 'local/static').returncode, 1)

    def test_the_full_gate_is_local_gate(self):
        head = self.open_pr()
        self.local_ci('run', '--repo', 'o/r', '--pr', '7', '--full')
        self.assertEqual(self.posted()[-1]['context'], 'local/gate')
        self.assertEqual(self.local_ci('status', '--repo', 'o/r', '--sha', head).returncode, 0)

    def test_post_records_a_ship_runs_own_gate(self):
        report = self.root / 'report'
        report.mkdir()
        (report / 'gate.json').write_text(json.dumps({'ok': True, 'commit': 'd' * 40, 'steps': [{'step': 'tests', 'exitCode': 0}]}))
        done = self.local_ci('post', '--report', str(report), '--repo', 'o/r')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.posted(),
            [
                {
                    'path': f'repos/o/r/statuses/{"d" * 40}',
                    'state': 'success',
                    'context': 'local/gate',
                    'description': 'Ship gate passed on the Mac: tests',
                }
            ],
        )
        self.assertEqual(self.local_ci('status', '--repo', 'o/r', '--sha', 'e' * 40).returncode, 3)

    def test_on_push_runs_main_s_rules_not_the_prs_and_gates_a_draft_too(self):
        marker = self.root / 'marker'
        config = json.loads((self.checkout / 'ship.json').read_text())
        config['localCi'] = {'onPush': [f'sh scripts/mark.sh {marker} # {{repo}} {{pr}} {{sha}}']}
        self.ship_json(config)
        self.git(self.checkout, 'commit', '-qam', 'onPush')
        self.git(self.checkout, 'push', '-q', 'origin', 'main')
        self.open_pr(draft=True)
        with mock.patch.dict(os.environ, self.env):
            result = local_ci.on_push('o/r', 7, start=lambda repo, pr: 'started')
        self.assertEqual(marker.read_text().strip(), 'main')
        self.assertEqual(result['onPush'][0]['exit'], 0)
        self.assertEqual(result['gate'], 'started', 'no PR is ever a draft (owner, 2026-11-15), so a leftover one is gated like any')

    def test_on_push_starts_the_checks_for_a_ready_pr_without_a_result(self):
        self.open_pr()
        started = []
        with mock.patch.dict(os.environ, self.env):
            result = local_ci.on_push('o/r', 7, start=lambda repo, pr: started.append((repo, pr)) or 'started')
        self.assertEqual((result['gate'], started), ('started', [('o/r', 7)]))


if __name__ == '__main__':
    unittest.main()
