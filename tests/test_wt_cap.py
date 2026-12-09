"""libexec/wt-cap: deletes only merged, clean, pushed worktrees (ADR 0011, sf#521), and a dispatcher task's workspace only once its task is
closed and no page waits on it (ADR 0030, sf#701). Real git in temp dirs; gh is a fake that answers `pr list` and `issue view`."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

WT_CAP = Path(__file__).resolve().parent.parent / 'libexec' / 'wt-cap'


# Every fake Orca below answers `worktree ps` and `orchestration worker-list` first: from the files in $ORCA_PS and $ORCA_WORKERS when a
# test sets them, else as an Orca with no agent and no worker would. wt-cap keeps every worktree when it cannot read them (9 Dec 2026).
ORCA_STATE = ('if [ "$1 $2" = "worktree ps" ]; then [ -n "$ORCA_PS" ] && { cat "$ORCA_PS"; exit 0; }\n'
              '  echo \'{"ok":true,"result":{"worktrees":[],"totalCount":0,"truncated":false,"hostScope":{"hostIds":["local"],"omittedHostIds":[]}}}\'; exit 0; fi\n'
              'if [ "$1 $2" = "orchestration worker-list" ]; then [ -n "$ORCA_WORKERS" ] && { cat "$ORCA_WORKERS"; exit 0; }\n'
              '  echo \'{"ok":true,"result":{"workers":[],"scope":{"source":"all"}}}\'; exit 0; fi\n')


def fake_cli(path, body):
    """Write an executable fake Orca at `path`: the agent and worker answers above, then `body` (sh, after its #! line)."""
    Path(path).write_text('#!/bin/sh\n' + ORCA_STATE + body)
    Path(path).chmod(0o755)
    return Path(path)


def git(cwd, *a):
    subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a], cwd=cwd, check=True, capture_output=True)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp.name = os.path.realpath(self.tmp.name)
        t = Path(self.tmp.name)
        self.remote, self.repo = t / 'remote.git', t / 'repo'
        git(t, 'init', '--bare', '-b', 'main', str(self.remote))
        git(t, 'clone', str(self.remote), str(self.repo))
        git(self.repo, 'checkout', '-b', 'main')
        (self.repo / 'a').write_text('a')
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-m', 'init')
        git(self.repo, 'push', '-u', 'origin', 'main')
        self.gh = t / 'gh'
        # issue view N: OPEN when N is in $OPEN_ISSUES, an error when in $FAIL_ISSUES, else CLOSED
        self.gh.write_text('#!/bin/sh\n'
                           'if [ "$1" = issue ]; then\n'
                           '  for n in $FAIL_ISSUES; do [ "$n" = "$3" ] && exit 1; done\n'
                           '  for n in $OPEN_ISSUES; do [ "$n" = "$3" ] && { echo \'{"state":"OPEN"}\'; exit 0; }; done\n'
                           '  echo \'{"state":"CLOSED"}\'; exit 0\n'
                           'fi\n'
                           'case "$*" in *"--head $MERGED_BRANCH "*) echo \'[{"number":1}]\';; *) echo "[]";; esac\n')
        self.gh.chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    # `orca worktree show --json` answers, as Orca prints them (sf#744): a match, nothing matches (Orca's own code), another error, junk
    ORCA = {
        'match': ('0', '{"ok":true,"result":{"worktree":{"path":"/home/u/Workspace/carehub/worktrees/carehub/carehub-1135-grill",'
                       '"branch":"refs/heads/ThangVuNguyenViet/carehub-1135-grill","projectId":"github:braise-lab/carehub"}}}'),
        'not_found': ('1', '{"ok":false,"error":{"code":"selector_not_found","message":"selector_not_found"}}'),
        'error': ('1', '{"ok":false,"error":{"code":"runtime_unavailable","message":"Orca is not running"}}'),
        'junk': ('0', 'Orca is restarting'),
    }

    def fake_orca(self, answer):
        status, out = self.ORCA[answer]
        fake = Path(self.tmp.name) / f'orca-{answer}'
        if not fake.exists():
            fake_cli(fake, f"cat <<'EOF'\n{out}\nEOF\nexit {status}\n")
        return fake

    def worktree(self, name, push=True, branch=None):
        path = Path(self.tmp.name) / name.replace('/', '__')
        git(self.repo, 'worktree', 'add', '-b', branch or name, str(path))
        (path / name.replace('/', '__')).write_text(name)
        git(path, 'add', '.')
        git(path, 'commit', '-m', name)
        if push:
            git(path, 'push', '-u', 'origin', branch or name)
        return path

    def env(self, merged='', open_issues='', fail_issues='', **more):
        more.setdefault('WT_CAP_ORCA', str(self.fake_orca('not_found')))      # an Orca that resolves no selector, unless a test gives one
        return dict(os.environ, WT_CAP_GH=str(self.gh), MERGED_BRANCH=merged, OPEN_ISSUES=open_issues, FAIL_ISSUES=fail_issues,
                    DISPATCH_STATE=str(Path(self.tmp.name) / 'no-state'), **more)

    def run_cap(self, *args, merged='', open_issues='', fail_issues=''):
        return subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), *args], capture_output=True, text=True,
                              env=self.env(merged, open_issues, fail_issues)).stdout


class WtCap(Fixture):
    def test_deletes_merged_clean_worktree(self):
        p = self.worktree('done')
        out = self.run_cap(merged='done')
        self.assertIn('deleted', out)
        self.assertFalse(p.exists())

    def test_merged_worktree_with_leftovers_is_saved_then_deleted(self):
        # owner 4 Dec 2026: a task's worktree goes as soon as its PR merges; a worker's leftover edits are kept as a patch
        p = self.worktree('done')
        (p / 'a').write_text('changed')
        (p / 'new.txt').write_text('untracked')
        keep = Path(self.tmp.name) / 'leftovers'
        out = self.run_cap('--save-leftovers', str(keep), merged='done')
        self.assertIn('deleted', out)
        self.assertFalse(p.exists())
        patch = next(keep.glob('done-*.patch')).read_text()
        self.assertIn('changed', patch)
        self.assertIn('untracked', patch)

    def test_unmerged_worktree_with_leftovers_is_kept_even_with_save_leftovers(self):
        p = self.worktree('wip')
        (p / 'a').write_text('changed')
        out = self.run_cap('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'))
        self.assertIn('refuse', out)
        self.assertTrue(p.exists())

    def test_merged_worktree_with_leftovers_is_kept_without_the_flag(self):
        p = self.worktree('done')
        (p / 'a').write_text('changed')
        self.assertIn('uncommitted files', self.run_cap(merged='done'))
        self.assertTrue(p.exists())

    def test_orca_failure_falls_back_to_git(self):
        p = self.worktree('done')
        failing = fake_cli(Path(self.tmp.name) / 'orca-rm-fails', 'exit 1\n')     # reads agents and workers, refuses `worktree rm`
        env = dict(os.environ, WT_CAP_GH=str(self.gh), MERGED_BRANCH='done', WT_CAP_ORCA=str(failing))
        out = subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca'], capture_output=True, text=True, env=env).stdout
        self.assertIn('deleted', out)
        self.assertFalse(p.exists())

    def test_orca_never_removes_a_refused_worktree(self):
        p = self.worktree('open')
        env = dict(os.environ, WT_CAP_GH=str(self.gh), WT_CAP_ORCA=shutil.which('true'))
        subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca'], capture_output=True, text=True, env=env)
        self.assertTrue(p.exists())

    def test_refuses_unpushed_commits(self):
        p = self.worktree('wip')
        (p / 'more').write_text('x')
        git(p, 'add', '.')
        git(p, 'commit', '-m', 'more')
        out = self.run_cap(merged='wip')
        self.assertIn('unpushed commits', out)
        self.assertTrue(p.exists())

    def test_refuses_no_upstream(self):
        p = self.worktree('local', push=False)
        self.assertIn('no upstream', self.run_cap(merged='local'))
        self.assertTrue(p.exists())

    def test_refuses_uncommitted_files(self):
        p = self.worktree('dirty')
        (p / 'junk').write_text('x')
        self.assertIn('uncommitted files', self.run_cap(merged='dirty'))
        self.assertTrue(p.exists())

    def test_refuses_unmerged_pr(self):
        p = self.worktree('open')
        self.assertIn('PR not merged', self.run_cap())
        self.assertTrue(p.exists())

    def test_dry_run_changes_nothing(self):
        p = self.worktree('done')
        out = self.run_cap('--dry-run', merged='done')
        self.assertIn('would delete', out)
        self.assertTrue(p.exists())

    def test_reports_over_cap(self):
        self.worktree('a1')
        self.assertIn('over cap', self.run_cap('--cap', '1'))



class TaskWorkspaces(Fixture):
    """ADR 0030: a dispatcher task's workspace (<repo>-<n>-<role>, the folder Orca names and the branch) lives until its task closes.
    The fixture's origin is <tmp>/remote.git, so its tasks are <tmp name>/remote#<n>."""

    def task(self, n):
        return f'{Path(self.tmp.name).name}/remote#{n}'

    def test_an_open_tasks_workspace_is_kept_after_its_pr_merged(self):
        # sf#656: the design session's workspace went 2 minutes after its design doc PR merged, the task still open
        p = self.worktree('remote-12-grill')
        out = self.run_cap(merged='remote-12-grill', open_issues='12')
        self.assertIn('refuse', out)
        self.assertIn('task #12 open', out)
        self.assertTrue(p.exists())

    def test_a_merged_design_session_stays_while_its_ticket_is_open(self):
        # 6 Dec (8cd1312): the design doc PR of paino#165 merged, and wt-cap deleted paino-165-grill and stopped its design session while
        # the ticket was still being built; ADR 0026 keeps a design session open until its ticket is done. Orca's branch has a prefix.
        p = self.worktree('o/remote-165-grill')
        out = self.run_cap(merged='o/remote-165-grill', open_issues='165')
        self.assertIn('task #165 open', out)
        self.assertTrue(p.exists())

    def test_a_merged_worktree_goes_once_its_ticket_is_closed(self):
        p = self.worktree('o/remote-165-build')
        self.assertIn('deleted', self.run_cap(merged='o/remote-165-build', open_issues='999'))
        self.assertFalse(p.exists())

    def test_a_closed_tasks_clean_pushed_workspace_is_deleted_without_a_merged_pr(self):
        # a cancelled task closes with no merged PR; its workspace goes like a merged one
        p = self.worktree('remote-13-build')
        out = self.run_cap()
        self.assertIn('deleted', out)
        self.assertFalse(p.exists())

    def test_a_closed_tasks_unpushed_workspace_is_kept(self):
        p = self.worktree('remote-13-build')
        (p / 'more').write_text('x')
        git(p, 'add', '.')
        git(p, 'commit', '-m', 'more')
        self.assertIn('unpushed commits', self.run_cap())
        self.assertTrue(p.exists())

    def test_a_task_whose_state_cannot_be_read_is_kept(self):
        p = self.worktree('remote-14-build')
        out = self.run_cap(merged='remote-14-build', fail_issues='14')
        self.assertIn('refuse', out)
        self.assertTrue(p.exists())

    def test_the_folders_task_counts_when_the_branch_moved_on(self):
        # carehub-1054-grill holds the branch carehub-1207-prototype on the Mac: both tasks must be closed
        p = self.worktree('remote-15-grill', branch='remote-16-prototype')
        out = self.run_cap(open_issues='15')
        self.assertIn('task #15 open', out)
        self.assertTrue(p.exists())

    def test_a_page_waiting_on_a_closed_task_keeps_its_workspace(self):
        # carehub#1135: an audit closed the issue while the owner's page still waited on it
        p = self.worktree('remote-17-grill')
        out = self.run_cap('--hold', self.task(17))
        self.assertIn('page waits', out)
        self.assertTrue(p.exists())

    def test_the_dispatchers_waiting_list_holds_a_workspace(self):
        p = self.worktree('remote-18-build')
        q = self.worktree('remote-19-grill')
        state = Path(self.tmp.name) / 'state'
        state.mkdir()
        (state / 'waiting.json').write_text(json.dumps({'items': [{'key': f'merge:{self.task(18)}', 'task': self.task(18), 'url': 'x'}]}))
        session = q / '.grill' / 'session'
        session.mkdir(parents=True)
        (session / 'state.json').write_text('{}')
        (state / 'owner-pages.json').write_text(json.dumps({'items': [{'key': 'page:x', 'url': 'y', 'session': str(session)}]}))
        out = subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--state', str(state)], capture_output=True, text=True,
                             env=self.env()).stdout
        self.assertIn(f'refuse {p} (remote-18-build): page waits', out)
        self.assertIn(f'refuse {q} (remote-19-grill): page waits', out)
        self.assertTrue(p.exists() and q.exists())

    def open_task(self, selector, *more, open_issues='', repos='', **env):
        return subprocess.run([sys.executable, str(WT_CAP), '--open-task', selector, *more], capture_output=True, text=True,
                              env=self.env(open_issues=open_issues, WT_CAP_REPOS=repos, **env))

    def test_open_task_asks_orca_for_a_selector_that_is_not_a_path(self):
        # critic on PR #726: `orca worktree rm --worktree issue:1135 --environment brother-vm` got through while carehub#1135 was open
        orca = Path(self.tmp.name) / 'orca'
        orca.write_text('#!/bin/sh\necho "$@" > "$ORCA_LOG"\n'
                        'echo \'{"ok":true,"result":{"worktree":{"path":"/home/u/Workspace/carehub/worktrees/carehub/carehub-1135-grill",'
                        '"branch":"refs/heads/ThangVuNguyenViet/carehub-1135-grill","projectId":"github:braise-lab/carehub"}}}\'\n')
        orca.chmod(0o755)
        log = Path(self.tmp.name) / 'orca.log'
        for selector in ('issue:1135', 'identity:wt2:vm:abc', 'folder:f1'):
            done = self.open_task(selector, '--environment', 'brother-vm', open_issues='1135', repos='Braise-Lab/carehub',
                                  WT_CAP_ORCA=str(orca), ORCA_LOG=str(log))
            self.assertEqual(done.returncode, 0, selector + done.stderr)
            self.assertEqual(done.stdout.split(), ['Braise-Lab/carehub#1135', '~/Workspace/carehub'])
            self.assertEqual(log.read_text().split(), ['worktree', 'show', '--worktree', selector, '--json', '--environment', 'brother-vm'])
        self.assertEqual(self.open_task('issue:1135', open_issues='', repos='Braise-Lab/carehub', WT_CAP_ORCA=str(orca),
                                        ORCA_LOG=str(log)).returncode, 1)

    def test_a_closed_tasks_workspace_with_leftovers_and_unpushed_commits_is_kept(self):
        # critic on PR #726 (Should-Fix P1): the saved patch holds only the uncommitted files, so unpushed commits would be lost
        p = self.worktree('remote-22-build')
        (p / 'more').write_text('x')
        git(p, 'add', '.')
        git(p, 'commit', '-m', 'more')
        (p / 'a').write_text('changed')
        out = self.run_cap('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'))
        self.assertIn('unpushed commits', out)
        self.assertTrue(p.exists())

    def test_a_closed_tasks_dirty_workspace_with_commits_on_no_remote_is_kept(self):
        # critic on PR #726 (sf#744): no upstream skipped the unpushed test, and --save-leftovers force-deleted it, saving only the files
        p = self.worktree('remote-24-build', push=False)
        (p / 'a').write_text('changed')
        out = self.run_cap('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'))
        self.assertIn(f'refuse {p} (remote-24-build): uncommitted files and unpushed commits (no upstream)', out)
        self.assertTrue(p.exists())

    def test_a_closed_tasks_dirty_workspace_with_no_upstream_already_in_main_is_saved_and_deleted(self):
        p = Path(self.tmp.name) / 'remote-25-build'
        git(self.repo, 'worktree', 'add', '-b', 'remote-25-build', str(p))
        (p / 'a').write_text('changed')
        out = self.run_cap('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'))
        self.assertIn(f'saved {p} leftovers', out)
        self.assertFalse(p.exists())

    def test_open_task_names_an_open_tasks_workspace_and_its_checkout(self):
        p = self.worktree('remote-20-build')
        done = self.open_task(f'path:{p}', open_issues='20')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.split(), [self.task(20), str(self.repo)])

    def test_open_task_is_silent_for_a_closed_task_and_an_unrelated_folder(self):
        p = self.worktree('remote-21-build')
        self.assertEqual(self.open_task(f'path:{p}').returncode, 1)
        self.assertEqual(self.open_task(str(Path(self.tmp.name)), open_issues='21').returncode, 1)

    def test_open_task_reads_a_folder_on_another_machine_by_its_name(self):
        # 6 Dec 07:04Z: `orca worktree rm --environment brother-vm` removed carehub#1135's workspace; the Mac has no such folder
        done = self.open_task('path:/home/u/Workspace/carehub/worktrees/carehub/carehub-1135-grill', '--environment', 'brother-vm',
                              open_issues='1135', repos='Braise-Lab/carehub,ThangVuNguyenViet/braise')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.split(), ['Braise-Lab/carehub#1135', '~/Workspace/carehub'])
        self.assertEqual(self.open_task('name:braise-ai-6-grill', open_issues='6', repos='Braise-Lab/carehub').returncode, 1)

    def test_open_task_answers_open_not_a_task_or_cannot_tell_from_orcas_answer(self):
        # critic on PR #726 (sf#744): an Orca that failed read as "nothing matches", so the hooks let the removal run
        expected = {'match': 0, 'not_found': 1, 'error': 3, 'junk': 3, 'missing': 3}
        for answer, code in expected.items():
            orca = str(Path(self.tmp.name) / 'no-such-orca') if answer == 'missing' else str(self.fake_orca(answer))
            for selector in ('issue:1135', 'identity:wt2:vm:abc', 'folder:f1', 'name:carehub-main', 'branch:x'):
                with self.subTest(answer=answer, selector=selector):
                    done = self.open_task(selector, '--environment', 'brother-vm', open_issues='1135', repos='Braise-Lab/carehub',
                                          WT_CAP_ORCA=orca)
                    self.assertEqual(done.returncode, code, done.stdout + done.stderr)
                    if code == 3:
                        self.assertTrue(done.stdout.startswith('cannot tell: '), done.stdout)

    def test_open_task_reads_a_local_folder_on_disk_when_orca_cannot_tell(self):
        p = self.worktree('remote-23-build')
        q = self.worktree('unrelated')
        for answer in ('error', 'junk'):
            with self.subTest(answer=answer):
                orca = str(self.fake_orca(answer))
                self.assertEqual(self.open_task(f'path:{p}', open_issues='23', WT_CAP_ORCA=orca).returncode, 0)
                self.assertEqual(self.open_task(f'path:{q}', open_issues='23', WT_CAP_ORCA=orca).returncode, 1)
                self.assertEqual(self.open_task(f'path:{p}', WT_CAP_ORCA=orca).returncode, 1)

    def test_open_task_cannot_tell_a_folder_on_another_machine_when_orca_fails(self):
        done = self.open_task('path:/home/u/Workspace/carehub/worktrees/carehub/scratch', '--environment', 'brother-vm',
                              repos='Braise-Lab/carehub', WT_CAP_ORCA=str(self.fake_orca('error')))
        self.assertEqual(done.returncode, 3, done.stdout)



class Orphans(Fixture):
    """ADR 0038, sf#826 (owner, grill #665 Q2 A): a folder git lists as a worktree that Orca does not list, untouched for 7 days, is removed
    after its uncommitted files are saved as a patch and its unpushed commits as a git bundle. Orca is a fake that answers
    `worktree list --json` with the main checkout and whatever else a test lists."""

    # `orca worktree list --json` as Orca printed it on brother-vm, 7 Dec 2026 (one row kept); each test swaps in its own paths
    CAPTURED = json.loads((Path(__file__).parent / 'fixtures' / 'orca-worktree-list.json').read_text())

    def orca_listing(self, *paths, truncated=False):
        listing = Path(self.tmp.name) / 'orca-list.json'
        answer = json.loads(json.dumps(self.CAPTURED))
        row = answer['result']['worktrees'][0]
        answer['result']['worktrees'] = [dict(row, path=str(p)) for p in (self.repo, *paths)]
        answer['result']['totalCount'] = len(paths) + 1
        answer['result']['truncated'] = truncated
        listing.write_text(json.dumps(answer))
        return fake_cli(Path(self.tmp.name) / 'orca-lister', f'[ "$2" = list ] && cat "{listing}" && exit 0\nexit 1\n')

    def age(self, path, days):
        """Set every file of the worktree and of its git folder (HEAD reflog, index) to `days` ago."""
        when = __import__('time').time() - days * 86400
        gitdir = self.repo / '.git' / 'worktrees' / path.name
        for top in (path, gitdir):
            for root, dirs, files in os.walk(top):
                for f in files:
                    os.utime(os.path.join(root, f), (when, when), follow_symlinks=False)

    def orphan(self, name):
        """A worktree with a pushed commit, an unpushed commit and an uncommitted file."""
        p = self.worktree(name)
        (p / 'later').write_text('unpushed work')
        git(p, 'add', '.')
        git(p, 'commit', '-m', 'unpushed commit')
        (p / 'a').write_text('uncommitted edit')
        return p

    def run_orca(self, *args, orca, **env):
        return subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca', *args], capture_output=True, text=True,
                              env=self.env(WT_CAP_ORCA=str(orca), **env)).stdout

    def test_an_orphan_quiet_for_8_days_is_removed_with_a_patch_and_a_bundle_that_restores_its_commit(self):
        p = self.orphan('sf-archify-graphs')
        self.age(p, 8)
        keep = Path(self.tmp.name) / 'leftovers'
        out = self.run_orca('--save-leftovers', str(keep), orca=self.orca_listing())
        self.assertFalse(p.exists(), out)
        self.assertIn('uncommitted edit', next(keep.glob('sf-archify-graphs-*.patch')).read_text())
        bundle = next(keep.glob('sf-archify-graphs-*.bundle'))
        scratch = Path(self.tmp.name) / 'scratch'
        git(self.tmp.name, 'clone', str(self.remote), str(scratch))
        git(scratch, 'bundle', 'verify', str(bundle))
        git(scratch, 'fetch', str(bundle), 'refs/heads/sf-archify-graphs:restored')
        log = subprocess.run(['git', 'log', '--format=%s', 'restored'], cwd=scratch, capture_output=True, text=True).stdout
        self.assertIn('unpushed commit', log)

    def test_an_orphan_touched_6_days_ago_is_kept(self):
        p = self.orphan('sf-merge-train-vm')
        self.age(p, 6)
        keep = Path(self.tmp.name) / 'leftovers'
        out = self.run_orca('--save-leftovers', str(keep), orca=self.orca_listing())
        self.assertIn(f'refuse {p} (sf-merge-train-vm): ', out)
        self.assertIn('orphan, touched 6', out)
        self.assertTrue(p.exists())
        self.assertFalse(keep.exists())

    def test_a_new_file_in_an_old_orphan_keeps_it(self):
        p = self.orphan('sf-917-rule-pointer')
        self.age(p, 8)
        (p / 'fresh.txt').write_text('someone works here')
        out = self.run_orca('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'), orca=self.orca_listing())
        self.assertIn('orphan, touched 0', out)
        self.assertTrue(p.exists())

    def test_a_worktree_orca_lists_is_never_an_orphan(self):
        p = self.orphan('listed')
        self.age(p, 30)
        out = self.run_orca('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'), orca=self.orca_listing(p))
        self.assertIn(f'refuse {p} (listed): uncommitted files and unpushed commits\n', out)
        self.assertTrue(p.exists())

    def test_no_orphan_is_removed_when_orca_cannot_list_them_all(self):
        p = self.orphan('old')
        self.age(p, 30)
        broken = Path(self.tmp.name) / 'orca-broken'
        broken.write_text('#!/bin/sh\necho "Orca is restarting"\nexit 1\n')
        broken.chmod(0o755)
        for orca in (broken, self.orca_listing(truncated=True)):
            with self.subTest(orca=orca.name):
                self.run_orca('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'), orca=orca)
                self.assertTrue(p.exists())
        # an Orca that does not list the main checkout does not manage this repo: nothing in it is an orphan
        listing = Path(self.tmp.name) / 'orca-list.json'
        listing.write_text(json.dumps({'ok': True, 'result': {'worktrees': [], 'truncated': False}}))
        self.run_orca('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'), orca=Path(self.tmp.name) / 'orca-lister')
        self.assertTrue(p.exists())

    def test_an_orphan_of_an_open_task_is_kept(self):
        p = self.orphan('remote-30-build')
        self.age(p, 8)
        out = self.run_orca('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'), orca=self.orca_listing(), open_issues='30')
        self.assertIn('task #30 open', out)
        self.assertTrue(p.exists())

    def test_a_detached_orphan_of_an_open_task_or_a_waiting_page_is_kept(self):
        # critic on PR #856 (Must-Fix 1): 'detached HEAD' came before the task and page holds, so the orphan rule took it
        p = self.orphan('remote-31-build')
        git(p, 'checkout', '--detach')
        q = self.orphan('scratch-32')
        self.age(p, 8)
        self.age(q, 8)
        out = self.run_orca('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'), '--hold', str(q), orca=self.orca_listing(),
                            open_issues='31')
        self.assertIn(f'refuse {p} (None): task #31 open', out)
        self.assertIn(f'refuse {q} (scratch-32): page waits', out)
        self.assertTrue(p.exists() and q.exists())

    def test_an_orphan_whose_patch_cannot_be_written_is_kept(self):
        # critic on PR #856 (Must-Fix 2): a stale index.lock made `git add -N` fail, the patch missed the untracked file, --force deleted it
        p = self.orphan('locked')
        (p / 'untracked.txt').write_text('only copy')
        self.age(p, 8)
        (self.repo / '.git' / 'worktrees' / 'locked' / 'index.lock').write_text('')
        out = self.run_orca('--save-leftovers', str(Path(self.tmp.name) / 'leftovers'), orca=self.orca_listing())
        self.assertIn(f'refuse {p} (locked): orphan, patch failed', out)
        self.assertTrue((p / 'untracked.txt').exists())

    def test_the_current_worktree_and_main_are_never_touched(self):
        p = self.orphan('here')
        self.age(p, 8)
        self.age(self.repo, 8)
        out = subprocess.run([sys.executable, str(WT_CAP), '--repo', str(p), '--orca', '--save-leftovers', str(Path(self.tmp.name) / 'l')],
                             capture_output=True, text=True, env=self.env(WT_CAP_ORCA=str(self.orca_listing()))).stdout
        self.assertIn(f'keep {p}: current worktree', out)
        self.assertTrue(p.exists() and (self.repo / 'a').exists())

    def test_dry_run_names_the_orphan_and_saves_nothing(self):
        p = self.orphan('vm-full-gate')
        self.age(p, 8)
        keep = Path(self.tmp.name) / 'leftovers'
        out = self.run_orca('--dry-run', '--save-leftovers', str(keep), orca=self.orca_listing())
        self.assertIn(f'would delete {p} (vm-full-gate): orphan, untouched 8', out)
        self.assertTrue(p.exists())
        self.assertFalse(keep.exists())


class WslOrca(Fixture):
    """my-pc (WSL, 9 Dec 2026): no `orca` on the ssh PATH, only Orca's managed orca-ide in the Windows profile, and Orca lists worktrees
    as \\\\wsl.localhost\\<distro>\\home\\... wt-cap called `orca`: every removal crashed and no orphan was judged, so chats stayed done."""
    CAPTURED, orphan, age = Orphans.CAPTURED, Orphans.orphan, Orphans.age

    def bare_env(self, **more):
        """An ssh-like environment: git and the fakes only, no Orca CLI on PATH, WT_CAP_WSL_ORCA where the managed CLI is looked for."""
        bin_ = Path(self.tmp.name) / 'bin'
        bin_.mkdir(exist_ok=True)
        if not (bin_ / 'git').exists():
            (bin_ / 'git').symlink_to(shutil.which('git'))
        env = {k: v for k, v in self.env(**more).items() if k != 'WT_CAP_ORCA'}
        env['PATH'] = f'{bin_}:/usr/bin:/bin'
        env.setdefault('WT_CAP_WSL_ORCA', str(Path(self.tmp.name) / 'nowhere' / '*' / 'orca-ide'))
        return env

    def managed_cli(self, script):
        cli = Path(self.tmp.name) / 'Roaming' / 'orca' / 'wsl-managed-cli' / 'abc123' / 'orca-ide'
        cli.parent.mkdir(parents=True)
        fake_cli(cli, script)
        return str(Path(self.tmp.name) / 'Roaming' / 'orca' / 'wsl-managed-cli' / '*' / 'orca-ide')

    @staticmethod
    def unc(p):
        return '\\\\wsl.localhost\\Ubuntu-24.04' + str(p).replace('/', '\\')

    def run_bare(self, *args, **env):
        return subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca', *args], capture_output=True, text=True,
                              env=self.bare_env(**env))

    def test_with_no_orca_on_path_the_managed_orca_ide_removes_the_worktree_and_its_session(self):
        p = self.worktree('done')
        log = Path(self.tmp.name) / 'log'
        where = self.managed_cli(f'[ "$2" = rm ] || exit 1\necho "$@" > "{log}"\ngit -C "{self.repo}" worktree remove "${{4#path:}}"\n')
        out = self.run_bare(merged='done', WT_CAP_WSL_ORCA=where).stdout
        self.assertIn(f'deleted {p} (done) and its Orca session', out)
        self.assertIn(f'worktree rm --worktree path:{p}', log.read_text())

    def test_with_no_orca_cli_at_all_the_worktree_is_kept_and_the_run_does_not_crash(self):
        # with no Orca to ask, nobody can say no agent runs there (9 Dec 2026), so it stays
        p = self.worktree('done')
        done = self.run_bare(merged='done')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn('Traceback', done.stderr)
        self.assertIn(f'refuse {p} (done): Orca state unknown', done.stdout)
        self.assertTrue(p.exists())

    def test_wsl_paths_in_orcas_list_name_the_main_checkout_so_orphans_are_judged(self):
        listed, orphan = self.orphan('listed'), self.orphan('orphan')
        self.age(listed, 8)
        self.age(orphan, 8)
        listing = Path(self.tmp.name) / 'unc.json'
        answer = json.loads(json.dumps(self.CAPTURED))
        row = answer['result']['worktrees'][0]
        answer['result']['worktrees'] = [dict(row, path=self.unc(x)) for x in (self.repo, listed)]
        answer['result']['totalCount'] = 2
        listing.write_text(json.dumps(answer))
        where = self.managed_cli(f'[ "$2" = list ] && cat "{listing}" && exit 0\nexit 1\n')
        out = self.run_bare('--save-leftovers', str(Path(self.tmp.name) / 'keep'), WT_CAP_WSL_ORCA=where).stdout
        self.assertNotIn('orphans not judged', out)
        self.assertFalse(orphan.exists(), out)
        self.assertTrue(listed.exists(), out)


class DispatcherHolds(unittest.TestCase):
    """dispatcher/wtcap.py: the tick hands wt-cap what waits on the owner, on the Mac as its state folder, elsewhere as task ids."""

    def test_the_waiting_pages_and_questions_reach_wt_cap_on_every_machine(self):
        sys.path.insert(0, str(WT_CAP.parent.parent))
        from dispatcher import askpage, wtcap
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            askpage.write_waiting(state, [{'key': 'grill:o/r#5', 'task': 'o/r#5', 'title': 't', 'what': 'w', 'url': 'u'}])
            askpage.create(state, 'k', 'build', 'Go?', ['Go', 'Hold'], task='o/r#6')
            session = state / 'session'
            session.mkdir()
            (session / 'state.json').write_text('{}')
            askpage.add_page(state, 'page:x', 't', 'w', 'u', str(session))
            held = wtcap.holds(state)
            self.assertEqual(sorted(held), sorted(['o/r#5', 'o/r#6', str(session)]))
            local = wtcap.command('local', '~/Workspace/r', False, state, held)
            self.assertEqual(local[local.index('--state') + 1], str(state))
            remote = wtcap.command('brother-vm', '~/Workspace/r', False, state, held)[-1]
            self.assertIn("--hold 'o/r#5' --hold 'o/r#6'", remote)
            self.assertNotIn(str(session), remote)


class Critics(Fixture):
    """9 Dec 2026: a critic leaves its review-manifest.json and evidence uncommitted, often on a detached head, so every critic workspace
    was refused and its Orca chat stayed listed as done. A critic of a merged or closed PR goes, its report saved; of an open PR it stays."""

    def setUp(self):
        super().setUp()
        # pr view N --json state: MERGED for N in $MERGED_PRS, CLOSED in $CLOSED_PRS, an error in $FAIL_PRS, else OPEN
        self.gh.write_text('#!/bin/sh\n'
                           'if [ "$1" = pr ] && [ "$2" = view ]; then\n'
                           '  for n in $FAIL_PRS; do [ "$n" = "$3" ] && exit 1; done\n'
                           '  for n in $MERGED_PRS; do [ "$n" = "$3" ] && { echo \'{"state":"MERGED"}\'; exit 0; }; done\n'
                           '  for n in $CLOSED_PRS; do [ "$n" = "$3" ] && { echo \'{"state":"CLOSED"}\'; exit 0; }; done\n'
                           '  echo \'{"state":"OPEN"}\'; exit 0\n'
                           'fi\n'
                           'echo "[]"\n')

    def critic(self, pr, detached=True):
        path = Path(self.tmp.name) / f'critic-{pr}-abc1234'
        git(self.repo, 'worktree', 'add', *(['--detach'] if detached else ['-b', f'critic-{pr}-abc1234']), str(path))
        (path / 'review-manifest.json').write_text('{"verdict": "approve"}')
        (path / 'evidence').mkdir()
        (path / 'evidence' / 'run.log').write_text('22 passed')
        return path

    def cap(self, **prs):
        keep = Path(self.tmp.name) / 'leftovers'
        env = self.env(**{k.upper(): v for k, v in prs.items()})
        out = subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--save-leftovers', str(keep)], capture_output=True,
                             text=True, env=env).stdout
        return out, keep

    def test_a_critic_of_a_merged_pr_goes_and_its_report_is_kept(self):
        p = self.critic(856)
        out, keep = self.cap(merged_prs='856')
        self.assertFalse(p.exists(), out)
        patch = next(keep.glob('detached-critic-856-abc1234-*.patch')).read_text()
        self.assertIn('"verdict": "approve"', patch)
        self.assertIn('22 passed', patch)

    def test_a_critic_of_a_closed_pr_goes_even_with_commits_on_no_remote(self):
        p = self.critic(857, detached=False)
        git(p, 'add', '.')
        git(p, 'commit', '-m', 'critic notes')
        out, keep = self.cap(closed_prs='857')
        self.assertFalse(p.exists(), out)
        self.assertTrue(list(keep.glob('critic-857-abc1234-*.bundle')))

    def test_a_critic_of_an_open_pr_stays(self):
        p = self.critic(858)
        out, _ = self.cap()
        self.assertTrue(p.exists())
        self.assertIn('critic of open PR #858', out)

    def test_a_critic_whose_pr_cannot_be_read_stays(self):
        p = self.critic(859)
        out, _ = self.cap(fail_prs='859')
        self.assertTrue(p.exists())
        self.assertIn('PR state unknown', out)

    def test_without_save_leftovers_a_finished_critic_stays(self):
        p = self.critic(860)
        out = subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo)], capture_output=True, text=True,
                             env=self.env(MERGED_PRS='860')).stdout
        self.assertTrue(p.exists())
        self.assertIn('no --save-leftovers', out)



class LiveAgents(Fixture):
    """9 Dec 2026: wt-cap deleted lancetfish at 16:02 while worker ctx_b6e6b629e148, its PR #978 just merged, waited at its prompt on a
    watch, and Orca closed the worker as lost; ctx_e134daf560b4 (char, PR #992) went the same way. A worktree with a live Orca agent or
    an unsettled worker stays, whatever its PR. The Orca answers are a capture of that shape (tests/fixtures/orca-live-agents.json)."""

    CAPTURED = json.loads((Path(__file__).parent / 'fixtures' / 'orca-live-agents.json').read_text())

    def orca_state(self, path, agent='done', worker='ready', liveness='live', host='local', ps_ok=True, scope='all', updated=...):
        """Orca's answers for one workspace at `path`: its agent in state `agent` (None: no agent), its worker in state `worker` (None: none),
        the agent's last activity `updated` in minutes ago (None: Orca gave no time; by default the capture's own time, long past)."""
        ps, workers = json.loads(json.dumps(self.CAPTURED['ps'])), json.loads(json.dumps(self.CAPTURED['workers']))
        row = ps['result']['worktrees'][0]
        row['path'] = str(path)
        row['agents'] = [dict(row['agents'][0], state=agent, mainAgent={'state': agent})] if agent else []
        if agent and updated is not ...:
            if updated is None:
                row['agents'][0].pop('updatedAt', None)
            else:
                row['agents'][0]['updatedAt'] = int((time.time() - updated * 60) * 1000)
        w = workers['result']['workers'][0]
        workers['result']['workers'] = [dict(w, workspace=f'{w["workspace"].partition("::")[0]}::{path}', state=worker, liveness=liveness,
                                             host=host, **({'outcome': 'in_progress'} if worker == 'ready' else {}))] if worker else []
        workers['result']['scope'] = {'source': scope}
        files = {}
        for name, answer in (('ps', ps if ps_ok else {'ok': False, 'error': {'code': 'runtime_unavailable'}}), ('workers', workers)):
            files[name] = Path(self.tmp.name) / f'orca-{name}.json'
            files[name].write_text(json.dumps(answer))
        return {'ORCA_PS': str(files['ps']), 'ORCA_WORKERS': str(files['workers'])}

    def cap(self, state, *args, merged='done'):
        return subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca', *args], capture_output=True, text=True,
                              env=self.env(merged, **state)).stdout

    def test_a_merged_worktree_whose_worker_waits_at_its_prompt_is_kept(self):
        p = self.worktree('done')
        out = self.cap(self.orca_state(p, agent='done', worker='ready'))
        self.assertTrue(p.exists(), out)
        self.assertIn(f'refuse {p} (done): Orca worker ctx_dac084ef4b4f runs', out)

    def test_a_merged_worktree_whose_chat_the_owner_wrote_to_minutes_ago_is_kept(self):
        # 9 Dec 2026, braise-ai-6-grill-2: worker_done sent, task closed, the owner still revisiting the design in that chat
        for name, idle in (('just-now', 0), ('half-hour', 30), ('undated', None)):
            with self.subTest(name):
                p = self.worktree(name)
                out = self.cap(self.orca_state(p, agent='done', worker='succeeded', updated=idle), merged=name)
                self.assertTrue(p.exists(), out)
                self.assertIn('Orca agent done', out)

    def test_a_merged_worktree_whose_chat_has_been_quiet_for_over_an_hour_goes(self):
        p = self.worktree('quiet')
        out = self.cap(self.orca_state(p, agent='done', worker='succeeded', updated=61), merged='quiet')
        self.assertFalse(p.exists(), out)

    def test_the_quiet_time_is_set_by_the_environment(self):
        p = self.worktree('short')
        state = self.orca_state(p, agent='done', worker='succeeded', updated=30)
        out = subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca'], capture_output=True, text=True,
                             env=self.env('short', WT_CAP_IDLE_MINUTES='10', **state)).stdout
        self.assertFalse(p.exists(), out)

    def test_a_merged_worktree_with_an_agent_at_work_and_no_worker_is_kept(self):
        p = self.worktree('done')
        out = self.cap(self.orca_state(p, agent='working', worker=None))
        self.assertTrue(p.exists(), out)
        self.assertIn('Orca agent working', out)

    def test_a_merged_worktree_whose_worker_finished_goes(self):
        for worker in ('succeeded', 'failed', 'stopped'):
            with self.subTest(worker=worker):
                p = self.worktree(f'done-{worker}')
                out = self.cap(self.orca_state(p, agent='done', worker=worker), merged=f'done-{worker}')
                self.assertFalse(p.exists(), out)

    def test_a_worker_whose_terminal_exited_or_on_another_machine_does_not_hold_it(self):
        for name, state in (('exited', {'liveness': 'exited'}), ('remote', {'host': 'runtime:b64a5c73'})):
            with self.subTest(name):
                p = self.worktree(name)
                out = self.cap(self.orca_state(p, agent=None, **state), merged=name)
                self.assertFalse(p.exists(), out)

    def test_a_worker_whose_liveness_orca_cannot_verify_keeps_it(self):
        p = self.worktree('done')
        out = self.cap(self.orca_state(p, agent=None, liveness='unverifiable'))
        self.assertTrue(p.exists(), out)

    def test_a_worker_orca_names_by_its_wsl_path_keeps_it(self):
        p = self.worktree('done')
        out = self.cap(self.orca_state(WslOrca.unc(p), agent=None))
        self.assertTrue(p.exists(), out)

    def test_when_orca_cannot_say_who_runs_where_nothing_goes(self):
        for name, state in (('ps-fails', {'ps_ok': False}), ('one-run-only', {'scope': 'bound'})):
            with self.subTest(name):
                p = self.worktree(name)
                out = self.cap(self.orca_state(Path(self.tmp.name) / 'elsewhere', **state), merged=name)
                self.assertTrue(p.exists(), out)
                self.assertIn('Orca state unknown', out)

    def test_a_finished_critic_and_an_old_orphan_with_a_live_worker_stay(self):
        critic = Path(self.tmp.name) / 'critic-861-abc1234'
        git(self.repo, 'worktree', 'add', '--detach', str(critic))
        orphan = Orphans.orphan(self, 'orphan')
        Orphans.age(self, orphan, 8)
        self.gh.write_text('#!/bin/sh\n[ "$1 $2" = "pr view" ] && { echo \'{"state":"MERGED"}\'; exit 0; }\necho "[]"\n')
        state = self.orca_state(critic, agent='working')
        ps = json.loads(Path(state['ORCA_PS']).read_text())
        listed = json.loads(json.dumps(ps['result']['worktrees'][0]))
        ps['result']['worktrees'] += [dict(listed, path=str(self.repo), agents=[])]
        Path(state['ORCA_PS']).write_text(json.dumps(ps))
        listing = Path(self.tmp.name) / 'orca-list.json'
        listing.write_text(json.dumps({'ok': True, 'result': {'worktrees': [{'path': str(self.repo)}, {'path': str(critic)}], 'truncated': False}}))
        workers = json.loads(Path(state['ORCA_WORKERS']).read_text())
        workers['result']['workers'].append(dict(workers['result']['workers'][0], workspace=f'x::{orphan}'))
        Path(state['ORCA_WORKERS']).write_text(json.dumps(workers))
        orca = fake_cli(Path(self.tmp.name) / 'orca-lister', f'[ "$2" = list ] && cat "{listing}" && exit 0\nexit 1\n')
        out = subprocess.run([sys.executable, str(WT_CAP), '--repo', str(self.repo), '--orca', '--save-leftovers', str(Path(self.tmp.name) / 'keep')],
                             capture_output=True, text=True, env=self.env(WT_CAP_ORCA=str(orca), **state)).stdout
        self.assertTrue(critic.exists(), out)
        self.assertTrue(orphan.exists(), out)
        self.assertIn('Orca agent working', out)
        self.assertIn('orphan, Orca worker', out)


if __name__ == '__main__':
    unittest.main()
