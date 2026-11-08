"""bin/session-track and bin/session-clean with real processes and a real git repository in a temporary folder. HOME moves there too."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / 'bin'
SESSION = 'test-session'


class SessionClean(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='session-clean-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.env = {
            **os.environ,
            'HOME': str(self.root),
            'SESSION_STATE_DIR': str(self.root / 'state'),
            'CLAUDE_CODE_SESSION_ID': SESSION,
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.started = []
        self.addCleanup(self.stop_everything)

    def stop_everything(self):
        for pid in self.started:
            subprocess.run(['kill', '-9', str(pid)], capture_output=True)

    def track(self, *arguments):
        run = subprocess.run([str(BIN / 'session-track'), *arguments], text=True, capture_output=True, env=self.env)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout.strip()

    def server(self, *arguments):
        pid = int(self.track('run', *arguments, '--', 'sleep', '300'))
        self.started.append(pid)
        return pid

    def foreign(self):
        process = subprocess.Popen(['sleep', '300'])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process.pid

    def hook(self, event, session=SESSION, cwd=None):
        return subprocess.run(
            [str(BIN / 'session-clean')],
            input=json.dumps({'session_id': session, 'hook_event_name': event, 'cwd': str(cwd or self.root)}),
            text=True,
            capture_output=True,
            env=self.env,
        )

    def alive(self, pid):
        state = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], text=True, capture_output=True).stdout.strip()
        return bool(state) and not state.startswith('Z')

    def git(self, cwd, *arguments):
        return subprocess.run(['git', '-C', str(cwd), *arguments], text=True, capture_output=True, env=self.env, check=True).stdout.strip()

    def repository(self):
        """A clone with a merged worktree, an unmerged one, and a dirty one whose commit has merged."""
        origin = self.root / 'origin.git'
        subprocess.run(['git', 'init', '--bare', '-b', 'main', str(origin)], capture_output=True, check=True, env=self.env)
        repo = self.root / 'repo'
        subprocess.run(['git', 'clone', str(origin), str(repo)], capture_output=True, check=True, env=self.env)
        self.git(repo, 'checkout', '-b', 'main')
        self.git(repo, 'commit', '--allow-empty', '-m', 'first')
        self.git(repo, 'push', '-u', 'origin', 'main')
        self.git(repo, 'remote', 'set-head', 'origin', 'main')
        paths = {}
        for name in ('merged', 'dirty', 'open'):
            paths[name] = self.root / 'worktrees' / name
            self.git(repo, 'worktree', 'add', '-b', name, str(paths[name]), 'main')
            (paths[name] / f'{name}.txt').write_text(name)
            self.git(paths[name], 'add', '.')
            self.git(paths[name], 'commit', '-m', name)
        for name in ('merged', 'dirty'):
            self.git(repo, 'merge', '--no-ff', '-m', f'merge {name}', name)
        self.git(repo, 'push', 'origin', 'main')
        (paths['dirty'] / 'unsaved.txt').write_text('work in progress')
        return repo, paths

    def wait_until_gone(self, path):
        deadline = time.time() + 30
        while path.exists() and time.time() < deadline:
            time.sleep(0.1)
        self.assertFalse(path.exists(), f'{path} is still there')

    def test_session_end_stops_the_server_and_removes_the_merged_worktree_but_not_the_dirty_one(self):
        repo, paths = self.repository()
        server = self.server()
        self.assertTrue(self.alive(server))
        result = self.hook('SessionEnd', cwd=repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.alive(server))
        self.wait_until_gone(paths['merged'])
        self.assertTrue((paths['dirty'] / 'unsaved.txt').exists())
        self.assertTrue(paths['open'].exists())

    def test_it_never_touches_a_process_the_session_did_not_note(self):
        other = self.foreign()
        self.hook('SessionEnd')
        self.assertTrue(self.alive(other))

    def test_a_pid_reused_by_another_process_is_left_alone(self):
        other = self.foreign()
        (self.root / 'state').mkdir()
        (self.root / 'state' / f'{SESSION}.jsonl').write_text(
            json.dumps({'pid': other, 'started': 'Thu Jan  1 00:00:00 1970', 'until': 'session'}) + '\n'
        )
        self.hook('SessionEnd')
        self.assertTrue(self.alive(other))

    def test_another_sessions_server_stays(self):
        server = self.server()
        self.hook('SessionEnd', session='another-session')
        self.assertTrue(self.alive(server))

    def test_a_turn_ending_stops_only_what_was_noted_for_the_turn_and_sweeps_nothing(self):
        repo, paths = self.repository()
        for_the_session = self.server()
        for_the_turn = self.server('--for', 'turn')
        self.hook('Stop', cwd=repo)
        self.assertFalse(self.alive(for_the_turn))
        self.assertTrue(self.alive(for_the_session))
        time.sleep(1)
        self.assertTrue(paths['merged'].exists())
        self.hook('SessionEnd', cwd=self.root)
        self.assertFalse(self.alive(for_the_session))
        self.assertFalse((self.root / 'state' / f'{SESSION}.jsonl').exists())

    def test_the_processes_a_noted_server_started_stop_with_it(self):
        child_file = self.root / 'child'
        pid = int(self.track('run', '--', 'sh', '-c', f'sleep 300 & echo $! > {child_file}; wait'))
        self.started.append(pid)
        deadline = time.time() + 5
        while not (child_file.exists() and child_file.read_text().strip()) and time.time() < deadline:
            time.sleep(0.02)
        child = int(child_file.read_text())
        self.started.append(child)
        self.hook('SessionEnd')
        self.assertFalse(self.alive(pid))
        self.assertFalse(self.alive(child))

    def test_a_noted_container_is_stopped_by_its_full_id(self):
        calls = self.root / 'docker-calls'
        docker = self.root / 'docker'
        docker.write_text(f'#!/bin/sh\necho "$1 $2" >> {calls}\n[ "$1" = inspect ] && echo fullid123\nexit 0\n')
        docker.chmod(0o755)
        self.env['DOCKER_BIN'] = str(docker)
        self.track('container', 'web')
        self.hook('SessionEnd')
        deadline = time.time() + 10
        while time.time() < deadline and 'stop fullid123' not in calls.read_text():
            time.sleep(0.05)
        self.assertIn('stop fullid123', calls.read_text())

    def test_broken_input_never_fails_the_session(self):
        run = subprocess.run([str(BIN / 'session-clean')], input='not json', text=True, capture_output=True, env=self.env)
        self.assertEqual(run.returncode, 0)

    def test_tracking_outside_a_session_says_so(self):
        del self.env['CLAUDE_CODE_SESSION_ID']
        run = subprocess.run([str(BIN / 'session-track'), 'run', '--', 'sleep', '1'], text=True, capture_output=True, env=self.env)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('CLAUDE_CODE_SESSION_ID', run.stderr)

    def test_installing_twice_adds_the_hook_once_and_keeps_the_others(self):
        settings = self.root / '.claude' / 'settings.json'
        settings.parent.mkdir()
        settings.write_text(
            json.dumps({'theme': 'dark', 'hooks': {'Stop': [{'matcher': '*', 'hooks': [{'type': 'command', 'command': 'other'}]}]}})
        )
        for _ in range(2):
            subprocess.run([str(BIN / 'session-clean'), '--install'], capture_output=True, env=self.env, check=True)
        written = json.loads(settings.read_text())
        self.assertEqual(written['theme'], 'dark')
        self.assertEqual([entry['hooks'][0]['command'] for entry in written['hooks']['Stop']], ['other', str(BIN / 'session-clean')])
        self.assertEqual(len(written['hooks']['SessionEnd']), 1)


if __name__ == '__main__':
    unittest.main()
