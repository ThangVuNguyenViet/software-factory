"""loop/scripts/merge_event.py and on_github.py (sf#165): every repository the loop reads has its merges fire the loop, and a merge
fired twice (the ship command, then a Pane's pr.merged reaction) runs the loop once."""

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

import ledger
import merge_event


class MergeEvent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': self.tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_every_ticket_source_on_github_and_the_factory_are_watched_once(self):
        sources = Path(self.tmp.name) / 'sources.json'
        sources.write_text(
            json.dumps(
                {
                    'software-factory': {'trackers': []},
                    'hackathon': {'remote': 'https://github.com/ThangVuNguyenViet/hackathon', 'trackers': []},
                    'nestle-vn': {'remote': 'git@github.com:Braise-Lab/nestle-vn.git', 'trackers': []},
                    'again': {'remote': 'https://github.com/thangvunguyenviet/HACKATHON', 'trackers': []},
                    'local': {'checkout': '~/x', 'trackers': []},
                }
            )
        )
        found = merge_event.repos(env={}, sources_path=sources)
        self.assertEqual(found[1:], ['ThangVuNguyenViet/hackathon', 'Braise-Lab/nestle-vn'])
        self.assertEqual(found[0].lower(), 'thangvunguyenviet/software-factory')
        self.assertEqual(merge_event.repos(env={'REACTOR_REPOS': 'a/b,c/d'}), ['a/b', 'c/d'])

    def test_the_real_sources_cover_every_project_repository(self):
        found = {r.lower() for r in merge_event.repos(env={})}
        for repo in ('thangvunguyenviet/hackathon', 'braise-lab/nestle-vn', 'thangvunguyenviet/braise', 'thangvunguyenviet/paino'):
            self.assertIn(repo, found)

    def test_fire_runs_on_githubs_merge_event_detached_or_waiting(self):
        started = []
        os.environ.pop('MERGE_EVENT_COMMAND', None)  # restored by setUp's patch; other test modules set it
        done = merge_event.fire('o/r', 7, popen=lambda cmd, **kw: started.append((cmd, kw)))
        self.assertEqual(started[0][0][-6:], ['--event', 'merge', '--repo', 'o/r', '--pr', '7'])
        self.assertTrue(started[0][0][1].endswith('on_github.py'))
        self.assertTrue(started[0][1]['start_new_session'])
        self.assertIn('"fire": "merge"', Path(done['log']).read_text())
        waited = merge_event.fire('o/r', 7, wait=True, run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, 'ok', ''))
        self.assertEqual(waited['exit'], 0)

    def test_on_merge_runs_the_repositorys_release_step_detached_in_its_checkout(self):
        sources = Path(self.tmp.name) / 'sources.json'
        sources.write_text(
            json.dumps(
                {
                    'hackathon': {
                        'remote': 'https://github.com/ThangVuNguyenViet/hackathon',
                        'checkout': self.tmp.name,
                        'on_merge': 'release/send.sh',
                        'trackers': [],
                    },
                    'braise': {'remote': 'https://github.com/ThangVuNguyenViet/braise', 'checkout': self.tmp.name, 'trackers': []},
                }
            )
        )
        started = []
        done = merge_event.on_merge('thangvunguyenviet/hackathon', sources_path=sources, popen=lambda cmd, **kw: started.append((cmd, kw)))
        self.assertEqual(started[0][0], ['bash', str(Path(self.tmp.name) / 'release/send.sh')])
        self.assertEqual(started[0][1]['cwd'], Path(self.tmp.name))
        self.assertTrue(started[0][1]['start_new_session'])
        self.assertIn('release/send.sh', Path(done['log']).read_text())
        self.assertIsNone(merge_event.on_merge('ThangVuNguyenViet/braise', sources_path=sources, popen=lambda *a, **k: started.append(a)))
        self.assertEqual(len(started), 1, 'a repository that names no release step starts nothing')

    def test_the_real_sources_send_hackathons_merges_to_the_carehub_release(self):
        sources = json.loads((ROOT / 'loop' / 'ticket-sources.json').read_text())
        self.assertEqual(sources['hackathon']['on_merge'], 'tenants/carehub/deploy/release/send.sh')

    def test_a_panes_pr_merged_event_fires_the_merge_event_for_a_watched_repository(self):
        # sf#343: a merge made elsewhere reaches the loop as the pr.merged event of the PR's Pane watch.
        fired = []
        lines = [
            '{"kind":"_reset","reason":"first-use","generation":2}',
            'WATCH OK',
            json.dumps(
                {
                    'kind': 'pr.merged',
                    'pr': {'number': 711, 'url': 'https://github.com/thangvunguyenviet/HACKATHON/pull/711', 'headOid': 'a'},
                }
            ),
            json.dumps({'kind': 'pr.merged', 'pr': {'number': 5, 'url': 'https://github.com/someone/else/pull/5', 'headOid': 'b'}}),
            json.dumps({'kind': 'pr.checks', 'pr': {'number': 6, 'url': 'https://github.com/a/b/pull/6', 'headOid': 'c'}}),
        ]
        done = merge_event.follow_lines(lines, ['ThangVuNguyenViet/hackathon', 'a/b'], fire=lambda repo, pr: fired.append((repo, pr)))
        self.assertEqual(fired, [('ThangVuNguyenViet/hackathon', 711)])
        self.assertEqual(done, 1)

    def test_follow_streams_panes_pr_merged_events_under_a_named_cursor(self):
        command = merge_event.follow_command(runpane='runpane')
        self.assertEqual(command[:3], ['runpane', 'watch', '--follow'])
        self.assertEqual(command[command.index('--kinds') + 1], 'pr.merged')
        self.assertEqual(command[command.index('--as') + 1], merge_event.CURSOR)
        self.assertEqual(command[command.index('--expire-after') + 1], '0')

    def test_a_second_merge_event_for_one_merge_only_acknowledges(self):
        import on_github

        calls = []
        with (
            mock.patch.object(on_github, 'git', lambda *a: calls.append(a)),
            mock.patch.object(on_github, 'after_merge', lambda *a: calls.append(a)),
        ):
            ledger.record_loop_ran('o/r', 7)
            done = on_github.handle('merge', 'o/r', 7)
        self.assertEqual(calls, [], 'nothing runs again')
        self.assertTrue(done['already'])


if __name__ == '__main__':
    unittest.main()
