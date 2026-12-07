"""Where the tokens went (owner, 7 Dec 2026): every session on every machine, attributed by cwd, with flags."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dispatcher import spend, weekly  # noqa: E402

REPOS = ['acme/app', 'acme/factory']
WT = '/Users/o/Workspace/app/worktrees/app/app-{n}-{role}'
H = '2026-12-07T{:02d}'
T0 = spend.hour_epoch(H.format(0))


def row(cwd, hours, wakes=None, machine='local'):
    return {'cwd': cwd, 'machine': machine, 'file': cwd + '.jsonl', 'hours': hours, 'wakes': wakes or {}}


class Summary(unittest.TestCase):
    def test_spend_is_split_by_task_role_bot_and_chat_and_what_reached_a_merge(self):
        rows = [row(WT.format(n=3, role='build'), {H.format(1): {'claude-opus-5-5': [10.0, 50, 9000]}}, {H.format(1): 2}),
                row(WT.format(n=3, role='retro'), {H.format(2): {'claude-sonnet-5-5': [0.3, 8, 2000]}}, {H.format(2): 1}, 'brother-vm'),
                row(WT.format(n=4, role='build'), {H.format(2): {'claude-opus-5-5': [6.0, 30, 5000]}}),
                row('/Users/o/.orca/bots/god', {H.format(3): {'claude-haiku-5-5': [1.0, 90, 100]}}),
                row('/Users/o', {H.format(3): {'claude-opus-5-5': [20.0, 70, 7000]}}),
                row(WT.format(n=5, role='build'), {'2026-12-05T01': {'claude-opus-5-5': [99.0, 1, 1]}})]      # before the window
        s = spend.summarize(rows, T0, T0 + 86400, REPOS, merged=['acme/app#3'])
        self.assertEqual(s['total'], 37.3)
        self.assertEqual((s['reached_merge'], s['tasks_not_merged'], s['no_task']), (10.3, 6.0, 21.0))
        self.assertEqual((s['merged_prs'], s['per_merged_pr']), (1, 10.3))
        self.assertEqual(s['by_model'], {'opus': 36.0, 'haiku': 1.0, 'sonnet': 0.3})
        self.assertEqual(s['by_kind'], {'interactive': 20.0, 'task': 16.3, 'bot': 1.0})
        self.assertEqual(s['by_role']['god'], 1.0)
        self.assertEqual(s['by_machine'], {'local': 37.0, 'brother-vm': 0.3})
        self.assertEqual(s['by_repo'], {'acme/app': 16.3})
        self.assertEqual(s['top_tasks'][0]['task'], 'acme/app#3')

    def test_a_worker_woken_many_times_and_spend_after_close_are_flagged(self):
        rows = [row(WT.format(n=7, role='build'), {H.format(h): {'claude-opus-5-5': [1.0, 5, 10]} for h in range(1, 6)},
                    {H.format(h): 2 for h in range(1, 6)}),
                row(WT.format(n=8, role='critic'), {H.format(1): {'claude-opus-5-5': [2.0, 5, 10]}}, {H.format(1): 1})]
        s = spend.summarize(rows, T0, T0 + 86400, REPOS, closed={'acme/app#7': T0 + 3600})
        self.assertEqual([(w['task'], w['wakes']) for w in s['many_wakes']], [('acme/app#7', 10)])
        self.assertEqual(s['after_close'], {'acme/app#7': 4.0})      # hours 2 to 5 start an hour or more after it closed at 01:00

    def test_an_unreachable_machine_gives_no_rows(self):
        def run(*_a, **_k):
            return subprocess.CompletedProcess([], 255, '', 'ssh: connect to host my-pc: Operation timed out')
        self.assertEqual(spend.read_machine('my-pc', 0, run), [])


class Scanner(unittest.TestCase):
    def test_it_reads_each_session_by_hour_and_rereads_only_a_file_that_grew(self):
        with tempfile.TemporaryDirectory() as home:
            d = Path(home, '.pi/agent/sessions/x')
            d.mkdir(parents=True)
            f = d / 's.jsonl'
            lines = [{'type': 'session', 'cwd': WT.format(n=3, role='build')},
                     {'timestamp': '2026-12-07T01:05:00Z', 'message': {'role': 'user', 'content': 'brief'}},
                     {'timestamp': '2026-12-07T01:06:00Z', 'message': {'role': 'assistant', 'model': 'claude-opus-5-5',
                                                                         'usage': {'output': 40, 'cost': {'total': 0.5}}}}]
            f.write_text('\n'.join(json.dumps(x) for x in lines) + '\n')
            env = dict(os.environ, HOME=home)
            scan = lambda: json.loads(subprocess.run([sys.executable, str(spend.SCANNER), '0'], env=env, capture_output=True,      # noqa: E731
                                                     text=True, check=True).stdout)
            got = scan()
            self.assertEqual(got[0]['cwd'], WT.format(n=3, role='build'))
            self.assertEqual(got[0]['hours'], {'2026-12-07T01': {'claude-opus-5-5': [0.5, 1, 40]}})
            self.assertEqual(got[0]['wakes'], {'2026-12-07T01': 1})
            with open(f, 'a') as fh:
                fh.write(json.dumps({'timestamp': '2026-12-07T02:00:00Z', 'message': {'role': 'user', 'content': 'resume'}}) + '\n')
            self.assertEqual(scan()[0]['wakes'], {'2026-12-07T01': 1, '2026-12-07T02': 1})
            self.assertTrue(Path(home, '.cache/session-spend.json').is_file())


class Page(unittest.TestCase):
    def test_the_weekly_page_says_where_the_tokens_went(self):
        s = spend.summarize([row(WT.format(n=3, role='build'), {H.format(1): {'claude-opus-5-5': [10.0, 50, 9000]}}, {H.format(1): 9})],
                            T0, T0 + 86400, REPOS, merged=['acme/app#3'])
        html = weekly.spend_section(s, {'per_merged_pr': 8.0})
        self.assertIn('Where the tokens went', html)
        self.assertIn('+25% on the week before', html)
        self.assertIn('Workers woken many times', html)
        self.assertEqual(weekly.spend_section(None), '')


if __name__ == '__main__':
    unittest.main()
