"""#661: replay benchmarks. Fixed past decisions (benchmarks/replay.jsonl: GOD's and the intake's routing, the ui guess) are asked again
with the prompts of the factory at two pinned commits, the base and the change, and scored against the right answer: the owner's redirect,
or the PR's real files. Runs bin/dispatch against a small git repo holding a copy of dispatcher/ and god/, with a fake model."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

# The fake model reads the prompt the way a model would read the guidance: told to prefer new sessions, it routes to new.
MODEL = r'''#!/usr/bin/env python3
import json, os, sys
text = sys.stdin.read()
with open(os.environ['BENCH_CALLS'], 'a') as f:
    f.write(json.dumps(text[:60]) + '\n')
if 'Does this issue add or change such a screen' in text:
    print(json.dumps({'ui': 'Add the export button' in text, 'why': 'x'}))
else:
    print(json.dumps({'to': 'new' if 'PREFER NEW SESSIONS' in text else 20, 'why': 'x'}))
'''

FACTS = [{'repo': REPO, 'issue': 20, 'topic': 'Onboarding: the whole flow', 'intent': 'Onboarding.', 'step': 'tickets filed',
          'design_doc': None, 'session': 'ctx_aaaaaaaaaaaa', 'machine': 'local', 'tickets': [], 'last_activity': None, 'warm': False}]
SUITE = [
    {'id': 'route_billing', 'kind': 'route', 'repo': REPO, 'from': 'intake of #40', 'idea': 'Add VAT invoices\nTo billing.', 'facts': FACTS,
     'expected': 'new'},
    {'id': 'route_scout', 'kind': 'route', 'repo': REPO, 'from': 'GOD chat', 'idea': 'Let the seller skip the scout', 'facts': FACTS,
     'expected': '20'},
    {'id': f'ui:{REPO}#7', 'kind': 'ui', 'repo': REPO, 'title': 'Add the export button', 'body': 'Export the table as CSV.', 'expected': True},
]


def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


class Bench(Dispatch):
    def setUp(self):
        super().setUp()
        self.factory = self.root / 'factory'
        for name in ('dispatcher', 'god'):
            shutil.copytree(ROOT / name, self.factory / name, ignore=shutil.ignore_patterns('__pycache__'))
        git(self.factory, 'init', '-q')
        git(self.factory, 'add', '-A')
        git(self.factory, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base')
        self.base = git(self.factory, 'rev-parse', 'HEAD')
        route = self.factory / 'dispatcher' / 'route.py'
        route.write_text(route.read_text().replace("GUIDANCE = ('", "GUIDANCE = ('PREFER NEW SESSIONS. ", 1))
        git(self.factory, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qam', 'the change: new guidance')
        self.head = git(self.factory, 'rev-parse', 'HEAD')
        (self.bin / 'classifier').write_text(MODEL)
        self.calls_file = self.root / 'model-calls.jsonl'
        self.calls_file.write_text('')
        self.suite = self.root / 'replay.jsonl'
        self.suite.write_text(''.join(json.dumps(c) + '\n' for c in SUITE))

    def run_cli(self, *args, **kw):
        import os
        os.environ['BENCH_CALLS'] = str(self.calls_file)
        return super().run_cli(*args, **kw)

    def model_calls(self):
        return len(self.calls_file.read_text().splitlines())

    def test_compare_scores_both_pinned_commits_and_names_what_the_change_broke_and_fixed(self):
        self.seed(issue())
        done = self.run_cli('bench', 'compare', '--base', self.base[:10], '--head', 'HEAD', '--factory', str(self.factory),
                            '--suite', str(self.suite))
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual((got['base']['sha'], got['head']['sha']), (self.base, self.head))
        self.assertEqual((got['base']['right'], got['head']['right'], got['cases']), (2, 2, 3))
        self.assertEqual([m['id'] for m in got['regressions']], ['route_scout'])
        self.assertEqual([m['id'] for m in got['fixed']], ['route_billing'])
        self.assertEqual(self.model_calls(), 5)     # the ui prompt is the same at both commits: asked once

    def test_a_case_is_asked_again_only_when_its_prompt_changed(self):
        self.seed(issue())
        self.run_cli('bench', 'run', '--at', self.base, '--factory', str(self.factory), '--suite', str(self.suite))
        before = self.model_calls()
        again = json.loads(self.run_cli('bench', 'run', '--at', self.base, '--factory', str(self.factory), '--suite', str(self.suite)).stdout)
        self.assertEqual(self.model_calls(), before)
        self.assertEqual((again['right'], again['cases']), (2, 3))

    def test_a_case_the_model_gave_no_answer_for_is_skipped_not_scored(self):
        # critic of PR #678: a failed call read as "new" or ui=false, which is the right answer for half the suite
        self.seed(issue())
        (self.bin / 'classifier').write_text(MODEL.replace("if 'Does this issue add", "if 'Add the export button' in text:\n    print('no json')\nelif 'Does this issue add"))
        got = json.loads(self.run_cli('bench', 'run', '--at', self.base, '--factory', str(self.factory), '--suite', str(self.suite)).stdout)
        self.assertEqual((got['right'], got['cases']), (1, 2))
        self.assertEqual([s['id'] for s in got['skipped']], [f'ui:{REPO}#7'])

    def test_compare_for_a_pr_is_recorded_on_its_task_for_that_head(self):
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([worker('build', 'build')], {'pr': '12'})]),
                  prs={'12': pr(head=self.head, files=('dispatcher/route.py',))})
        done = self.run_cli('bench', 'compare', '--base', self.base, '--head', self.head, '--factory', str(self.factory),
                            '--suite', str(self.suite), '--task', f'{REPO}#7', '--pr', '12')
        self.assertEqual(done.returncode, 0, done.stderr)
        arts = json.loads(self.db()['issues'][0]['comments'][-1]['body'].split('```json\n')[1].split('\n```')[0])['artifacts']
        self.assertEqual(arts.get('bench-head'), self.head)
        self.assertIn('1 worse', arts.get('bench', ''))

    def test_freeze_takes_each_recorded_route_with_the_owners_redirect_as_the_answer(self):
        self.seed(issue())
        self.home.mkdir(parents=True, exist_ok=True)
        rows = [{'id': 'route_a', 'idea': 'Dark mode', 'repo': REPO, 'to': 20, 'why': 'looks related', 'from': 'GOD chat',
                 'at': '2026-12-06T10:00:00', 'facts': FACTS},
                {'id': 'route_b', 'idea': 'Dark mode', 'repo': REPO, 'to': 'new', 'why': 'owner: new', 'from': 'GOD chat',
                 'at': '2026-12-06T10:05:00', 'redirect_of': 'route_a'},
                {'id': 'route_c', 'idea': 'Old idea', 'repo': REPO, 'to': 20, 'why': 'x', 'from': 'GOD chat', 'at': '2026-12-05T10:00:00'}]
        (self.home / 'routes.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
        suite = self.root / 'frozen.jsonl'
        for _ in range(2):
            done = self.run_cli('bench', 'freeze', '--suite', str(suite), '--repo', REPO)
            self.assertEqual(done.returncode, 0, done.stderr)
        cases = [json.loads(x) for x in suite.read_text().splitlines()]
        self.assertEqual([(c['id'], c['kind'], c['expected']) for c in cases], [('route_a', 'route', 'new')])   # route_c saw no facts


if __name__ == '__main__':
    unittest.main()
