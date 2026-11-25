"""bin/ship pr-rebase against a real bare remote: GitHub's answers come from a stand-in gh (REST paths only), the gate and AO from stand-ins.

Each test builds origin (bare), a checkout of it (the repository's own checkout on this Mac), a PR branch, and moves main so the PR is
BEHIND or DIRTY. Nothing touches the machine's gate or GitHub.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PR_REBASE = ROOT / 'libexec' / 'pr-rebase'
REPO = 'o/r'

FAKE_GH = r'''#!/usr/bin/env python3
"""gh api -i <path> [-H ...]: answers from state.json; any other call, or a GraphQL call, fails the test loudly."""
import json, os, subprocess, sys
state = json.load(open(os.environ['FAKE_STATE']))
args = sys.argv[1:]
with open(os.environ['FAKE_GH_CALLS'], 'a') as calls:
    calls.write(json.dumps(args) + '\n')
if args[:1] != ['api'] or 'graphql' in args:
    sys.exit('fake gh: only REST gh api calls are allowed')
path = next(a for a in args[1:] if not a.startswith('-') and a != 'If-None-Match')
remote = state['remote']
def sha(ref):
    return subprocess.run(['git', '-C', remote, 'rev-parse', ref], capture_output=True, text=True).stdout.strip()
head = sha(state['branch'])
if path.startswith('repos/o/r/pulls?state=open'):
    body = [{'number': n} for n in state.get('open', [7])]
elif path in ('repos/o/r/pulls/%d' % n for n in state.get('unreadable', [])):
    print('HTTP/2.0 502 Bad Gateway\n')
    sys.exit(1)
elif path == 'repos/o/r/pulls/7':
    body = {'number': 7, 'html_url': 'https://github.com/o/r/pull/7', 'state': 'open', 'merged': False, 'draft': state.get('draft', False),
            'head': {'ref': state['branch'], 'sha': head}, 'base': {'ref': 'main'}, 'mergeable_state': state['mergeState'],
            'mergeable': True, 'merge_commit_sha': None}
else:
    sys.exit(f'fake gh: unexpected path {path}')
print('HTTP/2.0 200 OK\n')
print(json.dumps(body))
'''

FAKE_SHIP = """#!/bin/sh
echo "$PWD $*" >> "$FAKE_SHIP_CALLS"
[ -n "$FAKE_GATE_FAIL" ] && { echo 'gate FAILED at tests'; exit 1; }
echo 'gate passed'
"""

FAKE_AO = """#!/bin/sh
echo "$*" >> "$FAKE_AO_CALLS"
if [ "$1 $2" = "session ls" ]; then cat "$FAKE_SESSIONS"; fi
"""


class PrRebase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.remote, self.checkout, self.dev = root / 'remote.git', root / 'checkout', root / 'dev'
        fakes = root / 'fakes'
        fakes.mkdir()
        for name, text in (('gh', FAKE_GH), ('ship', FAKE_SHIP), ('ao', FAKE_AO)):
            (fakes / name).write_text(text)
            (fakes / name).chmod(0o755)
        self.state, self.sessions = root / 'state.json', root / 'sessions.json'
        self.sessions.write_text(json.dumps({'data': []}))
        self.env = {
            **os.environ,
            'SF_GH': str(fakes / 'gh'),
            'PR_REBASE_SHIP': str(fakes / 'ship'),
            'PR_REBASE_AO': str(fakes / 'ao'),
            'PR_REBASE_CHECKOUTS': json.dumps({REPO: str(self.checkout)}),
            'SHIP_LEDGER_DIR': str(root / 'ledger'),
            'FAKE_STATE': str(self.state),
            'FAKE_GH_CALLS': str(root / 'gh-calls.jsonl'),
            'FAKE_SHIP_CALLS': str(root / 'ship-calls.txt'),
            'FAKE_AO_CALLS': str(root / 'ao-calls.txt'),
            'FAKE_SESSIONS': str(self.sessions),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
            'GIT_CONFIG_GLOBAL': '/dev/null',
        }
        for key in ('FAKE_GATE_FAIL',):
            self.env.pop(key, None)
        self.git('init', '-q', '--bare', '-b', 'main', str(self.remote), cwd=root)
        self.git('clone', '-q', str(self.remote), str(self.dev), cwd=root)
        self.write(self.dev, 'a.txt', 'one\n')
        self.commit(self.dev, 'base')
        self.git('push', '-q', 'origin', 'main', cwd=self.dev)
        self.git('switch', '-qc', 'feature', cwd=self.dev)
        self.write(self.dev, 'b.txt', 'feature\n')
        self.commit(self.dev, 'feature')
        self.git('push', '-q', 'origin', 'feature', cwd=self.dev)
        self.git('clone', '-q', str(self.remote), str(self.checkout), cwd=root)
        self.old = self.sha('feature')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args, cwd):
        return subprocess.run(['git', *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, where, name, text):
        Path(where, name).write_text(text)

    def commit(self, where, message):
        self.git('add', '-A', cwd=where)
        self.git('commit', '-qm', message, cwd=where)

    def sha(self, ref):
        return self.git('rev-parse', ref, cwd=self.remote)

    def move_main(self, name='c.txt', text='main moved\n'):
        """Another PR merged: main gets a commit the feature branch does not have."""
        self.git('switch', '-q', 'main', cwd=self.dev)
        self.write(self.dev, name, text)
        self.commit(self.dev, 'main moved')
        self.git('push', '-q', 'origin', 'main', cwd=self.dev)
        self.git('switch', '-q', 'feature', cwd=self.dev)

    def github(self, merge_state, **extra):
        self.state.write_text(json.dumps({'remote': str(self.remote), 'branch': 'feature', 'mergeState': merge_state, **extra}))

    def pr_rebase(self, *args, env=None):
        done = subprocess.run(
            [sys.executable, str(PR_REBASE), *args],
            env={**self.env, **(env or {})},
            text=True,
            capture_output=True,
            check=False,
            timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return [json.loads(line) for line in done.stdout.splitlines()]

    def calls(self, name):
        path = Path(self.env[f'FAKE_{name}_CALLS'])
        return path.read_text().splitlines() if path.exists() else []

    def test_a_behind_pr_is_rebased_gated_and_pushed_onto_main(self):
        self.move_main()
        self.github('BEHIND')
        [result] = self.pr_rebase('one', '--repo', REPO, '--pr', '7')
        self.assertEqual(result['result'], 'pushed', result)
        new = self.sha('feature')
        self.assertNotEqual(new, self.old)
        self.assertEqual((result['from'], result['to']), (self.old, new))
        # The new head sits on main and keeps the feature's change.
        self.assertEqual(self.git('merge-base', 'main', 'feature', cwd=self.remote), self.sha('main'))
        self.assertIn('feature', self.git('show', 'feature:b.txt', cwd=self.remote))
        # The gate ran on the rebased commit, against the base, before the push.
        [gate] = self.calls('SHIP')
        self.assertIn('gate --report', gate)
        self.assertIn('--base origin/main', gate)
        # GitHub was read through REST only.
        self.assertFalse(any('graphql' in line for line in self.calls('GH')))

    def test_a_clean_pr_is_left_alone(self):
        self.github('CLEAN')
        [result] = self.pr_rebase('one', '--repo', REPO, '--pr', '7')
        self.assertEqual(result['result'], 'skipped')
        self.assertEqual(self.sha('feature'), self.old)
        self.assertEqual(self.calls('SHIP'), [])

    def test_a_draft_is_rebased_like_any_pr(self):
        # No PR is ever a draft (owner, 2026-11-15): a leftover one is kept up to date like any.
        self.move_main()
        self.github('BEHIND', draft=True)
        [result] = self.pr_rebase('one', '--repo', REPO, '--pr', '7')
        self.assertNotEqual(result['result'], 'skipped')

    def test_a_failed_gate_pushes_nothing(self):
        self.move_main()
        self.github('BEHIND')
        [result] = self.pr_rebase('one', '--repo', REPO, '--pr', '7', env={'FAKE_GATE_FAIL': '1'})
        self.assertEqual(result['result'], 'gate failed')
        self.assertEqual(self.sha('feature'), self.old)
        self.assertEqual(result['attempt'], 1)

    def test_a_conflict_aborts_and_after_two_tries_asks_for_input_once(self):
        self.move_main('b.txt', 'main wrote this file too\n')
        self.github('DIRTY')
        self.sessions.write_text(json.dumps({'data': [{'id': 'sf-9', 'status': 'idle', 'branch': 'feature', 'prs': [{'number': 7}]}]}))
        first = self.pr_rebase('one', '--repo', REPO, '--pr', '7')[0]
        self.assertEqual((first['result'], first['files'], first['attempt']), ('conflict', ['b.txt'], 1))
        self.assertNotIn('needsInput', first)
        second = self.pr_rebase('one', '--repo', REPO, '--pr', '7')[0]
        self.assertEqual((second['result'], second['attempt'], second['needsInput'], second['told']), ('conflict', 2, True, 'sf-9'))
        third = self.pr_rebase('one', '--repo', REPO, '--pr', '7')[0]
        self.assertEqual(third['result'], 'needs input')
        asked = [line for line in self.calls('AO') if line.startswith('send') and 'NEEDS INPUT' in line]
        self.assertEqual(len(asked), 1)
        self.assertIn(self.old, asked[0])
        # Nothing was pushed, and no rebase is left half done in the checkout.
        self.assertEqual(self.sha('feature'), self.old)
        self.assertEqual(self.calls('SHIP'), [])
        self.assertEqual(self.git('worktree', 'list', '--porcelain', cwd=self.checkout).count('worktree '), 1)

    def test_a_new_base_starts_the_count_again(self):
        self.move_main('b.txt', 'conflict\n')
        self.github('DIRTY')
        self.pr_rebase('one', '--repo', REPO, '--pr', '7')
        self.pr_rebase('one', '--repo', REPO, '--pr', '7')
        # Main moves again: one more try, numbered 1.
        self.move_main('d.txt', 'more\n')
        result = self.pr_rebase('one', '--repo', REPO, '--pr', '7')[0]
        self.assertEqual((result['result'], result['attempt']), ('conflict', 1))

    def test_a_branch_someone_pushed_meanwhile_is_never_overwritten(self):
        self.move_main()
        self.github('BEHIND')
        # The worker pushes while the gate runs: the stand-in ship pushes a commit to feature before pr-rebase pushes.
        racer = Path(self.tmp.name) / 'racer'
        self.git('clone', '-q', '-b', 'feature', str(self.remote), str(racer), cwd=self.tmp.name)
        hook = Path(self.env['PR_REBASE_SHIP'])
        hook.write_text(
            hook.read_text().replace(
                "echo 'gate passed'",
                f"(cd {racer} && echo racer > r.txt && git add -A && git commit -qm racer && git push -q origin feature); echo 'gate passed'",
            )
        )
        [result] = self.pr_rebase('one', '--repo', REPO, '--pr', '7')
        self.assertEqual(result['result'], 'push refused', result)
        self.assertEqual(self.git('log', '-1', '--format=%s', 'feature', cwd=self.remote), 'racer')

    def test_the_clean_live_worktree_follows_the_new_head(self):
        live = Path(self.tmp.name) / 'live'
        self.git('worktree', 'add', '-q', str(live), '-b', 'feature', 'origin/feature', cwd=self.checkout)
        self.move_main()
        self.github('BEHIND')
        [result] = self.pr_rebase('one', '--repo', REPO, '--pr', '7')
        self.assertEqual(result['result'], 'pushed')
        self.assertEqual(self.git('rev-parse', 'HEAD', cwd=live), self.sha('feature'))
        self.assertIn('moved to', result['live'])

    def test_a_live_worktree_with_uncommitted_work_is_not_touched_and_its_session_is_told(self):
        live = Path(self.tmp.name) / 'live'
        self.git('worktree', 'add', '-q', str(live), '-b', 'feature', 'origin/feature', cwd=self.checkout)
        self.write(live, 'b.txt', 'work in progress\n')
        self.sessions.write_text(json.dumps({'data': [{'id': 'sf-9', 'status': 'working', 'branch': 'feature', 'prs': []}]}))
        self.move_main()
        self.github('BEHIND')
        [result] = self.pr_rebase('one', '--repo', REPO, '--pr', '7')
        self.assertEqual(result['result'], 'pushed')
        self.assertEqual(self.git('rev-parse', 'HEAD', cwd=live), self.old)
        self.assertEqual(Path(live, 'b.txt').read_text(), 'work in progress\n')
        self.assertEqual(result['live'], 'session sf-9 told to pull')
        self.assertTrue(any(line.startswith('send --session sf-9') for line in self.calls('AO')))

    def test_the_sweep_reads_open_prs_through_rest(self):
        self.move_main()
        self.github('BEHIND')
        results = self.pr_rebase('sweep', '--repo', REPO)
        self.assertEqual([(r['pr'], r['result']) for r in results], [(7, 'pushed')])
        self.assertTrue(any('repos/o/r/pulls?state=open' in line for line in self.calls('GH')))

    def test_one_pr_github_will_not_answer_for_never_stops_the_sweep(self):
        self.move_main()
        self.github('BEHIND', open=[6, 7], unreadable=[6])
        results = self.pr_rebase('sweep', '--repo', REPO)
        self.assertEqual([(r['pr'], r['result']) for r in results], [(6, 'skipped'), (7, 'pushed')])
        self.assertIn('502', results[0]['why'])

    def test_dry_run_changes_nothing(self):
        self.move_main()
        self.github('BEHIND')
        [result] = self.pr_rebase('one', '--repo', REPO, '--pr', '7', '--dry-run')
        self.assertEqual(result['result'], 'would push')
        self.assertEqual(self.sha('feature'), self.old)
        self.assertEqual(self.calls('SHIP'), [])


if __name__ == '__main__':
    unittest.main()
