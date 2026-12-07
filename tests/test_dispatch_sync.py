"""#578: the workflow's rules reach every machine and repo. ~/AGENTS.md and the skills are copied to every other machine on each tick and
reported by doctor when they differ; a merge that changes sdlc/merge-checks.json sends the new managed block to every repo as a docs-only PR."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import sdlcsync  # noqa: E402
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402


class Sync(Dispatch):
    def rsyncs(self):
        return self.calls('rsync')

    def test_every_tick_copies_each_sync_path_to_the_other_machine_by_content(self):
        self.seed()
        self.assertEqual(self.run_cli('tick').returncode, 0)
        sent = [c for c in self.rsyncs() if not c[1].endswith('n') and 'n' not in c[1][2:]]
        targets = [c[-1] for c in sent]
        self.assertIn('brother-vm:~/AGENTS.md', targets)
        self.assertIn('brother-vm:~/.agents/skills/', targets)
        self.assertNotIn('brother-vm:~/Workspace/software-factory/skills/', targets)   # a git checkout is pulled, never synced
        self.assertTrue(all('c' in c[1] for c in sent))                 # -c: content, not mtime
        self.assertFalse(any(c[-1].startswith('local:') for c in self.rsyncs()))

    def test_a_dry_run_tick_only_compares(self):
        self.seed()
        self.run_cli('tick', '--dry-run')
        self.assertTrue(self.rsyncs() and all('n' in c[1] for c in self.rsyncs()))

    def test_an_unreachable_machine_is_said_and_never_fails_the_tick(self):
        self.seed()
        (self.bin / 'rsync').write_text('#!/bin/sh\necho "ssh: Connection refused" >&2\nexit 255\n')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0)
        self.assertIn('sync brother-vm ~/AGENTS.md', done.stderr)

    def test_doctor_is_quiet_when_nothing_differs_and_names_a_path_that_does(self):
        self.seed()
        done = self.run_cli('doctor')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn('drift', done.stdout)
        (self.bin / 'rsync').write_text('#!/bin/sh\necho ">f.st...... AGENTS.md"\n')
        done = self.run_cli('doctor')
        self.assertEqual(done.returncode, 1)
        self.assertIn('drift: brother-vm: ~/AGENTS.md: differs', done.stdout)


class SdlcBlocks(Dispatch):
    def merge(self, files, number=7):
        comments = [block([worker('grill', 'grill')], {'pr': '12', 'review-page': '/tmp/page'})]
        self.seed(issue(number=number, step='merge-gate', labels=['approved:grill'], comments=comments), prs={'12': pr(files=files)})
        self.run_cli('approve', f'{REPO}#{number}', 'merge', '--answer', 'Merge')

    def test_a_merge_that_leaves_merge_checks_alone_sends_nothing(self):
        self.merge(['dispatcher/x.py'])
        done = self.run_cli('tick')
        self.assertNotIn('sdlc-sync', [a['action'] for a in self.actions(done)], done.stderr)

    def test_a_merge_that_changes_it_sends_the_block_to_every_repo_as_a_docs_only_pr(self):
        origin = self.root / 'origin' / 'acme' / 'app.git'
        origin.parent.mkdir(parents=True)
        subprocess.run(['git', 'init', '--bare', '-b', 'main', str(origin)], check=True, capture_output=True)
        seed = self.root / 'seed'
        git = lambda *a, cwd=seed: subprocess.run(['git', '-C', str(cwd), *a], check=True, capture_output=True)
        subprocess.run(['git', 'init', '-b', 'main', str(seed)], check=True, capture_output=True)
        (seed / 'AGENTS.md').write_text('# Rules\n')
        git('add', '-A'); git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-m', 'init')
        git('push', str(origin), 'main')
        subprocess.run(['git', '-C', str(origin), 'symbolic-ref', 'HEAD', 'refs/heads/main'], check=True)
        os.environ['DISPATCH_CLONE_BASE'] = str(self.root / 'origin')
        os.environ['DISPATCH_NO_PULL'] = '1'
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ('DISPATCH_CLONE_BASE', 'DISPATCH_NO_PULL')])
        self.merge(['sdlc/merge-checks.json'])
        done = self.run_cli('tick')
        rows = [a for a in self.actions(done) if a['action'] == 'sdlc-sync']
        self.assertEqual([(r['repo'], r['result']) for r in rows], [(REPO, 'merged')], done.stdout + done.stderr)
        self.assertEqual(self.db()['created'], [sdlcsync.branch_name()])
        merged = self.calls('gh', 'pr', 'merge')
        self.assertEqual(merged[-1][3], '99')
        self.assertEqual(merged[-1], ['gh', 'pr', 'merge', '99', '-R', REPO, '--merge'])   # never pinned to a head (sf#782)
        self.assertEqual(self.db()['merged_heads'][-1], 'abc99')         # the head it opened
        text = subprocess.run(['git', '-C', str(origin), 'show', f'{sdlcsync.branch_name()}:AGENTS.md'], capture_output=True, text=True).stdout
        self.assertIn('sdlc:begin', text)

    def test_a_block_already_sent_is_not_sent_twice(self):
        os.environ['DISPATCH_NO_PULL'] = '1'
        self.addCleanup(lambda: os.environ.pop('DISPATCH_NO_PULL', None))
        self.merge(['sdlc/merge-checks.json'])
        db = self.db()
        db['open_prs'] = {sdlcsync.branch_name(): [{'number': 5}]}
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        rows = [a for a in self.actions(done) if a['action'] == 'sdlc-sync']
        self.assertEqual([r['result'] for r in rows], ['current'])
        self.assertNotIn('created', self.db())

    def test_a_failed_clone_is_said_and_the_merge_stands(self):
        os.environ['DISPATCH_CLONE_BASE'] = str(self.root / 'nowhere')
        os.environ['DISPATCH_NO_PULL'] = '1'
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ('DISPATCH_CLONE_BASE', 'DISPATCH_NO_PULL')])
        self.merge(['sdlc/merge-checks.json'])
        done = self.run_cli('tick')
        acts = self.actions(done)
        self.assertEqual([a['action'] for a in acts][:2], ['merge', 'sdlc-sync'])
        self.assertEqual(acts[1]['result'], 'error')


if __name__ == '__main__':
    unittest.main()
