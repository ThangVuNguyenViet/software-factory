"""#758 (ADR 0035): when three or more open PRs of a repo touch the same file, GOD judges whether the newer ones stack on an older one;
the judgement is kept with its reason, and code refuses a stack the owner's rule does not allow."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import hotfiles  # noqa: E402
from test_dispatch_merge import block, issue, worker  # noqa: E402
from test_dispatch_tracer import Dispatch  # noqa: E402

REPO = 'acme/app'


def task(number, pr, step='build', repo=REPO, stopped=False):
    return SimpleNamespace(id=f'{repo}#{number}', repo=repo, number=number, title=f'Task {number}', step=step, stopped=stopped,
                           artifacts={'pr': str(pr)})


class Groups(unittest.TestCase):
    def test_three_open_prs_on_one_file_make_a_group_oldest_pr_first(self):
        tasks = [task(9, 13), task(7, 11), task(8, 12)]
        files = {REPO: {'11': ['bin/dispatch', 'a.py'], '12': ['bin/dispatch'], '13': ['bin/dispatch', 'b.py']}}
        got = hotfiles.groups(tasks, files)
        self.assertEqual([(g['repo'], g['files'], g['tasks']) for g in got], [(REPO, ['bin/dispatch'], [f'{REPO}#7', f'{REPO}#8', f'{REPO}#9'])])

    def test_two_prs_on_a_file_are_no_group(self):
        self.assertEqual(hotfiles.groups([task(7, 11), task(8, 12)], {REPO: {'11': ['x'], '12': ['x']}}), [])

    def test_files_shared_by_the_same_prs_are_one_group(self):
        files = {REPO: {str(n): ['x', 'y'] for n in (11, 12, 13)}}
        got = hotfiles.groups([task(7, 11), task(8, 12), task(9, 13)], files)
        self.assertEqual([g['files'] for g in got], [['x', 'y']])

    def test_stopped_tasks_closed_prs_and_other_repos_do_not_count(self):
        tasks = [task(7, 11), task(8, 12), task(9, 13, stopped=True), task(10, 14, repo='acme/other'), task(11, 15)]
        files = {REPO: {'11': ['x'], '12': ['x'], '13': ['x']}, 'acme/other': {'14': ['x']}}      # PR 15 is not open
        self.assertEqual(hotfiles.groups(tasks, files), [])


class Judge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.tasks = [task(7, 11, step='merge-gate'), task(8, 12), task(9, 13, step='merge-gate')]
        self.group = {'repo': REPO, 'files': ['bin/dispatch'], 'tasks': [t.id for t in self.tasks], 'key': f'{REPO}:#7,#8,#9'}
        self.asked = []

    def ask(self, answer):
        def fn(prompt):
            self.asked.append(prompt)
            return answer
        return fn

    def test_a_newer_pr_stacks_on_an_older_one_and_the_reason_is_kept(self):
        row = hotfiles.judge(self.state, self.group, self.tasks, self.ask({'stack': [{'task': 8, 'on': 7}], 'why': 'both edit the usage block'}))
        self.assertEqual(row['stack'], [{'task': f'{REPO}#8', 'on': f'{REPO}#7'}])
        self.assertEqual(row['why'], 'both edit the usage block')
        kept = [json.loads(x) for x in hotfiles.log_path(self.state).read_text().splitlines()]
        self.assertEqual([(r['stack'], r['why'], r['files']) for r in kept], [(row['stack'], 'both edit the usage block', ['bin/dispatch'])])
        self.assertIn('bin/dispatch', self.asked[0])
        self.assertIn('Task 8', self.asked[0])

    def test_code_refuses_an_older_pr_on_a_newer_one_a_pr_past_verify_and_a_pr_outside_the_group(self):
        answer = {'stack': [{'task': 7, 'on': 8}, {'task': 9, 'on': 7}, {'task': 8, 'on': 42}], 'why': 'x'}
        row = hotfiles.judge(self.state, self.group, self.tasks, self.ask(answer))
        self.assertEqual(row['stack'], [])
        self.assertEqual(len(row['refused']), 3)

    def test_no_answer_from_the_model_is_no_judgement_and_is_asked_again(self):
        # critic of PR #785: a timeout or a missing model counted for ever as "do not stack"
        self.assertIsNone(hotfiles.judge(self.state, self.group, self.tasks, self.ask(None)))
        row = hotfiles.judge(self.state, self.group, self.tasks, self.ask({'stack': [{'task': 8, 'on': 7}], 'why': 'same block'}))
        self.assertEqual(row['stack'], [{'task': f'{REPO}#8', 'on': f'{REPO}#7'}])

    def test_a_group_is_judged_once(self):
        hotfiles.judge(self.state, self.group, self.tasks, self.ask({'stack': [], 'why': 'independent parts'}))
        self.assertIsNone(hotfiles.judge(self.state, self.group, self.tasks, self.ask({'stack': [], 'why': 'again'})))
        self.assertEqual(len(self.asked), 1)


class HotFileTick(Dispatch):
    """Through bin/dispatch: three open PRs on one file, GOD's answer links the newer one as blocked by the older one."""

    def building(self, number, pr_number):
        return issue(number=number, step='build', labels=['approved:grill'], title=f'Task {number}',
                     comments=[{**block([worker('build', 'build')], {'pr': str(pr_number)}),
                                'url': f'https://x/issues/{number}#issuecomment-{number}55'}])

    def test_the_tick_asks_once_links_the_stack_and_keeps_the_reason(self):
        self.seed(self.building(7, 11), self.building(8, 12), self.building(9, 13),
                  prs={str(n): {'head': c * 40, 'files': ['bin/dispatch'], 'diff': ''} for n, c in ((11, 'a'), (12, 'b'), (13, 'c'))})
        db = self.db()
        db['all_prs'] = [{'number': n, 'headRefOid': c * 40, 'mergeable': 'MERGEABLE', 'files': [{'path': 'bin/dispatch'}]}
                         for n, c in ((11, 'a'), (12, 'b'), (13, 'c'))]
        db['classifier_answer'] = json.dumps({'stack': [{'task': 9, 'on': 8}], 'why': 'both add a command to the usage block',
                                              'ui': False, 'task': None})
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = [a for a in self.actions(done) if a['action'] == 'hot-stack']
        self.assertEqual([(a['task'], a['on']) for a in acts], [(f'{REPO}#9', f'{REPO}#8')], done.stdout)
        body = next(i for i in self.db()['issues'] if i['number'] == 9)['body']
        self.assertIn('Blocked by', body)
        self.assertIn('#8', body)
        rows = [json.loads(x) for x in (self.home / 'stacks.jsonl').read_text().splitlines()]
        self.assertEqual([r['why'] for r in rows], ['both add a command to the usage block'])
        asked = len([c for c in self.calls('classifier') if 'change the same file' in c[1]])
        self.run_cli('tick')
        self.assertEqual(len([c for c in self.calls('classifier') if 'change the same file' in c[1]]), asked)


if __name__ == '__main__':
    unittest.main()
