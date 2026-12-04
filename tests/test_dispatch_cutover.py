"""#524: the cut-over from queue.mjs. Replay of the 3-4 Dec failures (each ends in a correct state or a clear wait), `dispatch adopt`,
`tick --dry-run`, wt-cap on every tick on both machines, the dry-run launchd agent and the GOD install script.
Built from the ticket and docs/research/orca-dispatcher-facts-261204.md; the fakes are those of test_dispatch_tracer."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_frontdesk import ORCA_WITH_ITEMS  # noqa: E402
from test_dispatch_tracer import FAKE_ORCA, REPO, Dispatch, issue, worker_block  # noqa: E402

BOT_ONLY = ORCA_WITH_ITEMS.replace("elif cmd == ['bot', 'item'] and args[2] == 'add':\n",
    "elif cmd == ['bot', 'item'] and args[2] == 'add' and caller.startswith('worker'):\n"
    "    save()\n    sys.stderr.write('Only a bot writes items, from one of its own chats'); sys.exit(1)\n"
    "elif cmd == ['bot', 'item'] and args[2] == 'add':\n")
FLAKY_START = FAKE_ORCA.replace("if cmd == ['orchestration', 'worker-start']:\n",
    "if cmd == ['orchestration', 'worker-start'] and o.get('fail_starts', 0) > 0:\n"
    "    o['fail_starts'] -= 1\n    save()\n    sys.stderr.write('selector_not_found: no terminal matches the critic selector'); sys.exit(1)\n"
    "elif cmd == ['orchestration', 'worker-start']:\n")


class Replay(Dispatch):
    """The 3-4 Dec failures as fixtures."""

    def use_orca(self, text):
        (self.bin / 'orca').write_text(text)

    def test_consumer_fenced_items_153_and_45_resume_after_binding_the_run(self):
        self.seed(issue(step='build', labels=['approved:grill'], extra=[worker_block(('ctx_abc123def456', 'grill', 'grill'))]))
        db = self.db()
        db['orca'] = {'bound': {'chat-9': 'run_other000000'}, 'screens': {}, 'workers': {'ctx_abc123def456': {
            'dispatchId': 'ctx_abc123def456', 'runId': 'run_0123456789ab', 'liveness': 'live', 'stage': 'input_accepted', 'terminal': 't1'}}}
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick', caller='chat-9')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'])
        self.assertEqual(self.db()['orca']['bound']['chat-9'], 'run_0123456789ab')

    def test_only_a_bot_writes_items_leaves_the_card_for_the_next_post(self):
        self.use_orca(BOT_ONLY)
        self.seed(issue())
        self.run_cli('tick')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:4317/?t=x')
        self.run_cli('tick')
        refused = self.run_cli('post-cards', caller='worker-1')
        self.assertEqual(refused.returncode, 0, refused.stderr)
        out = self.actions(refused)
        self.assertEqual([a['action'] for a in out], ['post-failed'])
        self.assertIn('Only a bot writes items', out[0]['why'])
        again = self.run_cli('post-cards', caller='gods-chat')
        self.assertEqual([a['action'] for a in self.actions(again)], ['post-item'])        # the card was kept, then posted once
        self.assertEqual(self.actions(self.run_cli('post-cards', caller='gods-chat')), [])

    def test_selector_not_found_on_a_start_waits_and_the_next_tick_starts_once(self):
        self.use_orca(FLAKY_START)
        self.seed(issue(step='build', labels=['approved:grill']))
        db = self.db()
        db['orca'] = {'bound': {}, 'workers': {}, 'screens': {}, 'fail_starts': 1}
        self.state_file.write_text(json.dumps(db))
        first = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(first)], ['error'])
        self.assertIn('selector_not_found', self.actions(first)[0]['why'])
        self.assertNotIn('pending', json.dumps(self.db()['issues']))                      # no pending ref left to block the retry
        second = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(second)], ['start-worker'])
        third = self.run_cli('tick')
        self.assertEqual(len(self.starts()), 2)                                          # the failed call and the one start
        self.assertEqual([a['action'] for a in self.actions(third)], ['wait'])

    def test_a_vm_task_starts_on_the_vm_run_never_with_a_mac_item(self):
        self.seed(issue(step='build', labels=['approved:grill', 'on:brother-vm']))
        done = self.run_cli('tick')
        self.assertEqual([(a['action'], a['machine']) for a in self.actions(done)], [('start-worker', 'brother-vm')])
        cmd = self.starts()[0]
        self.assertEqual(cmd[cmd.index('--on') + 1], 'brother-vm')
        self.assertNotIn('--item', cmd)

    def test_a_vm_task_with_the_vm_held_waits_and_never_starts_on_the_mac(self):
        self.hold = 'brother-vm'
        self.seed(issue(step='build', labels=['approved:grill', 'on:brother-vm']))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['wait'])
        self.assertEqual(self.starts(), [])


class DryRun(Dispatch):
    def test_a_dry_run_tick_changes_nothing_and_logs_what_it_would_do(self):
        self.seed(issue(step='grill', labels=['approved:grill']))
        done = self.run_cli('tick', '--dry-run')
        self.assertEqual(done.returncode, 0, done.stderr)
        before = self.db()
        self.assertEqual(self.labels(), {'step:grill', 'approved:grill'})
        self.assertEqual(self.starts(), [])
        self.assertEqual([c for c in before['calls'] if c[:3] in (['gh', 'issue', 'edit'], ['gh', 'issue', 'comment'])], [])
        acts = self.actions(done)
        self.assertEqual([(a['action'], a.get('dry_run')) for a in acts][:2], [('move', True), ('start-worker', True)])
        log = [json.loads(l) for l in (self.home / 'dry-run.log').read_text().splitlines()]
        self.assertTrue(any(l.get('would', '').startswith('gh issue edit') for l in log))
        self.assertTrue(any('worker-start' in l.get('would', '') for l in log))
        self.assertFalse((self.home / 'outbox').exists())                                 # the live outbox is untouched

    def test_a_dry_run_never_merges(self):
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:merge'],
                        extra=[worker_block(('ctx_abc123def456', 'grill', 'grill'))]), prs={'9': {'head': 'a' * 40, 'files': ['a.py'], 'diff': ''}})
        db = self.db()
        db['issues'][0]['comments'][-1]['body'] = db['issues'][0]['comments'][-1]['body'].replace('"pr": "https://x/pull/9"', '"pr": "9", "review-page": "/tmp/p"')
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick', '--dry-run')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertFalse(self.db()['issues'][0].get('closed'))


class WtCap(Dispatch):
    def checkouts(self):
        """One wt-cap call per configured checkout on a machine (the shipped yaml lists every project repo)."""
        import yaml
        return len(yaml.safe_load(self.config.read_text())['machines']['local']['wt_cap'])

    def test_every_tick_runs_wt_cap_on_both_machines_the_vm_over_ssh(self):
        self.seed()
        self.assertEqual(self.run_cli('tick').returncode, 0)
        local = self.calls('wt-cap')
        self.assertEqual(len(local), self.checkouts())
        self.assertEqual(local[0][1], '--repo')
        ssh = self.calls('ssh', 'brother-vm')
        self.assertEqual(len(ssh), self.checkouts())
        self.assertIn('libexec/wt-cap --repo', ssh[0][2])
        self.assertTrue(all(c[2].startswith('~/Workspace/software-factory/libexec/wt-cap ') for c in ssh), ssh)
        self.assertIn('--orca', local[0])                       # worktree and Orca session go together, with no grace period
        self.assertIn('--orca', ssh[0][2])

    def test_a_dry_run_tick_asks_wt_cap_for_a_dry_run_only(self):
        self.seed()
        self.run_cli('tick', '--dry-run')
        self.assertIn('--dry-run', self.calls('wt-cap')[0])
        self.assertIn('--dry-run', self.calls('ssh', 'brother-vm')[0][2])

    def test_an_unreachable_vm_is_said_and_never_fails_the_tick(self):
        self.seed()
        (self.bin / 'ssh').write_text('#!/bin/sh\necho "ssh: connect to host brother-vm: Connection refused" >&2\nexit 255\n')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0)
        self.assertIn('wt-cap brother-vm', done.stderr)
        self.assertIn('Connection refused', done.stderr)
        self.assertEqual(len(self.calls('wt-cap')), self.checkouts())


ITEM = {'number': 187, 'title': 'Export the table as CSV', 'status': 'needs-you', 'description': 'Add an Export button to the table.',
        'comments': [{'text': 'Owner: keep the column order.'}]}


class Adopt(Dispatch):
    def item(self, **over):
        path = self.root / 'item.json'
        path.write_text(json.dumps({**ITEM, **over}))
        return str(path)

    def test_an_open_item_becomes_an_issue_at_the_grill(self):
        self.seed()
        done = self.run_cli('adopt', '187', '--file', self.item(), '--repo', REPO)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = self.actions(done)[0]
        self.assertEqual((out['action'], out['item']), ('adopt', '187'))
        made = self.db()['issues'][0]
        self.assertEqual(made['title'], 'Export the table as CSV')
        self.assertIn('Add an Export button', made['body'])
        self.assertIn('keep the column order', made['body'])
        self.assertIn('<!-- adopted-from: orca-item-187 -->', made['body'])
        self.assertEqual(self.labels(1), {'step:grill'})

    def test_adopting_twice_makes_one_issue(self):
        self.seed()
        self.run_cli('adopt', '187', '--file', self.item(), '--repo', REPO)
        again = self.run_cli('adopt', '187', '--file', self.item(), '--repo', REPO)
        self.assertEqual(self.actions(again)[0]['action'], 'adopt-exists')
        self.assertEqual(len(self.db()['issues']), 1)

    def test_an_item_past_the_grill_carries_the_owners_answer(self):
        self.seed()
        done = self.run_cli('adopt', '187', '--file', self.item(), '--repo', REPO, '--step', 'build',
                            '--answer', 'Approve spec (item 187, 3 Dec)')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.labels(1), {'step:build', 'approved:grill'})
        bodies = [c['body'] for c in self.db()['issues'][0]['comments']]
        self.assertTrue(any(b.startswith('Approved grill by owner') and 'item 187' in b for b in bodies))
        tick = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(tick)], ['start-worker'])      # no revert: the gate is answered

    def test_a_step_past_a_gate_needs_the_answer(self):
        self.seed()
        done = self.run_cli('adopt', '187', '--file', self.item(), '--repo', REPO, '--step', 'build')
        self.assertEqual(done.returncode, 2)
        self.assertEqual(self.db()['issues'], [])

    def test_a_dry_run_adopt_creates_nothing(self):
        self.seed()
        done = self.run_cli('adopt', '187', '--file', self.item(), '--repo', REPO, '--dry-run')
        self.assertEqual(self.actions(done)[0]['action'], 'adopt')
        self.assertTrue(self.actions(done)[0]['dry_run'])
        self.assertEqual(self.db()['issues'], [])

    def test_the_item_is_read_from_orca_when_no_file_is_given(self):
        self.seed()
        (self.bin / 'orca').write_text(FAKE_ORCA.replace("elif cmd == ['terminal', 'read']:",
            "elif cmd == ['bot', 'item'] and args[2] == 'show':\n    save()\n    print(json.dumps(%r))\nelif cmd == ['terminal', 'read']:" % ITEM))
        done = self.run_cli('adopt', '187', '--repo', REPO)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.db()['issues'][0]['title'], 'Export the table as CSV')

    def test_orcas_wrapped_item_json_is_unwrapped(self):
        self.seed()
        wrapped = {'id': 'x', 'ok': True, 'result': {'item': {**ITEM, 'doneMeans': 'CSV opens in Excel'}}}
        (self.bin / 'orca').write_text(FAKE_ORCA.replace("elif cmd == ['terminal', 'read']:",
            "elif cmd == ['bot', 'item'] and args[2] == 'show':\n    save()\n    print(json.dumps(%r))\nelif cmd == ['terminal', 'read']:" % wrapped))
        done = self.run_cli('adopt', '187', '--repo', REPO)
        self.assertEqual(done.returncode, 0, done.stderr)
        made = self.db()['issues'][0]
        self.assertEqual(made['title'], 'Export the table as CSV')
        self.assertIn('Done means: CSV opens in Excel', made['body'])

    def test_a_held_adoption_starts_nothing(self):
        self.seed()
        done = self.run_cli('adopt', '187', '--file', self.item(), '--repo', REPO, '--hold')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.labels(1), {'step:grill', 'needs:owner'})
        tick = self.run_cli('tick')
        self.assertNotIn('start-worker', [a['action'] for a in self.actions(tick)])


class Launchd(Dispatch):
    def test_a_dry_run_agent_ticks_with_dry_run_under_its_own_label(self):
        import plistlib
        agents = self.root / 'agents'
        self.seed()
        done = self.run_cli('launchd', 'install', '--dry-run', '--no-load', '--plist-dir', str(agents))
        self.assertEqual(done.returncode, 0, done.stderr)
        plist = plistlib.loads((agents / 'com.software-factory.dispatch-dry.plist').read_bytes())
        self.assertEqual(plist['ProgramArguments'][-2:], ['tick', '--dry-run'])
        self.assertEqual(plist['StartInterval'], 600)
        self.assertFalse(list(agents.glob('com.software-factory.dispatch.plist')))         # the live agent is a separate plist
        self.assertEqual(self.calls('launchctl'), [])                                      # --no-load only writes the file


class GodInstall(unittest.TestCase):
    def run_install(self, dest, *args):
        return subprocess.run([str(ROOT / 'libexec' / 'god-install'), '--dest', str(dest), *args], capture_output=True, text=True, check=False)

    def test_installs_the_router_and_soul_with_pre_cutover_backups_and_restores(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / 'extensions').mkdir()
            (dest / 'SOUL.md').write_text('old soul')
            (dest / 'extensions' / 'god-router.ts').write_text('old router')
            done = self.run_install(dest)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual((dest / 'SOUL.md').read_text(), (ROOT / 'god' / 'SOUL.md').read_text())
            self.assertEqual((dest / 'extensions' / 'god-router.ts').read_text(), (ROOT / 'god' / 'extensions' / 'god-router.ts').read_text())
            self.assertTrue((dest / 'router' / 'core.mjs').is_file())                       # the extension imports ../router/core.mjs
            self.assertEqual((dest / 'SOUL.md.pre-cutover').read_text(), 'old soul')
            self.assertEqual((dest / 'extensions' / 'god-router.ts.pre-cutover').read_text(), 'old router')
            self.assertEqual(self.run_install(dest).returncode, 0)                          # a second run keeps the first backup
            self.assertEqual((dest / 'SOUL.md.pre-cutover').read_text(), 'old soul')
            back = self.run_install(dest, '--restore')
            self.assertEqual(back.returncode, 0, back.stderr)
            self.assertEqual((dest / 'SOUL.md').read_text(), 'old soul')
            self.assertEqual((dest / 'extensions' / 'god-router.ts').read_text(), 'old router')

    def test_a_fresh_home_gets_the_files_and_no_backup(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_install(tmp).returncode, 0)
            self.assertTrue((Path(tmp) / 'SOUL.md').is_file())
            self.assertEqual(list(Path(tmp).rglob('*.pre-cutover')), [])


if __name__ == '__main__':
    unittest.main()
