"""A lost worker is replaced in its own workspace, under its own Orca Task; after two failed retries its work is saved and pushed,
its workspace removed, and one worker starts on the same branch (owner, 9 Dec 2026; dispatcher/replacement.py).

The case: on 9 Dec 2026 resume_lost started ten replacements, each in a new `<name>-2` worktree on a new branch, and left the old
worktrees (123 staged changes in carehub-1146-build, 98 in paino-165-build) next to them under the same name. These tests drive
replacement.replace with a fake IO that records every effect, so the order of the effects is what is checked: never two workspaces
for one task and step, never a removal before the work is saved."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dispatcher import replacement, workers
from dispatcher.ledger import WorkerRef
from dispatcher.workers import OrcaError

OLD = WorkerRef('ctx_old000000001', 'run_1', 'local', 'build', 'build', task='task_aaaaaaaaaaaa')


class FakeIO:
    def __init__(self, lost, save=None, save_error=None):
        self.lost, self.saved, self.save_error, self.log = lost, save or {'branch': 'me/app-7-build', 'wip': None}, save_error, []
        self.folders = {(lost.ref.machine, lost.path)} if lost.path else set()

    def read(self, ref):
        self.log.append(('read', ref.dispatch))
        return self.lost

    def stop(self, ref):
        self.log.append(('stop', ref.dispatch))

    def save(self, machine, path, name):
        self.log.append(('save', machine, path))
        if self.save_error:
            raise replacement.SaveFailed(self.save_error)
        return self.saved

    def remove(self, machine, path):
        self.log.append(('remove', machine, path))
        self.folders.discard((machine, path))

    def create(self, machine, repo, name, branch):
        self.log.append(('create', machine, name, branch))
        path = f'/w/{machine}/{name}'
        assert not self.folders, f'a second workspace for one task and step: {self.folders} and {path}'
        self.folders.add((machine, path))
        return path


class Starts:
    """The start callback: records each start; `refuse` lists Orca errors for the next calls."""

    def __init__(self, *refuse):
        self.calls, self.refuse = [], list(refuse)

    def __call__(self, machine, where=None, retry_of=None, note=''):
        self.calls.append({'machine': machine, 'where': where, 'retry_of': retry_of, 'note': note})
        if self.refuse:
            raise OrcaError(self.refuse.pop(0))
        return WorkerRef(f'ctx_new{len(self.calls):09d}', 'run_1', machine, 'build', 'build', task=(retry_of or ('task_new',))[0])


def lost(path='/w/local/app-7-build', state='ready', task='task_aaaaaaaaaaaa', machine='local'):
    return replacement.Lost(WorkerRef('ctx_old000000001', 'run_1', machine, 'build', 'build'), task, path, state)


class Replace(unittest.TestCase):
    def replace(self, io, start, move_to=lambda: 'my-pc', branch_hint=None, retries=0):
        return replacement.replace(OLD, 'acme/app', 'app-7-build', retries, start, move_to, branch_hint=branch_hint, io=io)

    def test_a_lost_worker_is_retried_in_its_own_workspace_under_its_own_task(self):
        io, start = FakeIO(lost()), Starts()
        done = self.replace(io, start)
        self.assertEqual(done.how, 'retry')
        self.assertEqual(start.calls[0]['retry_of'], ('task_aaaaaaaaaaaa', 'ctx_old000000001'))
        self.assertEqual((start.calls[0]['machine'], start.calls[0]['where']), ('local', None))     # Orca keeps its workspace
        self.assertEqual([e[0] for e in io.log], ['read', 'stop'])          # the open Dispatch is settled first; nothing saved or removed
        self.assertIn('same workspace', start.calls[0]['note'])

    def test_a_settled_dispatch_is_retried_without_a_stop(self):
        io, start = FakeIO(lost(state='failed')), Starts()
        self.replace(io, start)
        self.assertEqual([e[0] for e in io.log], ['read'])

    def test_after_two_failed_retries_the_work_is_saved_then_the_workspace_removed_then_one_worker_starts_on_the_same_branch(self):
        for n in range(replacement.RETRIES):
            self.assertEqual(self.replace(FakeIO(lost()), Starts(), retries=n).how, 'retry')
        io, start = FakeIO(lost()), Starts()
        done = self.replace(io, start, retries=replacement.RETRIES)
        self.assertEqual(done.how, 'move')
        self.assertEqual([e[0] for e in io.log], ['read', 'stop', 'save', 'remove', 'create'])    # stopped before the save
        self.assertEqual(io.log[-1], ('create', 'my-pc', 'app-7-build', 'me/app-7-build'))     # same name, same branch: never -2
        self.assertEqual(start.calls[0]['where'], '/w/my-pc/app-7-build')
        self.assertEqual(start.calls[0]['retry_of'], ('task_aaaaaaaaaaaa', 'ctx_old000000001'))     # still the same Orca Task

    def test_a_failed_save_removes_nothing_and_starts_nothing(self):
        io, start = FakeIO(lost(), save_error='push refused'), Starts()
        with self.assertRaises(replacement.SaveFailed):
            self.replace(io, start, retries=replacement.RETRIES)
        self.assertEqual([e[0] for e in io.log], ['read', 'stop', 'save'])
        self.assertEqual(start.calls, [])
        self.assertEqual(io.folders, {('local', '/w/local/app-7-build')})

    def test_work_that_did_not_fit_on_its_branch_is_named_to_the_new_worker(self):
        io = FakeIO(lost(task=None), save={'branch': 'me/app-7-build', 'wip': 'wip/me/app-7-build-20261209'})
        start = Starts()
        done = self.replace(io, start)
        self.assertEqual((done.branch, done.wip), ('me/app-7-build', 'wip/me/app-7-build-20261209'))
        self.assertIn('wip/me/app-7-build-20261209', start.calls[0]['note'])

    def test_a_detached_workspace_continues_on_its_wip_branch(self):
        io = FakeIO(lost(task=None), save={'branch': None, 'wip': 'wip/app-7-build-20261209'})
        done = self.replace(io, Starts())
        self.assertEqual((done.branch, done.wip), ('wip/app-7-build-20261209', None))

    def test_a_retry_orca_refuses_moves_once(self):
        io, start = FakeIO(lost()), Starts('task_not_startable: cannot retry from Dispatch ctx_old000000001')
        done = self.replace(io, start)
        self.assertEqual(done.how, 'move')
        self.assertEqual(len(start.calls), 2)
        self.assertEqual([e[0] for e in io.log], ['read', 'stop', 'save', 'remove', 'create'])

    def test_a_task_with_an_active_dispatch_is_orcas_lock_and_moves_nothing(self):
        io, start = FakeIO(lost()), Starts('task_not_startable: Task task_aaaaaaaaaaaa is dispatched; only a ready Task can start.')
        with self.assertRaises(replacement.Busy):
            self.replace(io, start)
        self.assertNotIn('save', [e[0] for e in io.log])
        self.assertNotIn('remove', [e[0] for e in io.log])

    def test_a_gone_folder_starts_on_the_tasks_branch_with_nothing_to_save(self):
        io, start = FakeIO(lost(path=None, state='gone')), Starts()
        done = self.replace(io, start, branch_hint='me/app-7-build')
        self.assertEqual([e[0] for e in io.log], ['read', 'create'])
        self.assertEqual((done.how, done.branch), ('move', 'me/app-7-build'))

    def test_with_no_machine_to_go_to_the_old_workspace_stays(self):
        io = FakeIO(lost())
        with self.assertRaises(replacement.NoRoom):
            self.replace(io, Starts(), move_to=lambda: None, retries=replacement.RETRIES)
        self.assertEqual([e[0] for e in io.log], ['read'])


class FakeOrca:
    """Orca's worktree table on one machine: `create` of a taken name makes `<name>-2`, as Orca did on 9 Dec 2026."""

    def __init__(self, rows):
        self.rows, self.calls = list(rows), []

    def __call__(self, cmd, machine='local'):
        self.calls.append(cmd[:2])
        if cmd[:2] == ['worktree', 'list']:
            return json.dumps({'result': {'worktrees': self.rows}})
        if cmd[:2] == ['worktree', 'rm']:
            path = cmd[cmd.index('--worktree') + 1].split(':', 1)[1]
            self.rows = [r for r in self.rows if r['path'] != path]
            return '{}'
        if cmd[:2] == ['worktree', 'create']:
            name = cmd[cmd.index('--name') + 1]
            taken = {r['displayName'] for r in self.rows}
            shown = name if name not in taken else f'{name}-2'
            self.rows.append({'displayName': shown, 'path': f'/w/{shown}'})
            return json.dumps({'result': {'worktree': {'path': f'/w/{shown}'}}})
        raise AssertionError(cmd)


class Create(unittest.TestCase):
    """IO.create makes the one worktree of a task and step: a second create of the same name never makes `-2`."""

    def create(self, rows, folders):
        orca = FakeOrca(rows)
        with mock.patch.object(workers, '_orca', orca), \
                mock.patch.object(replacement.resume, 'folder_exists', lambda m, p: p in folders):
            path = replacement.IO().create('local', 'acme/app', 'app-7-build', 'me/app-7-build')
        return path, orca

    def test_a_move_whose_start_failed_reuses_its_worktree_on_the_next_tick(self):
        path, orca = self.create([{'displayName': 'app-7-build', 'path': '/w/app-7-build'}], {'/w/app-7-build'})
        self.assertEqual(path, '/w/app-7-build')
        self.assertEqual([r['displayName'] for r in orca.rows], ['app-7-build'])

    def test_an_entry_whose_folder_is_gone_is_removed_before_the_one_worktree_is_made(self):
        path, orca = self.create([{'displayName': 'app-7-build', 'path': '/w/app-7-build'}], set())
        self.assertEqual(path, '/w/app-7-build')
        self.assertEqual([r['displayName'] for r in orca.rows], ['app-7-build'])
        self.assertIn(['worktree', 'rm'], orca.calls)

    def test_a_free_name_is_created(self):
        path, orca = self.create([{'displayName': 'main', 'path': '/w/main', 'isMainWorktree': True}], {'/w/main'})
        self.assertEqual(path, '/w/app-7-build')


class Save(unittest.TestCase):
    """The save script on a real git checkout: staged, unstaged and untracked work ends on the branch on origin, or on a wip branch."""

    def git(self, *args, cwd):
        return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.origin, self.work = root / 'origin.git', root / 'work'
        self.git('init', '-q', '--bare', '-b', 'main', str(self.origin), cwd=root)
        self.git('clone', '-q', str(self.origin), str(self.work), cwd=root)
        for k, v in (('user.email', 't@t'), ('user.name', 't')):
            self.git('config', k, v, cwd=self.work)
        (self.work / 'a.txt').write_text('a\n')
        self.git('add', '.', cwd=self.work)
        self.git('commit', '-q', '-m', 'a', cwd=self.work)
        self.git('push', '-q', 'origin', 'HEAD:refs/heads/me/app-7-build', cwd=self.work)
        self.git('checkout', '-q', '-B', 'me/app-7-build', 'origin/me/app-7-build', cwd=self.work)

    def test_uncommitted_work_lands_on_its_branch_on_origin(self):
        (self.work / 'a.txt').write_text('changed\n')
        (self.work / 'new.txt').write_text('new\n')
        self.git('add', 'a.txt', cwd=self.work)
        got = replacement.IO().save('local', str(self.work), 'app-7-build')
        self.assertEqual(got, {'branch': 'me/app-7-build', 'wip': None})
        tip = self.git('rev-parse', 'refs/heads/me/app-7-build', cwd=self.origin)
        self.assertEqual(self.git('show', f'{tip}:new.txt', cwd=self.origin), 'new')
        self.assertEqual(self.git('show', f'{tip}:a.txt', cwd=self.origin), 'changed')

    def test_a_branch_that_moved_on_keeps_its_tip_and_the_work_goes_to_a_wip_branch(self):
        other = self.work.parent / 'other'
        self.git('clone', '-q', '-b', 'me/app-7-build', str(self.origin), str(other), cwd=self.work.parent)
        (other / 'b.txt').write_text('b\n')
        self.git('-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '--allow-empty', '-m', 'moved on', cwd=other)
        self.git('push', '-q', 'origin', 'HEAD', cwd=other)
        moved = self.git('rev-parse', 'refs/heads/me/app-7-build', cwd=self.origin)
        (self.work / 'mine.txt').write_text('mine\n')
        got = replacement.IO().save('local', str(self.work), 'app-7-build')
        self.assertEqual(got['branch'], 'me/app-7-build')
        self.assertTrue(got['wip'].startswith('wip/me/app-7-build-'))
        self.assertEqual(self.git('rev-parse', 'refs/heads/me/app-7-build', cwd=self.origin), moved)
        self.assertEqual(self.git('show', f'refs/heads/{got["wip"]}:mine.txt', cwd=self.origin), 'mine')

    def test_a_push_that_fails_is_a_failed_save(self):
        (self.work / 'mine.txt').write_text('mine\n')
        self.git('remote', 'set-url', 'origin', str(self.work.parent / 'nowhere.git'), cwd=self.work)
        with self.assertRaises(replacement.SaveFailed):
            replacement.IO().save('local', str(self.work), 'app-7-build')


if __name__ == '__main__':
    unittest.main()
