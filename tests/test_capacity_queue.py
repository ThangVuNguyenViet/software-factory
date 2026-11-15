"""`bin/machine capacity wait` (sf#196): the Mac's session start queue, driven by recorded measurements (a fake ps, lsof, sysctl and df)."""

import contextlib
import importlib.machinery
import importlib.util
import io
import itertools
import json
import os
import subprocess
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_capacity import ROOT, Processes

# The command a waiter starts: a session in the project appears in the process list, and the start time is written down.
START = """#!/usr/bin/env python3
import json, os, sys, time
state = os.environ['FAKE_PS_STATE']
procs = json.load(open(state))
pid = max([p['pid'] for p in procs] + [5000]) + 1
procs.append({'pid': pid, 'ppid': 1, 'uid': os.getuid(), 'rss': 400 * 2**20, 'etime': '00:01', 'command': '/opt/homebrew/bin/claude',
              'cwd': os.environ['START_CWD'], 'name': sys.argv[1]})
json.dump(procs, open(state, 'w'))
with open(os.environ['START_LOG'], 'a') as out:
    out.write(json.dumps({'name': sys.argv[1], 'at': time.time()}) + '\\n')
"""

# Fails the first time it runs for a name (the Claude app failing to launch), then starts.
FLAKY = """#!/bin/sh
if [ ! -e "$START_LOG.$1.failed" ]; then touch "$START_LOG.$1.failed"; exit 7; fi
exec "$START_BIN" "$@"
"""


class Queue(Processes):
    def setUp(self):
        super().setUp()
        self.hack = self.checkout('hackathon')
        (self.hack / 'ship.json').write_text(json.dumps({'capacity': {'maxWorkers': 1}}))
        self.env.update({
            'CAPACITY_LOG': str(self.root / 'capacity.jsonl'),
            'CAPACITY_LAUNCH_GAP_SECONDS': '1',
            'CAPACITY_RECHECK_SECONDS': '0.2',
            'START_CWD': str(self.hack),
            'START_LOG': str(self.root / 'starts.jsonl'),
        })  # fmt: skip
        self.start = self.tool('start', START)
        self.env['START_BIN'] = str(self.start)
        self.flaky = self.tool('flaky', FLAKY)
        self.waiters = []
        self.addCleanup(self.stop)

    def stop(self):
        for waiter in self.waiters:
            if waiter.poll() is None:
                waiter.kill()
            waiter.communicate()

    def waiter(self, *args):
        process = subprocess.Popen([str(ROOT / 'libexec/capacity'), 'wait', *args], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True)  # fmt: skip
        self.waiters.append(process)
        return process

    def events(self, kind=None):
        path = self.root / 'capacity.jsonl'
        found = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [e for e in found if kind is None or e['event'] == kind]

    def starts(self):
        path = self.root / 'starts.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def until(self, check, seconds=20):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail(f'timed out; log: {self.events()}')

    def end_session(self, name):
        procs = json.loads((self.root / 'ps.json').read_text())
        (self.root / 'ps.json').write_text(json.dumps([p for p in procs if p.get('name') != name]))


class StartQueue(Queue):
    def test_three_waiters_room_for_one_start_in_order_as_room_frees(self):
        for name in ('first', 'second', 'third'):
            self.waiter('--project', 'hackathon', '--', str(self.start), name)
            self.until(lambda n=name: any(e['label'].endswith(n) for e in self.events('queued')))
        self.until(lambda: len(self.starts()) == 1)
        self.until(lambda: self.events('refused'))
        time.sleep(0.6)
        self.assertEqual([s['name'] for s in self.starts()], ['first'], 'no room for a second session in hackathon')
        self.assertIn('1 live sessions in hackathon, the cap is 1', self.events('refused')[0]['reasons'][0])
        status = subprocess.run(
            [str(ROOT / 'libexec/capacity'), 'wait', '--status'], env=self.env, capture_output=True, text=True, check=False
        ).stdout
        self.assertIn('2 waiting to start', status)
        self.assertIn('waiting for: 1 live sessions in hackathon', status)
        self.assertIn('waiting for: 1 ahead in the queue', status)
        self.end_session('first')
        self.until(lambda: len(self.starts()) == 2)
        self.end_session('second')
        self.until(lambda: len(self.starts()) == 3)
        self.assertEqual([s['name'] for s in self.starts()], ['first', 'second', 'third'], 'first come, first started')
        for waiter in self.waiters:
            self.assertEqual(waiter.wait(10), 0)
        self.assertEqual(len(self.events('launched')), 3)

    def test_starts_are_at_least_the_launch_gap_apart_and_all_start_when_there_is_room(self):
        (self.hack / 'ship.json').write_text(json.dumps({'capacity': {'maxWorkers': 6}}))
        for name in ('a', 'b', 'c', 'd', 'e'):
            self.waiter('--project', 'hackathon', '--', str(self.start), name)
        for waiter in self.waiters:
            self.assertEqual(waiter.wait(30), 0)
        self.assertEqual(len(self.starts()), 5, 'no one-at-a-time rule: all five start')
        # The gap is between the launches the queue records, not when each child got round to writing (slower under swap).
        times = sorted(e['epoch'] for e in self.events('launched'))
        self.assertEqual(len(times), 5)
        self.assertTrue(all(b - a >= 1 for a, b in itertools.pairwise(times)), times)

    def test_memory_pressure_at_the_limit_holds_every_start(self):
        (self.hack / 'ship.json').write_text(json.dumps({'capacity': {'maxWorkers': 6}}))
        self.machine(pressure=4, swap=(0, 1024), free_gib=100)
        self.waiter('--project', 'hackathon', '--', str(self.start), 'held')
        self.until(lambda: self.events('refused'))
        time.sleep(0.5)
        self.assertEqual(self.starts(), [])
        self.assertIn('memory pressure is level 4', self.events('refused')[0]['reasons'][0])
        self.machine(pressure=1, swap=(0, 1024), free_gib=100)
        self.until(lambda: len(self.starts()) == 1)

    def test_a_failed_launch_is_queued_again_once(self):
        (self.hack / 'ship.json').write_text(json.dumps({'capacity': {'maxWorkers': 6}}))
        waiter = self.waiter('--project', 'hackathon', '--', str(self.flaky), 'flaky')
        self.assertEqual(waiter.wait(20), 0, waiter.stderr.read() if waiter.stderr else '')
        self.assertEqual([e['event'] for e in self.events()], ['queued', 'launched', 'retried', 'queued', 'launched'])
        self.assertEqual([s['name'] for s in self.starts()], ['flaky'])
        broken = self.waiter('--project', 'hackathon', '--', 'sh', '-c', 'exit 9')
        self.assertEqual(broken.wait(20), 9)
        self.assertEqual(
            [e['event'] for e in self.events()][-6:],
            ['queued', 'launched', 'retried', 'queued', 'launched', 'failed'],
            'a second failure is passed on, never queued a third time',
        )

    def test_a_session_waiting_in_its_start_hook_is_not_counted_against_itself(self):
        own = self.claude('hackathon')
        self.procs(own)
        self.assertEqual(self.waiter('--project', 'hackathon', '--session-pid', str(own[0]['pid'])).wait(10), 0)
        late = self.waiter('--project', 'hackathon', '--max-wait', '0.5')
        self.assertEqual(late.wait(10), 3, 'without the exclusion the same session fills the cap; it gives up at --max-wait')
        self.assertIn('gave up', late.stderr.read())
        self.assertEqual(len(self.events('gave-up')), 1)

    def test_a_dead_waiter_ahead_does_not_block_the_queue(self):
        self.procs(self.claude('hackathon'))
        ahead = self.waiter('--project', 'hackathon')
        self.until(lambda: self.events('refused'))
        behind = self.waiter('--project', 'hackathon', '--', str(self.start), 'behind')
        self.until(lambda: len(self.events('queued')) == 2)
        ahead.kill()
        ahead.wait()
        self.procs([])
        self.assertEqual(behind.wait(20), 0)
        self.assertEqual([s['name'] for s in self.starts()], ['behind'])


def load_capacity():
    loader = importlib.machinery.SourceFileLoader('capacity_bin', str(ROOT / 'libexec/capacity'))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('capacity_bin', loader))
    loader.exec_module(module)
    return module


class SessionStartHook(Queue):
    """sf#197: every new Claude Code session on the Mac waits in the queue in its SessionStart hook."""

    def hook(self, event):
        return subprocess.run([str(ROOT / 'libexec/capacity'), 'session-start'], input=json.dumps(event), env=self.env, capture_output=True,
                              text=True, timeout=60, check=False)  # fmt: skip

    def test_a_new_session_takes_its_turn_and_a_resumed_one_does_not(self):
        done = self.hook({'hook_event_name': 'SessionStart', 'source': 'startup', 'cwd': str(self.hack)})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([(e['event'], e['project']) for e in self.events()], [('queued', 'hackathon'), ('launched', 'hackathon')])
        for source in ('resume', 'clear', 'compact'):
            self.assertEqual(self.hook({'source': source, 'cwd': str(self.hack)}).returncode, 0)
        self.env['CAPACITY_LAUNCHED'] = '1'
        self.assertEqual(self.hook({'source': 'startup', 'cwd': str(self.hack)}).returncode, 0)
        self.assertEqual(len(self.events('queued')), 1, 'resumed sessions and those `capacity wait` started do not queue again')

    def test_a_full_mac_holds_the_session_then_lets_it_go_and_says_so(self):
        self.machine(pressure=4, swap=(0, 1024), free_gib=100)
        capacity = load_capacity()
        self.assertEqual((capacity.HOOK_TIMEOUT, capacity.HOOK_MAX_WAIT < capacity.HOOK_TIMEOUT), (600, True))
        with unittest.mock.patch.dict(os.environ, self.env, clear=True), unittest.mock.patch.object(capacity, 'HOOK_MAX_WAIT', 0.5):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = capacity.session_start(io.StringIO(json.dumps({'source': 'startup', 'cwd': str(self.hack)})))
        self.assertEqual(code, 0, 'a hook never fails the session')
        self.assertIn('started anyway', out.getvalue())
        self.assertEqual(len(self.events('gave-up')), 1)

    def test_a_nested_agent_belongs_to_its_parents_session(self):
        capacity = load_capacity()
        wrapper = self.proc(
            '/Applications/Claude.app/Contents/Helpers/disclaimer --pgroup -- /Users/u/Library/Application Support/Claude/'
            'claude-code/2.1.325/claude.app/Contents/MacOS/claude'
        )
        top = self.proc(
            '/Users/u/Library/Application Support/Claude/claude-code/2.1.325/claude.app/Contents/MacOS/claude',
            cwd=self.hack,
            ppid=wrapper['pid'],
        )
        shell = self.proc('/bin/zsh -c hook', ppid=top['pid'])
        nested = self.proc('claude -p "summarise"', ppid=shell['pid'])
        hook = self.proc('bin/machine capacity session-start', ppid=nested['pid'])
        first = self.proc('bin/machine capacity session-start', ppid=shell['pid'])
        procs = [wrapper, top, shell, nested, hook, first]
        self.assertEqual(capacity.session_agent(procs, hook['pid']), (nested['pid'], True))
        self.assertEqual(capacity.session_agent(procs, first['pid']), (top['pid'], False), "the Claude app's wrapper is not a parent agent")
        self.assertEqual(capacity.session_agent(procs, 99999), (None, False))

    def test_install_adds_the_hook_once_with_a_timeout_long_enough_to_queue(self):
        settings = self.root / 'settings.json'
        settings.write_text(json.dumps({'hooks': {'PreToolUse': [{'matcher': 'Bash', 'hooks': []}]}, 'model': 'x'}))
        self.env['CLAUDE_SETTINGS'] = str(settings)
        run = lambda *a: subprocess.run([str(ROOT / 'libexec/capacity'), *a], env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(run('installed').returncode, 1)
        self.assertEqual(run('install').returncode, 0)
        self.assertEqual(run('install').returncode, 0)
        found = json.loads(settings.read_text())
        self.assertEqual(found['model'], 'x')
        self.assertEqual(len(found['hooks']['PreToolUse']), 1)
        [entry] = found['hooks']['SessionStart']
        self.assertEqual(entry['matcher'], 'startup')
        self.assertEqual(entry['hooks'], [{'type': 'command', 'command': f'{ROOT}/bin/machine capacity session-start', 'timeout': 600}])
        self.assertEqual(run('installed').returncode, 0)

    def test_install_rewrites_the_hook_installed_under_its_old_name(self):
        settings = self.root / 'settings.json'
        hook = {'type': 'command', 'command': f'{ROOT}/bin/capacity session-start', 'timeout': 600}
        settings.write_text(json.dumps({'hooks': {'SessionStart': [{'matcher': 'startup', 'hooks': [hook]}]}}))
        self.env['CLAUDE_SETTINGS'] = str(settings)
        run = lambda *a: subprocess.run([str(ROOT / 'libexec/capacity'), *a], env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(run('installed').returncode, 0, 'the old name still runs the hook for one release')
        self.assertEqual(run('install').returncode, 0)
        [entry] = json.loads(settings.read_text())['hooks']['SessionStart']
        self.assertEqual(entry['hooks'], [{**hook, 'command': f'{ROOT}/bin/machine capacity session-start'}])


if __name__ == '__main__':
    unittest.main()
