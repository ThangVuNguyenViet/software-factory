"""sf#702 (ADR 0030, design docs/page-and-workspace-lifetime-design.md): the tick resumes an open task whose worker or workspace is lost.

The case it comes from, carehub#1135 (5 Dec 2026): an audit closed the issue by mistake and its grill session was stopped; the issue was
reopened, the owner answered round 1 on the grill page, and no session ever read it. Driven through bin/dispatch with the fake gh and
Orca of test_dispatch_tracer: the grill session is stopped in Orca, a build worker's workspace folder is gone, the owner holds the task,
the rework cap is reached."""

import json
import unittest
from pathlib import Path

from tests.test_dispatch_tracer import Dispatch, issue
from dispatcher import ledger

OLD = 'ctx_aaaaaaaaa001'
RUN = 'run_0123456789ab'


class ResumeLost(Dispatch):
    def block(self, role, step, artifacts, machine='local'):
        ref = {'dispatch': OLD, 'run': RUN, 'machine': machine, 'role': role, 'step': step, 'sent': [step]}
        return {'body': ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': [ref], 'artifacts': artifacts}) + '\n```',
                'url': 'https://x/issues/7#issuecomment-71'}

    def orca_worker(self, **fields):
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {OLD: {'dispatchId': OLD, 'runId': RUN, **fields}}}
        self.state_file.write_text(json.dumps(db))

    def grill_task(self, *comments, labels=(), machine='local'):
        """carehub#1135's shape: at the grill gate, its page up, the owner's answer waiting in the session folder; the session stopped."""
        self.session = self.grill_session()
        artifacts = {'grill-page': 'http://127.0.0.1:46533/', 'grill-session': self.session}
        self.seed(issue(step='grill', labels=labels, title='Safe auto-deploy to staging', body='Deploy main to staging on merge.',
                        extra=[self.block('grill', 'grill', artifacts, machine), *comments]))
        self.orca_worker(state='stopped', stage='server_record')

    def comments(self):
        return [c['body'] for c in next(i for i in self.db()['issues'] if i['number'] == 7)['comments']]

    def workers(self):
        block = next(b for b in self.comments() if ledger.WORKERS_MARK in b)
        return json.loads(block.split('```json\n')[1].split('\n```')[0])['workers']

    def brief(self, start):
        return Path(start[start.index('--spec-file') + 1]).read_text()

    def test_a_grill_session_that_was_stopped_gets_one_fresh_worker_that_drains_the_page_first(self):
        self.grill_task()
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.started_names(), ['app-7-grill'])
        acts = [a for a in self.actions(done) if a['action'] == 'resume-lost']
        self.assertEqual(len(acts), 1, done.stdout)
        self.assertEqual((acts[0]['role'], acts[0]['replaces'], acts[0]['why']), ('grill', OLD, 'worker'))
        brief = self.brief(self.starts()[0])
        self.assertIn(f'pending --session {self.session}', brief)       # the owner's unread answers are read before anything else
        self.assertEqual([w['dispatch'] for w in self.workers()], [acts[0]['dispatch']])      # the fresh session replaces the lost one
        self.assertEqual(len([c for c in self.comments() if c.startswith(ledger.LOST_MARK)]), 1)

    def test_the_next_tick_starts_no_second_worker(self):
        self.grill_task()
        self.run_cli('tick')
        again = self.run_cli('tick')
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(len(self.starts()), 1)
        self.assertNotIn('resume-lost', [a['action'] for a in self.actions(again)])

    def test_a_session_orca_no_longer_knows_is_resumed(self):
        self.grill_task()
        db = self.db()
        db['orca']['deleted'] = [OLD]
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([(a['role'], a['why']) for a in self.actions(done) if a['action'] == 'resume-lost'], [('grill', 'worker')], done.stdout)

    def replaced(self, new):
        """The block after a resume whose last write failed: the lost session still first, its replacement (or the pending start) after it."""
        db = self.db()
        c = next(c for c in db['issues'][0]['comments'] if ledger.WORKERS_MARK in c['body'])
        data = json.loads(c['body'].split('```json\n')[1].split('\n```')[0])
        data['workers'].append({'dispatch': new, 'run': RUN if new != 'pending' else None, 'machine': 'local', 'role': 'grill', 'step': 'grill',
                                'sent': ['grill']})
        c['body'] = ledger.WORKERS_MARK + '\n```json\n' + json.dumps(data) + '\n```'
        if new != 'pending':
            db['orca']['workers'][new] = {'dispatchId': new, 'runId': RUN, 'state': 'ready', 'liveness': 'live', 'stage': 'input_accepted'}
        self.state_file.write_text(json.dumps(db))

    def test_a_replacement_already_recorded_is_not_started_again(self):
        self.grill_task()
        self.replaced('ctx_bbbbbbbbb002')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.starts(), [])

    def test_a_start_still_pending_is_not_started_again(self):
        self.grill_task()
        self.replaced('pending')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.starts(), [])

    def test_a_build_whose_workspace_folder_was_removed_is_resumed_from_its_pr_branch(self):
        self.seed(issue(step='build', labels=['approved:grill'], extra=[self.block('build', 'build', {'pr': '12'})]),
                  prs={'12': {'head': 'a' * 40, 'files': ['src/export.py'], 'diff': 'x', 'branch': 'app-7-build'}})
        self.orca_worker(state='succeeded', liveness='exited', stage='settled',
                         workspace=f'repo-1::{self.root}/worktrees/app-7-build')       # an idle session whose folder a sweep removed
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = [a for a in self.actions(done) if a['action'] == 'resume-lost']
        self.assertEqual([(a['role'], a['why']) for a in acts], [('build', 'workspace')], done.stdout)
        self.assertEqual(self.started_names(), ['app-7-build'])
        self.assertIn('PR #12', self.brief(self.starts()[0]))

    def test_an_idle_worker_whose_folder_is_there_is_left_alone(self):
        (self.root / 'worktrees' / 'app-7-build').mkdir(parents=True)
        self.seed(issue(step='build', labels=['approved:grill'], extra=[self.block('build', 'build', {})]))
        self.orca_worker(state='succeeded', liveness='exited', stage='settled', workspace=f'repo-1::{self.root}/worktrees/app-7-build')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.starts(), [])

    def test_a_task_the_owner_holds_is_not_resumed(self):
        self.grill_task({'body': 'Owner answered "Hold".', 'url': 'https://x/issues/7#issuecomment-80'})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.starts(), [])

    def test_at_the_rework_cap_it_stops_for_the_owner_instead_of_starting_again(self):
        lost = [{'body': f'{ledger.LOST_MARK} the grill worker ctx_old{n} on local was lost (its session ended); ctx_new{n} starts.',
                 'url': f'https://x/issues/7#issuecomment-{80 + n}'} for n in range(3)]
        self.grill_task(*lost)
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.starts(), [])
        self.assertIn(ledger.STOPPED, self.labels())


    def test_over_the_spend_cap_a_lost_worker_stops_for_the_owner_instead_of_starting_again(self):
        # critic on #669: the resume guard knew the rework cap and the hold but not #652's spend cap (dispatcher.yaml max_spend_usd 60)
        self.grill_task({'body': '<!-- dispatch:state -->\nState at grill, 2026-12-06.\nDecided: x\nDone: y\nNext: z\n'
                                 'Spend: session s1 on local (pi claude-opus-5-5): 1,000 tokens, $75.00 in this session so far.',
                         'url': 'https://x/issues/7#issuecomment-90'})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.starts(), [])
        self.assertIn(ledger.STOPPED, self.labels())

    def test_a_machine_whose_orca_does_not_answer_is_waited_on_not_filed(self):
        # #727, #728 (folded): worker-show on brother-vm failed with remote_runtime_unavailable and each tick filed a fix issue
        self.grill_task(machine='brother-vm')
        db = self.db()
        db['orca']['fail'] = {'worker-show': ['remote_runtime_unavailable: Could not connect to the remote Orca runtime.'] * 10}
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'issue', 'create'), [], done.stdout)
        self.assertEqual(self.starts(), [])
        self.assertIn('held', ' '.join(a.get('why', '') for a in self.actions(done) if a['action'] == 'wait'), done.stdout)


class IdleWorker(Dispatch):
    """Owner, 9 Dec 2026: "a LOT of the stuff I've given out are forgotten ... these issue are not picked up". 47 of 54 tasks waited on
    "the build worker to finish" behind a session whose agent process had exited with no worker_done (carehub#1158: "Waiting: CareHub
    inbox and web suites" on 8 Dec, then nothing for a day). Its process is gone, so nothing can wake it: one fresh worker
    replaces it and carries over what its folder holds."""

    block, orca_worker, comments, workers, brief = (ResumeLost.block, ResumeLost.orca_worker, ResumeLost.comments, ResumeLost.workers,
                                                    ResumeLost.brief)

    def build_task(self, progress='2026-12-08T07:03:53.063Z', state='ready', liveness='exited', task='task_000000000aaa'):
        (self.root / 'worktrees' / 'app-7-build').mkdir(parents=True, exist_ok=True)
        self.seed(issue(step='build', labels=['approved:grill'], extra=[self.block('build', 'build', {})]))
        self.orca_worker(state=state, liveness=liveness, stage='input_accepted', progressUpdatedAt=progress, taskId=task,
                         progress='Waiting: CareHub inbox and web suites', workspace=f'repo-1::{self.root}/worktrees/app-7-build')

    def sent_brief(self):
        send = [c for c in self.sends() if '--body-file' in c][-1]
        return Path(send[send.index('--body-file') + 1]).read_text()

    def sends(self):
        return self.calls('orca', 'orchestration', 'send')

    def test_an_idle_session_whose_process_exited_is_replaced_once_and_its_folder_named(self):
        self.build_task()
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = [a for a in self.actions(done) if a['action'] == 'resume-lost']
        self.assertEqual([(a['role'], a['why'], a['how']) for a in acts], [('build', 'idle', 'retry')], done.stdout)
        # owner, 9 Dec 2026: Orca's retry of the same Task, in the same workspace; never a new <name>-2 worktree on a new branch
        start = self.starts()[0]
        self.assertEqual((start[start.index('--task') + 1], start[start.index('--retry-of') + 1]), ('task_000000000aaa', OLD))
        self.assertNotIn('--name', start)
        self.assertEqual(self.calls('orca', 'worktree', 'create'), [])
        self.assertEqual(self.calls('orca', 'worktree', 'rm'), [])
        self.assertIn(f'worker-show --dispatch {OLD}', self.sent_brief())      # the brief follows the retry as a message
        self.assertIn('same workspace', self.sent_brief())
        db = self.db()      # the fresh worker is running: the next tick starts nothing more
        db['orca']['workers'][acts[0]['dispatch']] = {'dispatchId': acts[0]['dispatch'], 'liveness': 'live', 'state': 'ready'}
        self.state_file.write_text(json.dumps(db))
        again = self.run_cli('tick')
        self.assertEqual((again.returncode, len(self.starts())), (0, 1), again.stdout)

    def retried_twice(self):
        """Two retries in place since the last move, as the issue's resumed: lines say."""
        db = self.db()
        db['issues'][0]['comments'] += [{'body': f'{ledger.LOST_MARK} the build worker ctx_r{n} on local was lost (its session sat idle, its '
                                                 f'process gone); ctx_r{n + 1} retries it in the same workspace on local (the same Orca Task).',
                                         'url': f'https://x/issues/7#issuecomment-{90 + n}'} for n in range(2)]
        self.state_file.write_text(json.dumps(db))

    def test_after_two_retries_a_dirty_workspace_is_saved_before_it_is_removed(self):
        # owner, 9 Dec 2026: "if fail continuously, then remove the dead one and spawn new one"; its work first goes to its branch
        folder = self.root / 'worktrees' / 'app-7-build'
        origin = self.root / 'origin.git'
        import subprocess
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(origin)], check=True)
        self.build_task()
        for args in (['init', '-q', '-b', 'me/app-7-build'], ['remote', 'add', 'origin', str(origin)]):
            subprocess.run(['git', '-C', str(folder), *args], check=True)
        (folder / 'wip.txt').write_text('unsaved\n')
        self.retried_twice()
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = [a for a in self.actions(done) if a['action'] == 'resume-lost']
        self.assertEqual([(a['how'], a['branch']) for a in acts], [('move', 'me/app-7-build')], done.stdout + done.stderr)
        shown = subprocess.run(['git', '-C', str(origin), 'show', 'me/app-7-build:wip.txt'], capture_output=True, text=True)
        self.assertEqual(shown.stdout, 'unsaved\n')                         # saved and pushed before anything was removed
        orca = [c[1:3] for c in self.calls('orca') if c[1:3] in (['worktree', 'rm'], ['worktree', 'create'], ['orchestration', 'worker-start'])]
        self.assertEqual(orca, [['worktree', 'rm'], ['worktree', 'create'], ['orchestration', 'worker-start']])
        made = self.calls('orca', 'worktree', 'create')[0]
        self.assertEqual((made[made.index('--name') + 1], made[made.index('--branch') + 1]), ('app-7-build', 'me/app-7-build'))

    def test_a_workspace_that_cannot_be_saved_is_kept_and_the_task_waits_for_the_owner(self):
        self.build_task()                     # its folder is no git checkout: the save fails
        (self.root / 'worktrees' / 'app-7-build' / 'wip.txt').write_text('unsaved\n')
        self.retried_twice()
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.starts(), self.calls('orca', 'worktree', 'rm')), ([], []))
        self.assertTrue((self.root / 'worktrees' / 'app-7-build' / 'wip.txt').exists())
        self.assertIn(ledger.STOPPED, self.labels())
        self.assertTrue(any('saving its workspace failed' in c for c in self.comments()))

    def test_a_running_session_a_fresh_note_or_a_reported_session_is_left_alone(self):
        from datetime import datetime, timezone
        fresh = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
        for kwargs in ({'liveness': 'live'}, {'progress': fresh}, {'state': 'succeeded'}, {'liveness': 'unverifiable'}):
            with self.subTest(**kwargs):
                self.build_task(**kwargs)
                done = self.run_cli('tick')
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual((self.starts(), self.sends()), ([], []), done.stdout)


if __name__ == '__main__':
    unittest.main()
