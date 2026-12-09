"""sf#818 (ADR 0034): each new path a message takes between the owner and a task, tested from its sender to what the receiver gets, through
the real bin/dispatch and GOD's real router code (god/router/core.mjs), with fake gh and orca.
- A decision on the review page (the owner's Hold) -> the tick -> GOD's Needs-you sync -> one comment on the task's item.
- The owner's words typed in the task's item (Orca's items mail to GOD) -> GOD's router -> dispatch item-reply -> the task's worker."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_merge import HEAD1, block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402
from test_dispatch_item_thread import items_mail  # noqa: E402

# GOD's router, as god-router.ts runs it: bin/dispatch for `run`, and a recorder for the orca CLI (the item writes GOD's process makes)
NODE = r'''
import { spawnSync } from 'node:child_process'
import { route, postReplies, syncNeedsYou } from 'file://%(core)s'
const [mode, text] = [process.argv[1], process.argv[2] || '']
const argv = JSON.parse(process.env.DISPATCH_ARGV)
const run = (args, stdin = '') => { const d = spawnSync(argv[0], [...argv.slice(1), ...args], { input: stdin, encoding: 'utf8' }); return { code: d.status ?? 1, stdout: d.stdout ?? '' } }
const orcas = []
const orca = async (args) => { orcas.push(args); return { code: 0, stdout: '' } }
if (mode === 'sync') await syncNeedsYou(run, orca)
else { const got = route(text, run); await postReplies(got.replies, orca); orcas.push(['handled', String(got.handled)]) }
console.log(JSON.stringify(orcas))
'''


class Paths(Dispatch):
    def setUp(self):
        super().setUp()
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / 'items.json').write_text(json.dumps({f'{REPO}#7': '44'}))

    def god(self, mode, text=''):
        env = {**os.environ, 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file), 'FAKE_CALLER': 'chat-1',
               'GOD_STATE_DIR': str(self.root / 'godstate'), 'GOD_SPAWN_GATE': str(self.root / 'gate.sh'), 'HOLD_TARGETS': '',
               'DISPATCH_ARGV': json.dumps([sys.executable, str(ROOT / 'bin' / 'dispatch'), '--config', str(self.config), '--state', str(self.home)])}
        done = subprocess.run(['node', '--input-type=module', '-e', NODE % {'core': ROOT / 'god' / 'router' / 'core.mjs'}, mode, text],
                              capture_output=True, text=True, env=env, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def at_gate(self):
        return issue(step='merge-gate', labels=['approved:grill'],
                     comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})])

    def test_the_owners_hold_on_the_review_page_shows_on_the_tasks_item_once(self):
        self.seed(self.at_gate(), prs={'12': pr()})
        self.run_cli('tick')                     # what the issue said before (the spec approval) is history, never posted
        held = self.run_cli('review-answer', f'{REPO}#7', '--head', HEAD1, '--choice', 'hold', '--note', '')
        self.assertEqual(held.returncode, 0, held.stderr)
        self.run_cli('tick')
        comments = [c for c in self.god('sync') if c[:3] == ['bot', 'item', 'comment']]
        self.assertEqual(comments, [['bot', 'item', 'comment', '44', '--text', 'Held.']])
        self.run_cli('tick')
        self.assertEqual([c for c in self.god('sync') if c[:3] == ['bot', 'item', 'comment']], [])

    def test_merge_typed_in_the_item_reaches_the_tasks_worker_as_words_and_merges_nothing(self):
        self.seed(self.at_gate(), prs={'12': pr()})
        got = self.god('route', items_mail(44, 'Add the export button', 'e5001', 'merge'))
        self.assertEqual(got[-1], ['handled', 'true'])
        sends = [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]
        self.assertEqual(len(sends), 1)
        body = Path(sends[0][sends[0].index('--body-file') + 1]).read_text()
        self.assertIn('\n\nmerge\n\n', body)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        labels = [l['name'] for l in self.db()['issues'][0]['labels']]
        self.assertNotIn('approved:merge', labels)


if __name__ == '__main__':
    import unittest
    unittest.main()
