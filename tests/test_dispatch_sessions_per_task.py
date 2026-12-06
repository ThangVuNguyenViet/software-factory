"""ADR 0024 (owner, 5 Dec 2026): a task has at most one design session and one implementor (critics are the implementor's
pi-subagents children, never Orca workers). Counted over a whole task: the build start, a CI failure (verify-failed), the owner's
Send back at the merge gate, and a new issue folded into the task."""

import json
import unittest

from tests.test_dispatch_tracer import REPO, Dispatch, issue
from dispatcher import ledger

DESIGN = 'ctx_aaaaaaaaa001'


class SessionsPerTask(Dispatch):
    def block(self, workers, artifacts):
        return {'body': ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': workers, 'artifacts': artifacts}) + '\n```',
                'url': 'https://x/issues/7#issuecomment-71'}

    def issue7(self):
        return next(i for i in self.db()['issues'] if i['number'] == 7)

    def edit7(self, step=None, comment=None):
        db = self.db()
        i = next(i for i in db['issues'] if i['number'] == 7)
        if step:
            i['labels'] = [l for l in i['labels'] if not l['name'].startswith('step:')] + [{'name': f'step:{step}'}]
        if comment:
            i['comments'].append({'body': comment, 'url': f'https://x/issues/7#issuecomment-{900 + len(i["comments"])}'})
        self.state_file.write_text(json.dumps(db))

    def workers(self):
        block = next(c['body'] for c in self.issue7()['comments'] if ledger.WORKERS_MARK in c['body'])
        return json.loads(block.split('```json\n')[1].split('\n```')[0])['workers']

    def finish_build(self):
        """The implementor reported its PR (what worker-done records), and the task moved on to verify."""
        db = self.db()
        i = next(i for i in db['issues'] if i['number'] == 7)
        c = next(c for c in i['comments'] if ledger.WORKERS_MARK in c['body'])
        data = json.loads(c['body'].split('```json\n')[1].split('\n```')[0])
        for w in data['workers']:
            if w['role'] == 'build':
                w['done'] = True
        data['artifacts'].update({'pr': '12', 'review-page': '/tmp/page/index.html'})
        c['body'] = ledger.WORKERS_MARK + '\n```json\n' + json.dumps(data) + '\n```'
        self.state_file.write_text(json.dumps(db))

    def counts(self):
        names = self.started_names()
        return sum(n.endswith(('-grill', '-prototype')) for n in names), sum(n.endswith('-build') for n in names), names

    def test_one_design_session_and_one_implementor_across_a_ci_failure_a_send_back_and_a_fold(self):
        design = {'dispatch': DESIGN, 'run': 'run_0123456789ab', 'machine': 'local', 'role': 'grill', 'step': 'grill', 'sent': ['grill']}
        self.seed(issue(step='build', labels=['approved:grill'], title='Export the report as CSV', body='Write src/export.py.',
                        extra=[self.block([design], {})]),
                  prs={'12': {'head': 'a' * 40, 'files': ['src/export.py'], 'diff': 'x'}})
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {DESIGN: {'dispatchId': DESIGN, 'runId': 'run_0123456789ab', 'state': 'ready',
                                                                      'stage': 'input_accepted', 'liveness': 'live', 'terminal': 'term_d'}}}
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick')                                         # the build starts the implementor, fresh
        self.assertEqual(self.counts()[:2], (0, 1), self.counts())
        implementor = next(w['dispatch'] for w in self.workers() if w['role'] == 'build')

        self.finish_build()
        self.edit7(step='verify')
        self.run_cli('verify-failed', f'{REPO}#7', '--why', 'CI: test_export fails')   # a CI failure goes back to build
        self.run_cli('tick')
        self.finish_build()
        self.edit7(step='merge-gate', comment='dispatch: merge-gate -> build: owner Send back: keep the header row')
        self.edit7(step='build')
        self.run_cli('tick')                                         # the Send back goes to the same implementor
        fold = issue(number=8, step='grill', title='Export: quote commas', body='src/export.py splits on commas inside quotes.')
        db = self.db()
        db['issues'].append(fold)
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick')                                         # #8 folds into #7: the implementor is told, nothing starts

        design_n, impl_n, names = self.counts()
        self.assertLessEqual(design_n, 1, names)
        self.assertEqual(impl_n, 1, names)
        sends = [c for c in self.calls('orca', 'orchestration', 'send') if c[c.index('--to') + 1] == f'dispatch:{implementor}']
        self.assertTrue(sends, self.calls('orca', 'orchestration', 'send'))      # later messages reach the same implementor
        self.assertFalse([c for c in self.calls('orca', 'orchestration', 'send') if c[c.index('--to') + 1] == f'dispatch:{DESIGN}'])


    def test_a_task_in_flight_whose_design_session_was_told_to_build_keeps_it(self):
        # carehub#1162, 5 Dec 2026: under ADR 0019 the design session got the build; ADR 0024 must not start a second session for it
        design = {'dispatch': DESIGN, 'run': 'run_0123456789ab', 'machine': 'local', 'role': 'prototype', 'step': 'prototype',
                  'sent': ['prototype', 'build']}
        self.seed(issue(step='build', labels=['approved:grill'], title='Batch API', body='Move offline work to batch.',
                        extra=[self.block([design], {})]))
        self.run_cli('tick')
        self.assertEqual(self.starts(), [])


if __name__ == '__main__':
    unittest.main()
