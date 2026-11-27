"""pane/steps/matt-batch (sf#336, sf#376; owner 2026-11-26: one page and one decision per PR): ONE `launch` step starts a batch's tickets 3
at a time and waits for every one of them; each ticket's own `done` builds and opens ITS PR's review page, `decide` asks one Merge,
Send back or Hold card for that PR (handed to the orchestrator when Pane shows no card), and `merge` merges that ONE PR at the head
its page showed. runpane and gh are fakes on PATH that log what they were asked; while `launch` waits, the fake runpane finishes the
next ticket in state['complete'] on each look at the runs (it runs that ticket's own `done` step, as its Pane would)."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'matt-batch'

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ['FAKE_STATE']
    state = json.load(open(state_path))
    args = [a for a in sys.argv[1:] if a != '--json']
    if args[:2] == ['profiles', 'runs']:
        if state.get('complete') and not os.environ.get('FAKE_NESTED') and any(f'Member: {state["complete"][0]["ref"]}' in r['prompt'] and r['state'] != 'failed' for r in state['runs']):
            job = state['complete'].pop(0)
            run = next(r for r in reversed(state['runs']) if f'Member: {job["ref"]}' in r['prompt'])
            if not job.get('end_only'):
                kind = job.get('kind', 'pr')
                run['history'] = [{'step': 'build', 'took': 'PR ready', 'summary': f'Built {job["ref"]} test-first'}]
                if kind == 'pr':
                    run['history'].append({'step': job.get('review_step', 'review'), 'took': 'approved', 'summary': f'## Spec\\n\\n- None for {job["ref"]}.'})
                    state['pr'] = {'number': job['pr'], 'url': f'https://github.com/o/r/pull/{job["pr"]}', 'headRefOid': job['head'], 'title': job['ref']}
                else:
                    run['history'][0]['summary'] = f'No change needed: {job["ref"]} already ships'
            json.dump(state, open(state_path, 'w'))
            if not job.get('end_only'):
                scratch = os.path.join(os.environ['FAKE_ROOT'], 'scratch-' + run['paneId'])
                os.makedirs(scratch, exist_ok=True)
                for name, text in (job.get('files') or {}).items():
                    open(os.path.join(scratch, name), 'w').write(text)
                import subprocess
                env = {**os.environ, 'FAKE_NESTED': '1', 'PANE_SESSION_ID': run['paneId'], 'PANE_SCRATCH_DIR': scratch}
                done = subprocess.run([os.environ['FAKE_STEP'], 'done' if job.get('kind', 'pr') == 'pr' else 'none'], env=env, capture_output=True, text=True)
                if done.returncode:
                    sys.stderr.write(done.stderr)
                    open(os.path.join(os.environ['FAKE_ROOT'], 'done-errors.log'), 'a').write(done.stderr)
            state = json.load(open(state_path))
            run = next(r for r in reversed(state['runs']) if f'Member: {job["ref"]}' in r['prompt'])
            run['state'] = 'ended'
            json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True, 'runs': state['runs']}))
    elif args[:2] == ['panes', 'list']:
        print(json.dumps({'ok': True, 'panes': state.get('panes', [])}))
    elif args[:2] == ['panels', 'open']:
        from urllib.parse import unquote, urlparse
        state['opened'] = unquote(urlparse(args[3]).path) if args[3].startswith('file:') else args[3]
        state.setdefault('pages', []).append(state['opened'])
        state.setdefault('open_args', []).append(args[2:])
        json.dump(state, open(state_path, 'w'))
        if os.environ.get('FAKE_PANELS_FAIL'):
            print(json.dumps({'ok': False, 'error': {'message': 'File path must be inside the Pane worktree'}}))
            sys.exit(1)
        # as Pane 2.4.253 answers: --url opens a browser panel and names its url, --file an editor panel and its file
        shown = {'type': 'browser', 'url': args[3]} if args[2] == '--url' else {'type': 'editor', 'filePath': args[3]}
        print(json.dumps({'ok': True, 'paneId': os.environ.get('PANE_SESSION_ID'), 'panelId': f'panel-{len(state["pages"])}', **shown}))
    elif args[:2] == ['pr', 'watch']:
        state.setdefault('watches', []).append(args[2:])
        json.dump(state, open(state_path, 'w'))
        if os.environ.get('FAKE_WATCH_FAILS'):
            sys.exit('runpane: the daemon is not running')
        print(json.dumps({'ok': True}))
    elif args[:1] == ['notify']:
        state.setdefault('cards', []).append(args[1:])
        answers = state.get('answers', [])
        result = answers.pop(0) if answers else {'unavailable': True, 'next': 'Pane is not running'}
        json.dump(state, open(state_path, 'w'))
        if result.get('answer') and os.environ.get('PANE_SESSIONS_DB'):
            # Pane keeps the answered card in its approvals table, with who answered it (sf#412); the caller's result does not say.
            import sqlite3, time
            def arg(name):
                return args[args.index(name) + 1] if name in args else None
            item = {'title': arg('--title'), 'context': arg('--context'), 'choices': json.loads(arg('--choices') or '[]'),
                    'links': json.loads(arg('--links') or '[]'), 'answerSummary': result['answer']}
            by = result.pop('by', 'you')
            now = int(time.time() * 1000)
            with sqlite3.connect(os.environ['PANE_SESSIONS_DB']) as db:
                db.execute('CREATE TABLE IF NOT EXISTS approvals (id TEXT PRIMARY KEY, pane_id TEXT, qn TEXT, state TEXT, item_json TEXT, '
                           'report_json TEXT, answered_by TEXT, created_at INTEGER, ended_at INTEGER)')
                n = db.execute('SELECT count(*) FROM approvals').fetchone()[0] + 1
                db.execute('INSERT INTO approvals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                           (f'Q-{n}', os.environ.get('PANE_SESSION_ID'), f'Q-{n}', 'answered', json.dumps(item), None, by, now, now + 1))
        print(json.dumps(result))
    elif args[:2] == ['profiles', 'launch'] and state.get('busy', 0) > 0:
        state['busy'] -= 1
        state['busy_seen'] = state.get('busy_seen', 0) + 1
        json.dump(state, open(state_path, 'w'))
        sys.exit('runpane: machine_busy: memory pressure is high')
    elif args[:2] == ['profiles', 'launch']:
        profile, prompt = args[2], args[args.index('--prompt') + 1]
        run = {'id': f'run-{len(state["runs"]) + 1}', 'profile': profile, 'prompt': prompt, 'state': 'running',
               **({'state': 'failed', 'error': 'machine_busy: MacBook-Pro is busy: memory pressure high'} if state.get('fail_busy') else {}),
               'paneId': f'pane-{len(state["runs"]) + 1}', 'sessionId': args[args.index('--session') + 1] if '--session' in args else None,
               'history': [], 'updatedAt': '2026-11-20T00:00:00Z'}
        state['runs'].append(run)
        state['launched'].append({'profile': profile, 'prompt': prompt, 'args': args})
        state['fail_busy'] = max(0, state.get('fail_busy', 0) - 1)
        state.setdefault('running_at_launch', []).append(sum(1 for r in state['runs'][:-1] if r['state'] == 'running' and r.get('profile') == 'sf-matt-ticket'))
        json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True, 'run': run}))
    elif args[:2] == ['sessions', 'associate']:
        state.setdefault('associated', []).append(args[2:])
        json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True}))
    elif args[:2] == ['todos', 'list']:
        print(json.dumps({'ok': True, 'todos': state.get('todos', [])}))
    elif args[:1] == ['report']:
        state.setdefault('reports', []).append(args[1:])
        json.dump(state, open(state_path, 'w'))
        at = '2026-11-26T10:00:00.000Z'
        q = args[args.index('--question') + 1] if '--question' in args else ''
        sessions = [] if state.get('no_session') else ['s-1']
        print(json.dumps({'ok': True, 'panelId': 'tab-1', 'sessionIds': sessions, 'report': {'state': 'blocked', 'question': q, 'reportedAt': at}}))
    elif args[:1] == ['inbox']:
        # The orchestrator relayed the card and the person picked its recommended answer.
        card = state['reports'][-1]
        q = card[card.index('--question') + 1]
        if state.get('picks'):  # the person's own picks, in order: a label, or 'a · b' for a card of questions
            pick = state['picks'].pop(0)
            json.dump(state, open(state_path, 'w'))
        else:
            pick = next(c['label'] for c in json.loads(card[card.index('--choices') + 1]) if c.get('recommended'))
        item = {'id': 'in-1', 'panelId': 'tab-1', 'report': {'state': 'blocked', 'question': q, 'reportedAt': '2026-11-26T10:00:00.000Z'}}
        answer = {'id': 'in-1', 'panelId': 'tab-1', 'title': q, 'answer': pick, 'by': 'you', 'answeredAt': '2026-11-26T10:00:01.000Z'}
        print(json.dumps({'ok': True, 'items': [item], 'answers': [answer]}))
    elif args[:2] == ['todos', 'attach']:
        state.setdefault('attached', []).append(args[2:])
        json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True}))
    else:
        sys.exit(f'fake runpane: {args}')
""")

FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ['FAKE_STATE']
    state = json.load(open(state_path))
    args = sys.argv[1:]
    DIFF = 'diff --git a/f{0}.ts b/f{0}.ts\\n--- a/f{0}.ts\\n+++ b/f{0}.ts\\n@@ -1 +1 @@\\n-old\\n+new {0}\\n'
    if args[:2] == ['pr', 'diff']:
        print(state.get('diffs', {}).get(args[2], DIFF.format(args[2])))
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit() and 'state' in args:
        print(json.dumps({'state': 'MERGED' if args[2] in state.get('merged', []) else 'OPEN'}))
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit() and 'headRefName' in args:
        print(json.dumps({'headRefName': state.get('branches', {}).get(args[2], 'pr-' + args[2])}))
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit() and 'mergeable' in args:
        print(json.dumps({'mergeable': 'CONFLICTING' if args[2] in state.get('conflicting', []) else 'MERGEABLE'}))
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit() and 'statusCheckRollup' in args:
        print(json.dumps({'statusCheckRollup': state.get('checks', {}).get(args[2], [])}))
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit() and 'headRefOid' in args:
        print(json.dumps({'headRefOid': state.get('heads', {}).get(args[2], '')}))
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit():
        n = args[2]
        print(json.dumps({'additions': 30, 'deletions': 4, 'files': [
            {'path': f'services/inbox/src/f{n}.ts', 'additions': 20, 'deletions': 4},
            {'path': 'README.md', 'additions': 10, 'deletions': 0}],
            'commits': [{'oid': 'abcdef1234', 'messageHeadline': f'feat: change {n}'}]}))
    elif args[:2] == ['pr', 'view']:
        print(json.dumps(state['pr']))
    elif args[:2] == ['pr', 'merge']:
        state['merges'].append(args[2:])
        if state.get('merge_lands'):  # GitHub merged it, whatever the call answered
            state.setdefault('merged', []).append(args[2])
        failure = state['merge_fail'].pop(0) if state.get('merge_fail') else None
        json.dump(state, open(state_path, 'w'))
        if failure:
            sys.exit(failure)
        if args[2] in state.get('refuse', []):
            sys.exit('head moved')
    else:
        sys.exit(f'fake gh: {args}')
""")


class MattBatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        for name, text in (('runpane', FAKE_RUNPANE), ('gh', FAKE_GH)):
            (bin_dir / name).write_text(text)
            (bin_dir / name).chmod(0o755)
        self.state_path = self.root / 'state.json'
        self.session = self.root / 'session'
        self.save({'runs': [], 'launched': [], 'merges': [], 'pr': {}})
        self.bin = bin_dir

    def save(self, state):
        self.state_path.write_text(json.dumps(state))

    def state(self):
        return json.loads(self.state_path.read_text())

    def add_run(self, pane, prompt, history=(), harness=None):
        state = self.state()
        state['runs'].append({'id': f'own-{pane}', 'paneId': pane, 'prompt': prompt, 'state': 'running', 'repoId': 4,
                              'sessionId': 'session-1', 'history': list(history), 'updatedAt': '2026-11-20T00:00:00Z',
                              'profile': 'sf-matt-pocock', 'harness': harness or {}})  # fmt: skip
        self.save(state)

    def step(self, name, pane, scratch=None, session=True, **files):
        """session=False: the caller is in no Pane Session and no Pane tab, so a card is a notify card."""
        state = self.state()
        state['no_session'] = not session
        self.save(state)
        scratch = scratch or self.root / f'scratch-{pane}'
        scratch.mkdir(exist_ok=True)
        for file, content in files.items():
            (scratch / f'{file}.json').write_text(json.dumps(content))
        if name == 'launch' and 'batch' in files and not files.get('unapproved'):
            self.approve_all(scratch, files['batch'])
        env = {**{k: v for k, v in os.environ.items() if k not in ('PANE_PANEL_ID', 'PANE_SESSION_DIR', 'PANE_ORCHESTRATION_SESSION_ID')}, 'FAKE_STATE': str(self.state_path), 'SF_PANE_PATH_PREFIX': str(self.bin),
               'SHIP_LEDGER_DIR': str(self.root / 'ledger'), 'MERGE_EVENT_COMMAND': 'true',
               'PANE_RUNPANE_BIN': str(self.bin / 'runpane'), 'MATT_BATCH_POLL': '0', 'MATT_BATCH_MERGE_DELAY': '0', 'FAKE_ROOT': str(self.root), 'FAKE_STEP': str(STEP), 'PANE_SESSION_ID': pane, 'PANE_SCRATCH_DIR': str(scratch),
               'PANE_SESSION_DIR': str(self.session), 'PANE_WORKSPACE_PATH': str(self.root), 'SF_CARDS_POLL': '0', 'ARCHIFY_BIN': 'none',
               'SF_PAGE_COMMENTS_SERVER': 'off', 'SF_APPROVALS_DIR': str(self.root / 'approvals'),
               'PANE_SESSIONS_DB': str(self.root / 'sessions.db')}  # fmt: skip
        if not session:  # a caller outside any Pane Session or tab posts notify cards (retro 3); the batch folder stays shared
            env.pop('PANE_SESSION_DIR')
            shared = scratch / 'matt-batches'
            if not shared.exists():
                self.session.joinpath('matt-batches').mkdir(parents=True, exist_ok=True)
                shared.symlink_to(self.session / 'matt-batches')
        return subprocess.run([str(STEP), name], env=env, capture_output=True, text=True, check=False)

    def approve_all(self, scratch, plan):
        """Your approval of every member of `plan`, as the propose step records it after you start them all on its card."""
        sys.path.insert(0, str(ROOT / 'pane'))
        import proposals

        with mock.patch.dict(os.environ, {'SF_APPROVALS_DIR': str(self.root / 'approvals')}):
            ids = [m['ref'] for m in plan.get('members') or []]
            stub = {'workstreams': [{'id': i, 'title': i, 'what': i, 'size': 'S', 'repos': ['o/r'],
                                     'why': [{'quote': 'go', 'source': 'test', 'at': 'now'}]} for i in ids]}  # fmt: skip
            found = proposals.record(stub, dict.fromkeys(ids, 'start'), via='test', by='you')
        (scratch / 'approval.json').write_text(json.dumps({'id': found['id'], 'plan': proposals.digest(plan)}))

    def batch(self):
        (path,) = (self.session / 'matt-batches').glob('*.json')
        return json.loads(path.read_text())

    PRS = (('o/r#402', 10, 'a' * 40), ('o/r#403', 11, 'b' * 40), ('o/r#404', 12, 'c' * 40), ('o/r#405', 13, 'd' * 40))

    def completing(self, jobs):
        state = self.state()
        state['complete'] = [{'ref': ref, 'pr': pr, 'head': head} for ref, pr, head in jobs]
        self.save(state)

    def launch_four(self, harness=None, scratch=None, jobs=None):
        """The whole batch in one launch call: four tickets, three at a time, each finished by its own `done` as the launch waits."""
        self.add_run('entry', 'Build the map in #401', harness=harness)
        self.completing(self.PRS if jobs is None else jobs)
        members = [{'ref': f'o/r#{n}', 'kind': 'build', 'note': ''} for n in (402, 403, 404, 405)]
        done = self.step('launch', 'entry', scratch=scratch, batch={'map': '#401', 'members': members})
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.batch()

    def test_one_launch_builds_three_tickets_at_a_time_waits_for_all_and_launches_no_review(self):
        batch = self.launch_four()
        state = self.state()
        self.assertEqual([l['profile'] for l in state['launched']], ['sf-matt-ticket'] * 4, 'no second profile launch')
        self.assertIn(f'Batch: {batch["id"]}\nMember: o/r#402', state['launched'][0]['prompt'])
        self.assertIn('session-1', state['launched'][0]['args'])
        self.assertEqual(state['associated'][0], ['--session', 'session-1', '--pane', 'pane-2'], 'each ticket run joins the Session')
        self.assertEqual(state['running_at_launch'], [0, 1, 2, 2], 'never more than 3 at a time; a freed slot starts the fourth')
        self.assertEqual({m['status'] for m in batch['members']}, {'ready'})
        self.assertEqual(batch['members'][0]['review'], '## Spec\n\n- None for o/r#402.')
        self.assertEqual(batch['members'][0]['pr'], 10)

    def test_a_ui_tickets_review_is_the_one_its_review_ui_step_wrote(self):
        self.add_run('entry', 'Build #402')
        state = self.state()
        state['complete'] = [{'ref': 'o/r#402', 'pr': 10, 'head': 'a' * 40, 'review_step': 'review-ui'}]
        self.save(state)
        done = self.step('launch', 'entry', batch={'members': [{'ref': 'o/r#402', 'kind': 'build'}]})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.batch()['members'][0]['review'], '## Spec\n\n- None for o/r#402.')

    def test_a_ticket_run_that_ends_without_a_pr_is_failed_and_the_rest_still_get_their_pages(self):
        self.add_run('entry', 'Build the map in #401')
        state = self.state()
        state['complete'] = [{'ref': 'o/r#402', 'end_only': True}, {'ref': 'o/r#403', 'pr': 11, 'head': 'b' * 40}]
        self.save(state)
        members = [{'ref': f'o/r#{n}', 'kind': 'build', 'note': ''} for n in (402, 403)]
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': members})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([m['status'] for m in self.batch()['members']], ['failed', 'ready'])
        self.assertIn('o/r#402: its run ended without a PR', done.stderr)

    def test_a_batch_where_no_ticket_ends_with_a_pr_fails_the_launch(self):
        self.add_run('entry', 'Build #402')
        state = self.state()
        state['complete'] = [{'ref': 'o/r#402', 'end_only': True}]
        self.save(state)
        done = self.step('launch', 'entry', batch={'members': [{'ref': 'o/r#402', 'kind': 'build'}]})
        self.assertEqual(done.returncode, 1)
        self.assertIn('no ticket of batch', done.stderr)

    def test_a_rerun_of_launch_carries_on_with_the_same_batch(self):
        batch = self.launch_four()
        again = self.step('launch', 'entry')
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(len(list((self.session / 'matt-batches').glob('*.json'))), 1)
        self.assertEqual(len(self.state()['launched']), 4, 'nothing was launched twice')
        self.assertEqual(self.batch()['id'], batch['id'])

    def test_done_registers_a_pr_watch_pinned_to_the_recorded_head(self):
        # sf#343: Pane watches every member PR from the moment the batch records its head; nothing of ours polls GitHub.
        self.launch_four()
        pane = next(r['paneId'] for r in self.state()['runs'] if 'Member: o/r#402' in r['prompt'])
        self.assertIn(['--pane', pane, '--url', 'https://github.com/o/r/pull/10', '--head', 'a' * 40], self.state()['watches'])

    def test_a_watch_pane_refuses_stops_done_before_the_batch_records_the_member(self):
        os.environ['FAKE_WATCH_FAILS'] = '1'
        self.addCleanup(os.environ.pop, 'FAKE_WATCH_FAILS', None)
        self.add_run('entry', 'Build #402')
        self.completing([('o/r#402', 10, 'a' * 40)])
        done = self.step('launch', 'entry', batch={'members': [{'ref': 'o/r#402', 'kind': 'build'}]})
        self.assertEqual(done.returncode, 1)
        self.assertIn('no ticket of batch', done.stderr)
        self.assertEqual(
            self.batch()['members'][0]['status'], 'failed', 'done stopped before recording a PR, so the member never became ready'
        )

    def pane_on_branch(self, branch, run_state):
        """A Pane whose worktree has `branch` checked out, pushed and clean, with a run in `run_state`."""
        origin, folder = self.root / 'origin.git', self.root / 'wt-fix'
        subprocess.run(['git', 'init', '-q', '--bare', str(origin)], check=True)
        subprocess.run(['git', 'clone', '-q', str(origin), str(folder)], check=True, capture_output=True)
        for args in (['-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '--allow-empty', '-m', 'x'],
                     ['checkout', '-q', '-b', branch], ['push', '-q', '-u', 'origin', branch]):  # fmt: skip
            subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True)
        state = self.state()
        state['panes'] = [{'id': 'pane-fix', 'name': 'o/r#403: build', 'worktreePath': str(folder)}]
        state['runs'].append({'id': 'old', 'paneId': 'pane-fix', 'prompt': 'o/r#403', 'state': run_state, 'history': []})
        self.save(state)
        return folder

    def test_a_fix_run_opens_on_the_prs_branch_handed_over_by_its_finished_pane(self):
        folder = self.pane_on_branch('pr-11', 'ended')
        self.add_run('entry', 'Fix PR #11')
        members = [{'ref': 'o/r#403', 'kind': 'fix', 'note': 'handle the timeout', 'pr': 11}]
        self.completing([('o/r#403', 11, 'a' * 40)])
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': members})
        self.assertEqual(done.returncode, 0, done.stderr)
        launched = self.state()['launched'][-1]
        self.assertIn('PR: #11 (check out its branch with gh pr checkout 11)', launched['prompt'])
        branch = subprocess.run(['git', '-C', str(folder), 'branch', '--show-current'], capture_output=True, text=True, check=True).stdout
        self.assertEqual(branch.strip(), '', 'the old Pane let go of the branch, so the fix run holds it alone')

    def test_a_fix_whose_branch_a_working_pane_keeps_is_held_and_named_by_the_launch(self):
        self.pane_on_branch('pr-11', 'running')
        self.add_run('entry', 'Fix PR #11 and build #402')
        members = [{'ref': 'o/r#403', 'kind': 'fix', 'note': 'fix PR #11: handle the timeout'},
                   {'ref': 'o/r#402', 'kind': 'build', 'note': ''}]  # fmt: skip
        self.completing([('o/r#402', 10, 'a' * 40)])
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': members})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([l['prompt'].split(':')[0] for l in self.state()['launched']], ['o/r#402'], 'no second branch for #11')
        held = self.batch()['members'][0]
        self.assertEqual(held['status'], 'held')
        self.assertIn('already has Pane "o/r#403: build" (pane-fix)', held['held'])
        self.assertIn('o/r#403: held PR #11 (', done.stdout, 'the launch says which ticket waits and why')

    def test_a_batch_with_every_ticket_held_fails_saying_why(self):
        self.pane_on_branch('pr-11', 'running')
        self.add_run('entry', 'Fix PR #11')
        done = self.step('launch', 'entry', batch={'members': [{'ref': 'o/r#403', 'kind': 'fix', 'note': '', 'pr': 11}]})
        self.assertEqual(done.returncode, 1)
        self.assertIn('every ticket of the batch is held back; o/r#403: ', done.stderr)

    def test_a_batch_launched_on_the_files_harness_passes_none(self):
        self.launch_four()
        for each in self.state()['launched']:
            self.assertNotIn('--harness', each['args'])
            self.assertNotIn('--agent-harness', each['args'])

    def test_a_batch_launched_on_claude_starts_no_ticket_and_says_every_worker_is_pi(self):
        """sf#415: a batch carries its harness to every run it starts; a non-Pi one is refused before Pane is asked."""
        self.add_run('entry', 'Build #402', harness={'griller': 'claude', 'planner': 'claude'})
        done = self.step('launch', 'entry', batch={'members': [{'ref': 'o/r#402', 'kind': 'build'}]})
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('every worker is Pi', done.stderr)
        self.assertEqual(self.state()['launched'], [])

    # One page and one decision per PR (owner, 2026-11-26) ------------------------------------------------------------------

    def test_every_ticket_gets_its_own_page_opened_and_there_is_no_batch_page(self):
        batch = self.launch_four()
        pages = self.state()['pages']
        self.assertEqual(len(pages), 4, 'one page per PR, opened beside its own run')
        self.assertTrue(all(p.endswith('/review.html') for p in pages))
        self.assertEqual([m['page'] for m in batch['members']], pages)
        for member, page in zip(batch['members'], pages):
            html = Path(page).read_text()
            self.assertIn(f'id="pr-{member["pr"]}"', html)
            self.assertIn(f'#{member["pr"]} {member["ref"]}', html)
            self.assertNotIn('id="system"', html, 'no batch system view')
        self.assertFalse(list(self.root.rglob('batch-review.html')))

    def test_a_text_only_page_puts_its_open_diff_before_the_graphs(self):
        script = self.root / 'scripts' / 'ship'
        script.mkdir(parents=True)
        (script / 'diagram-zoom.js').write_text('function zoomDiagrams(root) { /* pan and zoom */ }')
        graph = '## What changes\n\n```mermaid\nflowchart TD\n  A[Inbox] --> B[Export]\n```\n'
        self.add_run('entry', 'Build #402')
        state = self.state()
        state['complete'] = [{'ref': 'o/r#402', 'pr': 10, 'head': 'a' * 40, 'files': {'system.md': graph}}]
        self.save(state)
        done = self.step('launch', 'entry', batch={'members': [{'ref': 'o/r#402', 'kind': 'build'}]})
        self.assertEqual(done.returncode, 0, done.stderr)
        page = Path(self.state()['pages'][0]).read_text()
        self.assertIn('<pre class="mermaid">flowchart TD', page)
        self.assertIn('function zoomDiagrams', page)
        section = page[page.index('id="pr-10"') :]
        self.assertLess(section.index('<details class="diffs" id="pr-10-diff" open>'), section.index('class="graph"'))
        self.assertNotIn('type="range"', page, 'no slider without screens')

    def test_a_ticket_already_in_place_is_done_with_no_pr_and_no_page(self):
        self.add_run('entry', 'Build the map in #401')
        state = self.state()
        state['complete'] = [{'ref': 'o/r#402', 'kind': 'none'}, {'ref': 'o/r#403', 'pr': 11, 'head': 'b' * 40}]
        self.save(state)
        members = [{'ref': f'o/r#{n}', 'kind': 'build', 'note': ''} for n in (402, 403)]
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': members})
        self.assertEqual(done.returncode, 0, done.stderr)
        first = self.batch()['members'][0]
        self.assertEqual((first['status'], first['pr']), ('done', None))
        self.assertIn('No change needed: o/r#402 already ships', first['summary'])
        self.assertEqual(len(self.state()['pages']), 1)

    def ticket_run(self, review='## Spec\n\n- None.', head='a' * 40, number=10, name='solo'):
        """A ticket run on its own (no batch) whose `done` built its page; returns its scratch folder."""
        self.add_run(name, 'o/r#402: build it.\nMember: o/r#402', history=[
            {'step': 'build', 'summary': 'Built o/r#402'}, {'step': 'review', 'summary': review}])  # fmt: skip
        state = self.state()
        state['pr'] = {'number': number, 'url': f'https://github.com/o/r/pull/{number}', 'headRefOid': head, 'title': 'Export CSV'}
        state['heads'] = {str(number): head}
        self.save(state)
        scratch = self.root / f'scratch-{name}'
        done = self.step('done', name, scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        return scratch

    def test_a_ticket_run_on_its_own_builds_and_opens_its_page(self):
        scratch = self.ticket_run()
        self.assertEqual(self.state()['opened'], str(scratch / 'review.html'))
        ticket = json.loads((scratch / 'ticket.json').read_text())
        self.assertEqual((ticket['pr'], ticket['head'], ticket['page']), (10, 'a' * 40, str(scratch / 'review.html')))

    def test_a_rebased_head_with_the_same_diff_reuses_the_page(self):
        scratch = self.ticket_run(head='a' * 40)
        first = (scratch / 'review.html').read_text()
        scratch = self.ticket_run(head='b' * 40, name='solo')
        page = (scratch / 'review.html').read_text()
        builds = [json.loads(line) for line in (scratch / 'page-builds.jsonl').read_text().splitlines()]
        self.assertEqual([b['reused'] for b in builds], [False, True])
        self.assertEqual(builds[0]['patch'], builds[1]['patch'])
        self.assertEqual(first.replace('a' * 40, 'b' * 40).replace('a' * 12, 'b' * 12), page, 'only the sha line moved')
        sidecar = json.loads((scratch / 'review.html.comments.json').read_text())
        self.assertEqual(sidecar['head'], 'b' * 40, 'comments on the reused page go to the new head')
        self.assertIn(sidecar['token'], page, 'the reused page keeps its token')
        state = self.state()
        state['diffs'] = {'10': 'diff --git a/g.ts b/g.ts\n--- a/g.ts\n+++ b/g.ts\n@@ -1 +1 @@\n-old\n+changed\n'}
        self.save(state)
        self.ticket_run(head='c' * 40, name='solo')
        last = json.loads((scratch / 'page-builds.jsonl').read_text().splitlines()[-1])
        self.assertFalse(last['reused'], 'a changed diff draws the page again')

    def answered(self, scratch, answer):
        """decide outside a Session, the notify card answered with the label `answer` (None: Pane is off)."""
        state = self.state()
        state['answers'] = [{'answer': answer}] if answer else [{'unavailable': True, 'next': 'Approvals off'}]
        self.save(state)
        return self.step('decide', 'solo', scratch=scratch, session=False)

    def test_the_decision_is_one_card_for_this_pr_with_its_page_linked(self):
        scratch = self.ticket_run()
        done = self.answered(scratch, 'Merge #10 at head aaaaaaa')
        self.assertEqual(done.returncode, 0, done.stderr)
        (card,) = self.state()['cards']
        self.assertEqual(card[card.index('--title') + 1], 'Are these changes good?')
        choices = json.loads(card[card.index('--choices') + 1])
        self.assertEqual([c['label'] for c in choices],
                         ['Merge #10 at head aaaaaaa', 'Send it back with my note', 'Hold: leave the PR open'])  # fmt: skip
        self.assertEqual([c.get('recommended', False) for c in choices], [True, False, False])
        links = json.loads(card[card.index('--links') + 1])
        self.assertEqual(links[0], {'label': 'review.html', 'path': str(scratch / 'review.html')})
        self.assertEqual(links[1], {'label': 'PR #10', 'url': 'https://github.com/o/r/pull/10'})
        self.assertIn('#10', card[card.index('--context') + 1])
        self.assertEqual(json.loads((scratch / 'decision.json').read_text())['pick'], 'Merge')
        self.assertEqual(self.step('is-merge', 'solo', scratch=scratch).returncode, 0)
        self.assertNotEqual(self.step('is-send-back', 'solo', scratch=scratch).returncode, 0)

    def test_a_pr_with_must_fix_is_recommended_back_and_its_note_reaches_the_builder(self):
        scratch = self.ticket_run(review='## Spec\n\n- Must-Fix: a late timeout can answer twice.')
        state = self.state()
        state['answers'] = [{'answer': 'Send #10 back to fix it (Fix the Must-Fix list: a late timeout can answer twice.)'}]
        self.save(state)
        self.assertEqual(self.step('decide', 'solo', scratch=scratch, session=False).returncode, 0)
        card = self.state()['cards'][0]
        choices = json.loads(card[card.index('--choices') + 1])
        (pick,) = [c['label'] for c in choices if c.get('recommended')]
        self.assertTrue(pick.startswith('Send #10 back'), pick)
        self.assertIn('Merge anyway at head aaaaaaa', [c['label'] for c in choices])
        self.assertIn('a late timeout can answer twice', (scratch / 'sent-back.md').read_text())
        self.assertEqual(self.step('is-send-back', 'solo', scratch=scratch).returncode, 0)

    def test_in_a_session_the_orchestrator_posts_the_card_with_the_pr_and_head(self):
        # Pane D-79: only the orchestrator asks the person; the card goes up as the run's blocked report, and the answer comes back
        # from the inbox.
        scratch = self.ticket_run()
        done = self.step('decide', 'solo', scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        (report,) = self.state()['reports']
        self.assertEqual(report[report.index('--state') + 1], 'blocked')
        self.assertEqual(report[report.index('--question') + 1], 'Are these changes good?')
        self.assertEqual((report[report.index('--pr') + 1], report[report.index('--head') + 1]), ('10', 'a' * 40))
        self.assertEqual(len(json.loads(report[report.index('--choices') + 1])), 3)
        self.assertFalse(self.state().get('cards'), 'no notify card in a Session')
        self.assertEqual(json.loads((scratch / 'decision.json').read_text())['pick'], 'Merge')

    def test_a_card_that_reaches_nobody_goes_to_the_typed_decision(self):
        scratch = self.ticket_run()
        done = self.answered(scratch, None)
        self.assertEqual(done.returncode, 1, 'the profile takes the answer at its typed `decision` ask')
        self.assertFalse((scratch / 'decision.json').exists())
        self.assertEqual(json.loads((scratch / 'final-card.json').read_text())['via'], 'report')
        self.assertEqual(self.step('do-recommended', 'solo', scratch=scratch).returncode, 0, 'Merge is recommended here')

    def test_merge_is_refused_when_the_page_ended_without_its_card(self):
        scratch = self.ticket_run()
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('no decision card', done.stderr)
        self.assertEqual(self.state()['merges'], [])

    def test_the_batch_ends_with_its_report_and_card(self):
        self.launch_four()
        scratch = self.root / 'scratch-entry'
        self.assertIn('| o/r#402 | ready | #10 |', (scratch / 'remains.md').read_text())
        state = self.state()
        state['answers'] = [{'answer': 'Plan the next batch'}]
        self.save(state)
        done = self.step('remains', 'entry', session=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        card = self.state()['cards'][-1]
        self.assertEqual(card[card.index('--title') + 1], 'Are these changes good?')
        self.assertEqual(self.step('is-next', 'entry').returncode, 0, 'every ticket has a PR: plan the next batch')
        self.assertNotEqual(self.step('is-retry', 'entry').returncode, 0)

    def test_failed_tickets_are_recommended_again_and_retry_queues_them(self):
        self.add_run('entry', 'Build the map in #401')
        self.completing(self.PRS[:1])
        state = self.state()
        state['complete'].append({'ref': 'o/r#403', 'end_only': True})
        self.save(state)
        members = [{'ref': f'o/r#{n}', 'kind': 'build', 'note': ''} for n in (402, 403)]
        self.assertEqual(self.step('launch', 'entry', batch={'map': '#401', 'members': members}).returncode, 0)
        state = self.state()
        state['answers'] = [{'answer': 'Start o/r#403 again'}]
        self.save(state)
        self.assertEqual(self.step('remains', 'entry', session=False).returncode, 0)
        self.assertEqual(self.step('is-retry', 'entry').returncode, 0)
        self.assertEqual(self.step('retry', 'entry').returncode, 0)
        self.assertEqual([m['status'] for m in self.batch()['members']], ['ready', 'queued'])

    def test_the_page_asks_each_finding_as_three_answers_and_takes_comments(self):
        scratch = self.ticket_run(review='## Spec\n\n- Must-Fix: a late timeout can answer twice.')
        page = (scratch / 'review.html').read_text()
        self.assertIn('id="pr-10-finding-1"', page)
        self.assertIn('Fix it: a late timeout can answer twice', page)
        self.assertIn('Smaller change: fix only the failing case', page)
        self.assertIn('Keep it as it is', page)
        self.assertIn('id="page-comments"', page)
        sidecar = json.loads((scratch / 'review.html.comments.json').read_text())
        self.assertEqual((sidecar['pr'], sidecar['head'], sidecar['pane']), (10, 'a' * 40, 'solo'))
        self.assertIn(sidecar['token'], page)
        args = self.state()['open_args'][-1]
        self.assertTrue(args[args.index('--url') + 1].startswith('file://'), "rendered in Pane's browser, where the script runs")

    def test_a_reviewer_findings_file_becomes_the_pages_questions(self):
        finding = {'title': 'Export runs on the main thread', 'why': 'Large shops freeze for 4 s', 'change': 'Move the export to a worker',
                   'smaller': 'Stream the CSV in chunks', 'keep': 'the screen freezes for large shops'}  # fmt: skip
        scratch = self.root / 'scratch-solo'
        scratch.mkdir(exist_ok=True)
        (scratch / 'findings.json').write_text(json.dumps([finding]))
        self.ticket_run()
        page = (scratch / 'review.html').read_text()
        self.assertIn('Move the export to a worker', page)
        self.assertIn('Smaller change: Stream the CSV in chunks', page)
        self.assertIn('Cost: the screen freezes for large shops', page)

    def test_send_back_carries_the_pages_comments_as_data(self):
        scratch = self.ticket_run()
        log = {'pr': 10, 'head': 'a' * 40, 'anchor': 'pr-10-graph-1', 'quote': 'Export', 'text': 'Export belongs on Shops', 'at': 'x'}
        stale = dict(log, head='0' * 40, text='an older page')
        (scratch / 'page-comments.jsonl').write_text(json.dumps(stale) + '\n' + json.dumps(log) + '\n')
        state = self.state()
        note = 'Tighten it.\n[page comment] #pr-10-screens on "Save": Save sits below the fold'
        state['answers'] = [{'answer': 'Send it back with my note', 'note': note}]
        self.save(state)
        self.assertEqual(self.step('decide', 'solo', scratch=scratch, session=False).returncode, 0)
        sent = (scratch / 'sent-back.md').read_text()
        self.assertIn('Tighten it.', sent)
        self.assertNotIn('an older page', sent)
        rows = [json.loads(line.split('page-comment: ', 1)[1]) for line in sent.splitlines() if 'page-comment: ' in line]
        self.assertEqual(rows, [
            {'anchor': 'pr-10-graph-1', 'quote': 'Export', 'text': 'Export belongs on Shops'},
            {'anchor': 'pr-10-screens', 'quote': 'Save', 'text': 'Save sits below the fold'},
        ])  # fmt: skip

    def test_merge_merges_only_this_pr_at_the_reviewed_head_and_fires_the_loop(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.state()['merges'], [['10', '--merge', '--match-head-commit', 'a' * 40]])
        log = self.root / 'ledger' / 'merge-events.log'
        self.assertEqual([(e['repo'], e['pr']) for e in map(json.loads, log.read_text().splitlines())], [('o/r', 10)])

    def moved(self, scratch, diff=None, checks=None):
        """The person approved #10 at aaaa; the PR is now at eeee (a rebase), with `diff` and `checks` on the new head."""
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        state = self.state()
        self.cards_at_approval = len(state.get('cards', [])) + len(state.get('reports', []))
        state['heads'] = {'10': 'e' * 40}
        if diff is not None:
            state['diffs'] = {'10': diff}
        if checks is not None:
            state['checks'] = {'10': checks}
        self.save(state)
        return self.step('merge', 'solo', scratch=scratch)

    def test_the_decision_records_the_approved_patch_id_next_to_the_approved_head(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        decision = json.loads((scratch / 'decision.json').read_text())
        ticket = json.loads((scratch / 'ticket.json').read_text())
        self.assertEqual(decision['approvedHead'], 'a' * 40)
        self.assertRegex(decision['approvedPatchId'], r'^[0-9a-f]{40}$')
        self.assertEqual(decision['approvedPatchId'], ticket['patchId'])

    def test_a_same_content_rebase_merges_at_the_new_head_with_no_new_card(self):
        scratch = self.ticket_run()
        # The same change over a main that moved: other line numbers, the same patch-id.
        rebased = 'diff --git a/f10.ts b/f10.ts\n--- a/f10.ts\n+++ b/f10.ts\n@@ -40 +40 @@\n-old\n+new 10\n'
        done = self.moved(scratch, diff=rebased, checks=[{'name': 'gate', 'status': 'COMPLETED', 'conclusion': 'SUCCESS'}])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.state()['merges'], [['10', '--merge', '--match-head-commit', 'e' * 40]])
        state = self.state()
        self.assertEqual(len(state.get('cards', [])) + len(state.get('reports', [])), self.cards_at_approval, 'no new card')
        self.assertRegex(
            done.stdout, r'Merged at eeeeeeeeeeee: same content as approved at aaaaaaaaaaaa, only rebased \(patch-id [0-9a-f]{12}\)\.'
        )
        notes = [json.loads(line) for line in (self.root / 'ledger' / 'notes.jsonl').read_text().splitlines()]
        self.assertIn('only rebased', notes[-1]['text'])

    def test_a_changed_diff_after_the_approval_asks_again_and_merges_nothing(self):
        scratch = self.ticket_run()
        done = self.moved(scratch, diff='diff --git a/f10.ts b/f10.ts\n--- a/f10.ts\n+++ b/f10.ts\n@@ -1 +1 @@\n-old\n+newer\n')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('moved since its page showed aaaaaaaaaaaa, so you are asked again', done.stderr)
        self.assertIn('its content changed', done.stderr)
        self.assertEqual(self.state()['merges'], [])

    def test_red_checks_on_a_same_content_rebase_ask_again(self):
        scratch = self.ticket_run()
        done = self.moved(scratch, checks=[{'name': 'local/gate', 'state': 'FAILURE', '__typename': 'StatusContext'}])
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('checks are not green: local/gate failure', done.stderr)
        self.assertEqual(self.state()['merges'], [])

    # A send-back's fix gets its own page and card before it merges (fix 8, owner 2026-11-26: baron #96-#98) -------------------

    def decision(self, number=10, head='a' * 40):
        path = self.root / 'ledger' / 'decisions' / f'o__r#{number}@{head}.json'
        return json.loads(path.read_text()) if path.is_file() else None

    def test_the_card_records_its_answer_for_the_exact_head(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        self.assertEqual((self.decision() or {}).get('pick'), 'Merge')
        self.assertEqual(json.loads((scratch / 'decision.json').read_text())['head'], 'a' * 40)

    def test_a_held_pr_does_not_merge(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Hold: leave the PR open').returncode, 0)
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('was decided Hold, not Merge', done.stderr)
        self.assertEqual(self.state()['merges'], [])

    def test_a_send_back_pr_without_a_decision_cannot_merge(self):
        # The fix lands in a new PR (#11): its run builds and opens its own page, and no card has been answered for it.
        scratch = self.ticket_run(number=11, head='b' * 40, name='fix')
        done = self.step('merge', 'fix', scratch=scratch)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('no decision card', done.stderr)
        self.assertEqual(self.state()['merges'], [])
        # Even with the card's record forged, the ledger has no Merge for #11 at this head.
        (scratch / 'final-card.json').write_text(json.dumps({'title': 'Are these changes good?', 'artifact': str(scratch / 'review.html'),
            'choices': [{'label': 'Merge it', 'recommended': True}, {'label': 'b'}, {'label': 'c'}]}))  # fmt: skip
        done = self.step('merge', 'fix', scratch=scratch)
        self.assertIn('o/r#11 has no decision for head bbbbbbbbbbbb', done.stderr)
        self.assertEqual(self.state()['merges'], [])

    # Only the person's Merge merges (sf#412: hackathon #1012 merged on a card Autopilot answered) ---------------------------------

    def test_a_card_autopilot_answered_merge_is_kept_as_autopilots_and_merges_nothing(self):
        scratch = self.ticket_run()
        state = self.state()
        state['answers'] = [{'answer': 'Merge #10 at head aaaaaaa', 'by': 'autopilot'}]
        self.save(state)
        self.assertEqual(self.step('decide', 'solo', scratch=scratch, session=False).returncode, 0)
        self.assertEqual((self.decision()['pick'], self.decision()['by']), ('Merge', 'autopilot'))
        (card,) = self.state()['cards']
        self.assertIn('Only your answer merges this PR', card[card.index('--context') + 1])
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('answered by autopilot, not by the person', done.stderr)
        self.assertEqual(self.state()['merges'], [])

    def test_the_persons_answer_is_kept_as_theirs(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        self.assertEqual(self.decision()['by'], 'you')
        self.assertEqual(self.decision()['patchId'], json.loads((scratch / 'ticket.json').read_text())['patchId'])

    def test_a_relayed_card_is_the_persons_answer(self):
        scratch = self.ticket_run()
        self.assertEqual(self.step('decide', 'solo', scratch=scratch).returncode, 0)
        self.assertEqual((self.decision()['by'], self.decision()['approval']), ('you', 'in-1'))

    def test_the_typed_decision_autopilot_answered_merges_nothing(self):
        # Pane's run history says `by: you` for every card answer (Pane 2.4.253); its approvals table says who it was.
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_merge_needs_person import card_row, write_db

        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, None).returncode, 1)
        ask = "Are these changes good? This PR's review page is open beside this run and linked in the run's report"
        write_db(self.root / 'sessions.db', [card_row(id='Q-9', by='autopilot', pane='solo', title=ask, url=None, at=4102444800000,
                                                      answer='Merge it at the reviewed head, or send it back when the page names a Must-Fix')])  # fmt: skip
        self.assertEqual(self.step('do-recommended', 'solo', scratch=scratch).returncode, 0)
        self.assertEqual((self.decision()['by'], self.decision()['approval']), ('autopilot', 'Q-9'))
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertIn('answered by autopilot, not by the person', done.stderr)
        self.assertEqual(self.state()['merges'], [])

    def test_a_new_head_after_a_decision_needs_a_new_page_and_a_new_decision(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Send it back with my note').returncode, 0)
        self.assertEqual(self.decision()['pick'], 'Send back')
        self.assertTrue((scratch / 'sent-back.md').is_file())
        # The builder pushes the fix to the same PR; the run's next `done` builds a new page for the new head.
        state = self.state()
        state['pr']['headRefOid'] = 'c' * 40
        state['heads'] = {'10': 'c' * 40}
        self.save(state)
        self.assertEqual(self.step('done', 'solo', scratch=scratch).returncode, 0)
        self.assertFalse((scratch / 'decision.json').exists(), 'the old decision is not carried to the new head')
        self.assertFalse((scratch / 'final-card.json').exists(), 'nor the old card')
        self.assertNotEqual(self.step('is-merge', 'solo', scratch=scratch).returncode, 0)
        refused = self.step('merge', 'solo', scratch=scratch)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(self.state()['merges'], [])
        # Its own card, answered Merge, for head ccc...: then it merges at that head.
        self.assertEqual(self.answered(scratch, 'Merge #10 at head ccccccc').returncode, 0)
        self.assertEqual(self.decision(head='c' * 40)['pick'], 'Merge')
        self.assertEqual(self.decision()['pick'], 'Send back', "the old head's decision stays as it was")
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.state()['merges'], [['10', '--merge', '--match-head-commit', 'c' * 40]])

    # The page is opened, and code can prove it (owner, 2026-11-26: baron #96-#98 merged with no page seen) ----------------------

    def test_done_records_the_panel_pane_opened_the_page_in(self):
        scratch = self.ticket_run()
        record = json.loads((scratch / 'page-opened.json').read_text())
        self.assertEqual(record['page'], str(scratch / 'review.html'))
        self.assertEqual(record['panelId'], 'panel-1')
        self.assertEqual(record['result'], dict(record['result'], type='browser', url=(scratch / 'review.html').as_uri()))
        opened = self.step('opened', 'solo', scratch=scratch)
        self.assertEqual(opened.returncode, 0, opened.stderr)
        self.assertIn('open in panel panel-1', opened.stdout)

    def test_a_page_pane_did_not_open_stops_done_and_writes_no_ticket(self):
        os.environ['FAKE_PANELS_FAIL'] = '1'
        self.addCleanup(os.environ.pop, 'FAKE_PANELS_FAIL', None)
        self.add_run('solo', 'o/r#402: build it.\nMember: o/r#402', history=[{'step': 'review', 'summary': '## Spec\n\n- None.'}])
        state = self.state()
        state['pr'] = {'number': 10, 'url': 'https://github.com/o/r/pull/10', 'headRefOid': 'a' * 40, 'title': 'Export CSV'}
        self.save(state)
        scratch = self.root / 'scratch-solo'
        done = self.step('done', 'solo', scratch=scratch)
        self.assertEqual(done.returncode, 1)
        self.assertIn('was not opened beside the run', done.stderr)
        self.assertFalse((scratch / 'ticket.json').exists(), 'no decision can be asked for a page nobody saw')

    def test_a_run_with_no_page_opened_record_fails_with_a_note_and_asks_no_card(self):
        scratch = self.ticket_run()
        (scratch / 'page-opened.json').unlink()
        opened = self.step('opened', 'solo', scratch=scratch)
        self.assertEqual(opened.returncode, 1)
        (failed,) = self.state()['reports']
        self.assertEqual(failed[failed.index('--state') + 1], 'failed')
        self.assertIn('never opened', failed[failed.index('--summary') + 1])
        self.assertEqual(failed[failed.index('--pr') + 1], '10')
        self.assertNotIn('cards', self.state())

    def test_a_page_changed_after_it_was_opened_fails_the_gate(self):
        scratch = self.ticket_run()
        (scratch / 'review.html').write_text('<p>another page</p>')
        opened = self.step('opened', 'solo', scratch=scratch)
        self.assertEqual(opened.returncode, 1)
        self.assertIn('changed after it was opened', opened.stderr)

    def test_merge_is_refused_without_the_page_opened_record(self):
        scratch = self.ticket_run()
        (scratch / 'page-opened.json').unlink()
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('never opened', done.stderr)
        self.assertEqual(self.state()['merges'], [])

    def test_the_profile_gates_the_decision_on_the_opened_step(self):
        text = (ROOT / 'pane' / 'profiles' / 'sf-matt-ticket.profile.yaml').read_text()
        self.assertIn('outcomes: { built: opened, failed: page-failed }', text)
        self.assertRegex(
            text, r'opened:\n    run: .*matt-batch" opened\'\n    title: .*\n    outcomes: \{ open: decide, not opened: end \}'
        )

    def test_a_rerun_of_merge_after_the_merge_exits_0_and_merges_nothing(self):
        # sf#408: Pane relaunches an ended step tab and reruns its command; the merge step must not merge or fire the loop again.
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        self.assertEqual(self.step('merge', 'solo', scratch=scratch).returncode, 0)
        state = self.state()
        state['merged'] = ['10']
        self.save(state)
        again = self.step('merge', 'solo', scratch=scratch)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(len(self.state()['merges']), 1, 'the rerun called gh pr merge again')
        self.assertIn('already merged at aaaaaaaaaaaa', again.stdout)
        log = self.root / 'ledger' / 'merge-events.log'
        self.assertEqual(len(log.read_text().splitlines()), 1, 'the rerun fired the merge event again')

    def test_a_pr_merged_at_another_head_is_not_called_merged_by_this_step(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        state = self.state()
        state['merged'] = ['10']
        state['heads'] = {'10': 'f' * 40}
        self.save(state)
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.state()['merges'], [])
        self.assertIn('merged at ffffffffffff, not at the head you approved', (scratch / 'merge-stopped.txt').read_text())

    def test_a_github_5xx_on_merge_is_retried_and_the_pr_merges(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        state = self.state()
        state['merge_fail'] = ['GraphQL: 502 Bad Gateway', 'HTTP 503 Service Unavailable']
        self.save(state)
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.state()['merges']), 3)
        self.assertIn('retrying (1/3)', done.stderr)
        self.assertFalse((scratch / 'merge-stopped.txt').exists())

    def test_a_5xx_after_github_merged_it_is_not_a_failure(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        state = self.state()
        state['merge_fail'] = ['GraphQL: 502 Bad Gateway']
        state['merge_lands'] = True
        self.save(state)
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.state()['merges']), 1)

    def test_a_merge_that_keeps_failing_stops_with_its_reason_in_a_file_and_no_fix_is_queued(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        state = self.state()
        state['merge_fail'] = ['GraphQL: 502 Bad Gateway'] * 5
        self.save(state)
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(len(self.state()['merges']), 3, 'three tries, then stop')
        reason = (scratch / 'merge-stopped.txt').read_text()
        self.assertIn('#10 did not merge at aaaaaaaaaaaa: GraphQL: 502 Bad Gateway', reason)
        self.assertIn('GitHub failed 3 times', reason)
        self.assertEqual(self.state()['launched'], [], 'a transient merge failure starts no fix run')

    def test_a_refusal_that_is_not_transient_is_not_retried(self):
        scratch = self.ticket_run()
        self.assertEqual(self.answered(scratch, 'Merge #10 at head aaaaaaa').returncode, 0)
        state = self.state()
        state['refuse'] = ['10']
        self.save(state)
        done = self.step('merge', 'solo', scratch=scratch)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(len(self.state()['merges']), 1)
        self.assertIn('head moved', (scratch / 'merge-stopped.txt').read_text())

    def test_a_moved_head_leaves_its_reason_in_the_same_file(self):
        # A head that moved with a changed diff (#403 merges a same-content rebase; this one changed its content) is refused.
        scratch = self.ticket_run()
        done = self.moved(scratch, diff='diff --git a/f10.ts b/f10.ts\n--- a/f10.ts\n+++ b/f10.ts\n@@ -1 +1 @@\n-old\n+newer\n')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('moved since its page showed aaaaaaaaaaaa', (scratch / 'merge-stopped.txt').read_text())

    def test_machine_busy_keeps_the_ticket_queued_and_the_launch_waits_then_starts_it(self):
        self.add_run('entry', 'Build the map in #401')
        self.completing(self.PRS[:1])
        state = self.state()
        state['busy'] = 2
        self.save(state)
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': [{'ref': 'o/r#402', 'kind': 'build', 'note': ''}]})
        self.assertEqual(done.returncode, 0, done.stderr)
        state = self.state()
        self.assertEqual(state['busy_seen'], 2, 'two starts were held, the third went through')
        self.assertEqual(len(state['launched']), 1)
        self.assertEqual(self.batch()['members'][0]['status'], 'ready')
        self.assertIn('machine_busy', done.stderr)

    def test_a_start_that_pane_failed_on_machine_busy_goes_back_in_the_queue_and_is_started_again(self):
        self.add_run('entry', 'Build the map in #401')
        self.completing(self.PRS[:1])
        state = self.state()
        state['fail_busy'] = 1
        self.save(state)
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': [{'ref': 'o/r#402', 'kind': 'build', 'note': ''}]})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.state()['launched']), 2, 'the held start, then the retry')
        self.assertEqual(self.batch()['members'][0]['status'], 'ready')
        self.assertIn('queued again', done.stderr)

    def test_the_batch_has_no_page_decide_or_merge_of_its_own(self):
        for gone in ('page', 'apply', 'next'):
            self.assertNotEqual(self.step(gone, 'entry').returncode, 0, gone)


if __name__ == '__main__':
    unittest.main()
