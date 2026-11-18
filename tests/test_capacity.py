"""The capacity rules: bin/machine capacity (sessions counted from a recorded process list, no AO), bin/machine reap-orphans, bin/machine retire-idle and the
disk floor of bin/machine disk-report, against a fake ao, sysctl, df, ps, lsof and kill in a temporary folder."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import machine

GIB = 1024**3
NOW = '2026-11-12T10:00:00+00:00'

FAKE_AO = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    state = json.load(open(os.environ['FAKE_AO_STATE']))
    args = sys.argv[1:]
    state.setdefault('calls', []).append(args)
    if args[:2] == ['session', 'cleanup']:
        state['cleanupStdin'] = sys.stdin.read()
        print('Cleaned 2 sessions')
    elif args[:2] == ['session', 'kill']:
        print('Killed ' + args[2])
    elif args[:2] == ['project', 'get']:
        project = state['projects'].get(args[2])
        if not project:
            sys.exit('no project')
        print(json.dumps({'status': 'ok', 'project': project}))
    elif args[:2] == ['session', 'top']:
        print(json.dumps({'data': state['sessions']}))
    elif args[:2] == ['session', 'ls']:
        print(json.dumps({'data': state['sessions'] + state.get('terminated', [])}))
    else:
        sys.exit('fake ao: unexpected ' + ' '.join(args))
    json.dump(state, open(os.environ['FAKE_AO_STATE'], 'w'))
    """
)


def worker(sid, project='hackathon', state='active', last=NOW, unpushed=0, prs=(), status=None, rss=300 * 2**20, kind='worker'):
    return {
        'id': sid, 'projectId': project, 'kind': kind, 'status': status or ('working' if state == 'active' else 'idle'),
        'isTerminated': status in ('terminated', 'killed'), 'activity': {'state': state, 'lastActivityAt': last},
        'branchState': {'commits': 1, 'unpushed': unpushed}, 'prs': list(prs), 'rssBytes': rss,
    }  # fmt: skip


FAKE_PS = """#!/usr/bin/env python3
import json, os
for p in json.load(open(os.environ['FAKE_PS_STATE'])):
    print(f"{p['pid']:>6} {p['ppid']:>5} {p['uid']:>4} {p['rss'] // 1024:>8} {p['etime']} {p['command']}")
"""

FAKE_LSOF = """#!/usr/bin/env python3
import json, os, sys
wanted = sys.argv[sys.argv.index('-p') + 1].split(',')
for p in json.load(open(os.environ['FAKE_PS_STATE'])):
    if str(p['pid']) in wanted and p.get('cwd'):
        print(f"p{p['pid']}")
        print('fcwd')
        print(f"n{p['cwd']}")
"""


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='capacity-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.project = self.root / 'hackathon'
        self.project.mkdir()
        self.env = {
            **os.environ,
            'HOME': str(self.root),
            'AO': str(self.tool('ao', FAKE_AO)),
            'SF_HARNESS': 'ao',
            'FAKE_AO_STATE': str(self.root / 'ao.json'),
            'AO_DATA_DIR': str(self.root / 'ao-data'),
            'CAPACITY_SYSCTL': str(self.root / 'bin' / 'sysctl'),
            'CAPACITY_DF': str(self.root / 'bin' / 'df'),
            'CAPACITY_NOW': NOW,
            'CAPACITY_STATE_DIR': str(self.root / 'state'),
            'CAPACITY_WORKSPACE': str(self.root),
            'PYTHONDONTWRITEBYTECODE': '1',
        }
        for name in ('AO_SESSION_ID', 'CLAUDECODE', 'CAPACITY_AGENT_PATTERN'):
            self.env.pop(name, None)
        # No test reads this Mac's own processes: an empty recorded list unless a test writes one.
        self.env['FAKE_PS_STATE'] = str(self.root / 'ps.json')
        self.env['CAPACITY_PS'] = str(self.tool('ps', FAKE_PS))
        self.env['CAPACITY_LSOF'] = str(self.tool('lsof', FAKE_LSOF))
        (self.root / 'ps.json').write_text('[]')
        self.sessions([])
        self.machine(pressure=1, swap=(1000, 8192), free_gib=200)

    def tool(self, name, source):
        path = self.bin / name
        path.write_text(source)
        path.chmod(0o755)
        return path

    def sessions(self, sessions, ship=None):
        projects = {'hackathon': {'id': 'hackathon', 'path': str(self.project)}}
        (self.root / 'ao.json').write_text(json.dumps({'projects': projects, 'sessions': sessions}))
        if ship is not None:
            (self.project / 'ship.json').write_text(json.dumps(ship))

    def machine(self, pressure, swap, free_gib):
        used, total = swap
        self.tool(
            'sysctl',
            '#!/bin/sh\ncase "$2" in\n'
            f'  kern.memorystatus_vm_pressure_level) echo {pressure} ;;\n'
            f'  vm.swapusage) echo "total = {total:.2f}M  used = {used:.2f}M  free = {total - used:.2f}M  (encrypted)" ;;\n'
            'esac\n',
        )
        kib = int(free_gib * 1024 * 1024)
        self.tool('df', f'#!/bin/sh\necho "Filesystem 1024-blocks Used Available Capacity Mounted"\necho "/dev/x 999999999 1 {kib} 1% /"\n')

    def run_bin(self, name, *args, ok=None):
        result = subprocess.run([str(ROOT / 'bin' / name), *args], env=self.env, capture_output=True, text=True, timeout=60, check=False)
        if ok is not None:
            self.assertEqual(result.returncode, ok, result.stdout + result.stderr)
        return result


# Recorded on the owner's Mac shapes (sf#195): the Claude app's Code sessions, a terminal `claude`, a Remote Control session, a Pi
# session AO started, and what is not a session (the Claude app itself, an editor, a test run under a session, `cat` of a file).
CLAUDE_APP = '/Users/u/Library/Application Support/Claude/claude-code/2.1.325/claude.app/Contents/MacOS/claude'


class Processes(Fixture):
    """The session source: agent process trees on this Mac, with no AO installed."""

    def setUp(self):
        super().setUp()
        self.env['AO'] = str(self.root / 'no-ao-installed')
        self.next_pid = 1000
        self.procs([])

    def checkout(self, name):
        path = self.root / name
        (path / '.git').mkdir(parents=True, exist_ok=True)
        return path

    def worktree_of(self, name, tree):
        path = self.root / '.worktrees' / tree
        path.mkdir(parents=True, exist_ok=True)
        (path / '.git').write_text(f'gitdir: {self.checkout(name)}/.git/worktrees/{tree}\n')
        return path

    def proc(self, command, cwd=None, ppid=1, rss=400 * 2**20, uid=None, etime='01:00:00'):
        self.next_pid += 1
        return {'pid': self.next_pid, 'ppid': ppid, 'uid': os.getuid() if uid is None else uid, 'rss': rss, 'etime': etime,
                'command': command, 'cwd': str(cwd) if cwd else None}  # fmt: skip

    def claude(self, project, count=1, **kw):
        return [self.proc('/opt/homebrew/bin/claude', cwd=self.checkout(project) if project else self.root, **kw) for _ in range(count)]

    def procs(self, procs):
        (self.root / 'ps.json').write_text(json.dumps(procs))

    def live(self):
        return json.loads(self.run_bin('capacity', 'check', '--json').stdout)['sessions']


class SessionSource(Processes):
    def test_counts_every_claude_and_pi_session_tree_once_from_a_recorded_process_list(self):
        hack = self.checkout('hackathon')
        wrapper = self.proc(f'/Applications/Claude.app/Contents/Helpers/disclaimer --pgroup -- {CLAUDE_APP}', cwd=hack, rss=0)
        app = self.proc(f'{CLAUDE_APP} --output-format stream-json --verbose', cwd=hack, ppid=wrapper['pid'], rss=500 * 2**20)
        tests = self.proc('node --test scripts/x.test.mjs', cwd=hack, ppid=app['pid'], rss=300 * 2**20)
        nested = self.proc('claude -p "summarise"', cwd=hack, ppid=tests['pid'], rss=100 * 2**20)
        terminal = self.proc('/Users/u/.local/bin/claude --resume', cwd=self.worktree_of('software-factory', 'sf-195'))
        remote = self.proc('/opt/homebrew/bin/node /opt/homebrew/lib/node_modules/@anthropic-ai/claude-code/cli.js remote-control',
                           cwd=self.checkout('paino'))  # fmt: skip
        daemon = self.proc(
            '/opt/homebrew/bin/bun.exe /Users/u/.local/lib/ao-pi-acp/0.17.1/dist/index.mjs --daemon', cwd=self.checkout('braise')
        )
        pi_claude = self.proc('/opt/homebrew/bin/claude -p --model opus --system-prompt-file /tmp/pi-claude-code-x', ppid=daemon['pid'])
        loose = self.proc('/opt/homebrew/bin/claude', cwd='/tmp')
        others = [
            self.proc('/Applications/Claude.app/Contents/MacOS/Claude'),
            self.proc('/Applications/Claude.app/Contents/Frameworks/Claude Helper.app/Contents/MacOS/Claude Helper --type=renderer'),
            self.proc('/Applications/Visual Studio Code.app/Contents/MacOS/Electron'),
            self.proc('cat /Users/u/notes/claude'),
            self.proc('/bin/zsh -c grep claude x'),
            self.proc('/opt/homebrew/bin/claude', cwd=hack, uid=os.getuid() + 1),
        ]
        self.procs([wrapper, app, tests, nested, terminal, remote, daemon, pi_claude, loose, *others])
        found = self.live()
        self.assertEqual(found['live'], 5, [s['command'] for s in found['list']])
        self.assertEqual(found['byProject'], {'braise': 1, 'hackathon': 1, 'paino': 1, 'software-factory': 1, 'standalone': 1})
        top = next(s for s in found['list'] if s['pid'] == app['pid'])
        self.assertEqual(top['rssBytes'], 900 * 2**20, 'a session holds the memory of its whole tree')
        self.assertEqual(next(s for s in found['list'] if s['pid'] == terminal['pid'])['projectId'], 'software-factory',
                         'a worktree counts for its main checkout')  # fmt: skip
        calls = json.loads((self.root / 'ao.json').read_text()).get('calls')
        self.assertIsNone(calls, 'nothing asks AO')

    def test_an_unreadable_process_list_refuses_as_unmeasured(self):
        self.env['CAPACITY_PS'] = str(self.tool('broken-ps', '#!/bin/sh\nexit 1\n'))
        self.run_bin('capacity', 'check', '--project', 'hackathon', ok=2)


class SpawnGuard(Processes):
    """bin/machine capacity check: the answer `capacity wait` and the AO adapters act on."""

    def test_allows_below_every_threshold(self):
        self.procs(self.claude('hackathon', 5))
        self.machine(pressure=2, swap=(6400, 8192), free_gib=10.5)
        result = self.run_bin('capacity', 'check', '--project', 'hackathon', ok=0)
        self.assertIn('room for a session (5 live', result.stdout)

    def test_refuses_at_the_project_cap_and_lists_the_largest_sessions(self):
        big = self.claude('hackathon', rss=3 * 2**30)
        self.procs(big + self.claude('hackathon', 5) + self.claude('paino'))
        result = self.run_bin('capacity', 'check', '--project', 'hackathon', ok=1)
        self.assertIn('6 live sessions in hackathon, the cap is 6', result.stdout)
        lines = result.stdout.splitlines()
        first = lines.index('Largest sessions now:')
        self.assertIn(f'pid-{big[0]["pid"]} (hackathon, 3.0G)', lines[first + 1])

    def test_the_machine_cap_counts_every_project_and_standalone(self):
        others = (
            self.claude('paino', 6) + self.claude('braise', 3) + self.claude(None) + self.claude('hackathon') + self.claude('nestle-vn')
        )
        self.procs(others)
        result = self.run_bin('capacity', 'check', '--project', 'hackathon', ok=1)
        self.assertIn(
            '12 live agent sessions on this Mac (paino 6, braise 3, hackathon 1, nestle-vn 1, standalone 1), the machine cap is 12',
            result.stdout,
        )
        self.procs(others[:-1])
        self.run_bin('capacity', 'check', '--project', 'hackathon', ok=0)
        self.run_bin('capacity', 'check', ok=0)

    def test_the_cap_is_per_project_and_read_from_ship_json(self):
        self.procs(self.claude('hackathon', 3))
        (self.root / 'hackathon' / 'ship.json').write_text(json.dumps({'capacity': {'maxWorkers': 3}}))
        self.assertIn('the cap is 3', self.run_bin('capacity', 'check', '--project', 'hackathon', ok=1).stdout)
        (self.root / 'hackathon' / 'ship.json').write_text(json.dumps({'capacity': {'maxWorkers': 4}}))
        self.run_bin('capacity', 'check', '--project', 'hackathon', ok=0)
        (self.root / 'hackathon' / 'ship.json').write_text(json.dumps({'capacity': {'maxWorkers': 'six'}}))
        self.run_bin('capacity', 'check', '--project', 'hackathon', ok=2)

    def test_refuses_at_memory_pressure_3_and_above(self):
        for level, code in ((2, 0), (3, 1), (4, 1)):
            self.machine(pressure=level, swap=(0, 1024), free_gib=100)
            result = self.run_bin('capacity', 'check', '--project', 'hackathon', ok=code)
            if code:
                self.assertIn(f'memory pressure is level {level}', result.stdout)

    def test_refuses_above_80_percent_swap(self):
        self.machine(pressure=1, swap=(8000, 10000), free_gib=100)
        self.run_bin('capacity', 'check', '--project', 'hackathon', ok=0)
        self.machine(pressure=1, swap=(8100, 10000), free_gib=100)
        self.assertIn('swap is 81% used', self.run_bin('capacity', 'check', '--project', 'hackathon', ok=1).stdout)

    def test_refuses_below_10_gib_free(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=9.9)
        self.assertIn('9.9 GiB free', self.run_bin('capacity', 'check', '--project', 'hackathon', ok=1).stdout)

    def test_the_four_failed_spawns_of_2026_11_12_would_have_been_refused(self):
        """Measured on this Mac while spawns failed with "peer disconnected before response": swap 17.2 of 18.0 GiB, 7 live
        sessions in one project, and earlier the same day 1 GiB free. Each alone refuses; together all are named."""
        self.procs(self.claude('hackathon', 7))
        self.machine(pressure=1, swap=(17.2 * 1024, 18.0 * 1024), free_gib=1.0)
        result = self.run_bin('capacity', 'check', '--project', 'hackathon', ok=1)
        for part in ('7 live sessions', 'swap is 96% used (17.2 of 18.0 GiB)', '1.0 GiB free'):
            self.assertIn(part, result.stdout)
        found = json.loads(self.run_bin('capacity', 'check', '--project', 'hackathon', '--json', ok=1).stdout)
        self.assertFalse(found['allowed'])
        self.assertEqual(len(found['reasons']), 3)


class ClaudeHook(Processes):
    """`bin/machine capacity claude-hook`: the same guard for an `ao spawn` a Claude Code session runs (the AO adapter), as a PreToolUse hook."""

    def hook(self, command, tool='Bash'):
        event = json.dumps({'tool_name': tool, 'tool_input': {'command': command}})
        return subprocess.run(
            [str(ROOT / 'libexec/capacity'), 'claude-hook'],
            input=event,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def test_refuses_ao_spawn_without_room_with_exit_2_and_lets_the_rest_through(self):
        self.machine(pressure=4, swap=(0, 1024), free_gib=100)
        refused = self.hook('cd x && ao spawn --project hackathon --prompt "go"')
        self.assertEqual(refused.returncode, 2)
        self.assertIn('memory pressure is level 4', refused.stderr)
        self.assertEqual(self.hook('ao session ls').returncode, 0)
        self.assertEqual(self.hook('echo ao spawn').returncode, 0)
        self.assertEqual(self.hook('ao spawn --project hackathon', tool='Read').returncode, 0)
        self.assertEqual(self.hook('bin/machine capacity override --minutes 9 --reason x').returncode, 2)
        self.machine(pressure=1, swap=(0, 1024), free_gib=100)
        self.assertEqual(self.hook('ao spawn --project hackathon --prompt go').returncode, 0)


class Override(Processes):
    def test_the_owner_override_lets_a_refused_spawn_through_until_it_ends(self):
        self.machine(pressure=4, swap=(0, 1024), free_gib=100)
        path = Path(self.env['CAPACITY_STATE_DIR']) / 'capacity-override.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'until': '2026-11-12T10:30:00+00:00', 'reason': 'owner demo'}))
        result = self.run_bin('capacity', 'check', '--project', 'hackathon', ok=0)
        self.assertIn('allowed by the owner override', result.stdout)
        path.write_text(json.dumps({'until': '2026-11-12T09:59:00+00:00', 'reason': 'expired'}))
        self.run_bin('capacity', 'check', '--project', 'hackathon', ok=1)

    def test_the_override_refuses_inside_an_agent_session_and_without_a_terminal(self):
        for name in ('AO_SESSION_ID', 'CLAUDECODE'):
            self.env[name] = '1'
            self.assertIn("owner's", self.run_bin('capacity', 'override', '--minutes', '30', '--reason', 'x', ok=1).stderr)
            del self.env[name]
        self.assertIn('from a terminal', self.run_bin('capacity', 'override', '--minutes', '30', '--reason', 'x', ok=1).stderr)
        self.assertFalse((Path(self.env['CAPACITY_STATE_DIR']) / 'capacity-override.json').exists())


PS = """\
  101     1  501  900000 02:00:00 /opt/homebrew/bin/bun.exe /Users/u/.local/lib/ao-pi-acp/0.17.1/dist/index.mjs --daemon AO_PROJECT_ID=hackathon AO_SESSION_ID=hackathon-1
  102   101  501  200000 02:00:00 /opt/homebrew/bin/claude -p --model opus --system-prompt-file /tmp/pi-claude-code-x AO_SESSION_ID=hackathon-1
  103   101  501    5000 02:00:00 node scripts/ship-gate.mjs AO_SESSION_ID=hackathon-1
  201     1  501  800000 02:00:00 /opt/homebrew/bin/bun.exe /Users/u/.local/lib/ao-pi-acp/0.17.1/dist/index.mjs --daemon AO_SESSION_ID=hackathon-2
  301     1  501  700000 02:00:00 /opt/homebrew/bin/bun.exe /Users/u/.local/lib/ao-pi-acp/0.17.1/dist/index.mjs --daemon AO_SESSION_ID=gone-9
  401     1  501   10000 02:00:00 /Applications/Agent Orchestrator.app/Contents/Resources/daemon/ao chat-host hackathon-1 x AO_SESSION_ID=hackathon-1
  402     1  501   10000 02:00:00 /Applications/Docker.app/Contents/MacOS/com.docker.backend AO_SESSION_ID=hackathon-1
  403     1  501   10000 02:00:00 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --load-extension=/u/.pi/agent/x AO_SESSION_ID=hackathon-1
  404     1  501   10000 02:00:00 /Applications/Visual Studio Code.app/Contents/MacOS/Electron node /u/pi-coding-agent/x AO_SESSION_ID=hackathon-1
  405     1  501   10000 02:00:00 /Applications/Docker.app/Contents/MacOS/com.docker.vmnetd node /u/ao-pi-acp/x AO_SESSION_ID=hackathon-1
  501     1    0  700000 02:00:00 /opt/homebrew/bin/bun.exe /Users/u/.local/lib/ao-pi-acp/0.17.1/dist/index.mjs --daemon AO_SESSION_ID=hackathon-1
  701     1  501   90000 10:20:00 /opt/homebrew/bin/node /w/hackathon-162/recommendation-module/scripts/serve-studio-preview.mjs /tmp/studio-split-x/deployment.json AO_SESSION_ID=hackathon-2
  702     1  501   90000 00:05:00 /opt/homebrew/bin/node /w/hackathon-9/recommendation-module/scripts/serve-studio-preview.mjs /tmp/d.json AO_SESSION_ID=hackathon-2
  703   201  501   90000 10:00:00 /opt/homebrew/bin/node /w/x/recommendation-module/scripts/serve-studio-preview.mjs /tmp/e.json AO_SESSION_ID=hackathon-2
  601     1  501  700000 02:00:00 /opt/homebrew/bin/bun.exe /Users/u/.local/lib/ao-pi-acp/0.17.1/dist/index.mjs --daemon"""


class Reaper(Fixture):
    def setUp(self):
        super().setUp()
        (self.root / 'ps.txt').write_text(PS.replace(' 501 ', f' {os.getuid()} '))
        self.kills = self.root / 'kills'
        self.env['REAP_PS'] = str(self.root / 'ps.txt')
        self.env['REAP_KILL'] = str(self.tool('kill', f'#!/bin/sh\necho "$@" >> {self.kills}\n'))
        self.sessions([worker('hackathon-1', status='exited', state='exited'), worker('hackathon-2')])

    def reaped(self, *args):
        found = json.loads(self.run_bin('reap-orphans', '--json', *args, ok=0).stdout)
        return sorted(o['pid'] for o in found['orphans'])

    def test_dry_run_lists_agent_processes_of_exited_or_deleted_sessions_and_kills_nothing(self):
        self.assertEqual(self.reaped(), [101, 102, 301])
        self.assertFalse(self.kills.exists(), 'dry run is the default')
        text = self.run_bin('reap-orphans', ok=0).stdout
        self.assertIn('would stop (dry run', text)
        self.assertIn('hackathon-1: AO session exited', text)
        self.assertIn('gone-9: not listed by AO (deleted)', text)

    def test_never_live_workers_test_runners_the_app_docker_browsers_or_other_users(self):
        reaped = self.reaped()
        for pid, what in ((201, 'a live worker'), (103, 'a gate, not an agent'), (401, 'the AO app'), (402, 'Docker'), (403, 'a browser'), (404, 'an editor'), (405, 'Docker'),
                          (501, 'another user'), (601, 'no AO session')):  # fmt: skip
            self.assertNotIn(pid, reaped, what)

    def test_apply_sends_plain_sigterm_only(self):
        self.reaped('--apply')
        self.assertEqual(sorted(self.kills.read_text().splitlines()), ['101', '102', '301'], 'one `kill PID` each: no -9, no signal flag')

    def test_unreadable_ao_touches_nothing(self):
        self.env['AO'] = str(self.tool('broken-ao', '#!/bin/sh\nexit 1\n'))
        self.run_bin('reap-orphans', '--apply', ok=2)
        self.assertFalse(self.kills.exists())

    def test_the_launchd_plist_runs_the_dry_run_every_10_minutes_and_logs(self):
        plist = (ROOT / 'launchd' / 'dev.dartdesk.reap-orphans.plist').read_text()
        self.assertIn(
            '<string>/Users/vietthangvunguyen/Workspace/software-factory/bin/machine</string>\n    <string>reap-orphans</string>', plist
        )
        self.assertNotIn('--apply', plist.split('<plist')[1], 'the scheduled run never stops anything')
        self.assertIn('<key>StartInterval</key><integer>600</integer>', plist)
        self.assertIn('Library/Logs/reap-orphans.log', plist)


class PreviewServers(Fixture):
    """A preview server left by an exited gate, capture or test run: bin/machine reap-orphans stops it, bin/ship gate-census lists it."""

    def setUp(self):
        super().setUp()
        (self.root / 'ps.txt').write_text(PS.replace(' 501 ', f' {os.getuid()} '))
        self.kills = self.root / 'kills'
        self.env.update({
            'REAP_PS': str(self.root / 'ps.txt'),
            'REAP_KILL': str(self.tool('kill', f'#!/bin/sh\necho "$@" >> {self.kills}\n')),
            'CAPACITY_PREVIEW_PATTERNS': 'serve-studio-preview[.]mjs',
        })  # fmt: skip
        self.sessions([worker('hackathon-1', status='exited', state='exited'), worker('hackathon-2')])

    def test_the_reaper_stops_a_preview_whose_starter_is_gone_and_only_with_apply(self):
        found = json.loads(self.run_bin('reap-orphans', '--json', ok=0).stdout)
        previews = [o['pid'] for o in found['orphans'] if 'preview server' in o['reason']]
        self.assertEqual(previews, [701], "a live session's server counts too; one under an hour old or with a live parent does not")
        self.assertFalse(self.kills.exists(), 'dry run is the default')
        self.run_bin('reap-orphans', '--apply', ok=0)
        self.assertIn('701', self.kills.read_text().split())
        self.assertNotIn('702', self.kills.read_text().split())
        self.assertNotIn('703', self.kills.read_text().split())

    def test_without_preview_patterns_no_server_is_touched(self):
        self.env['CAPACITY_PREVIEW_PATTERNS'] = ''
        found = json.loads(self.run_bin('reap-orphans', '--json', ok=0).stdout)
        self.assertEqual([o for o in found['orphans'] if 'preview server' in o['reason']], [])

    def test_the_census_lists_leftover_previews_and_does_not_fail_for_them(self):
        ps = self.root / 'census-ps'
        ps.write_text(
            '#!/bin/sh\ncat <<EOF\n'
            '  701     1 10:20:00 node /w/recommendation-module/scripts/serve-studio-preview.mjs /tmp/a.json\n'
            '  703   201 10:00:00 node /w/recommendation-module/scripts/serve-studio-preview.mjs /tmp/b.json\n'
            '  201     1 10:00:00 node vitest\nEOF\n'
        )
        ps.chmod(0o755)
        env = {**self.env, 'SHIP_PS': str(ps), 'SHIP_GATE_LOCK': str(self.root / 'gate.lock'), 'SHIP_GATE_HEAVY': 'nothing-heavy-here'}
        result = subprocess.run(
            [str(ROOT / 'libexec/gate-census'), '--json'], env=env, capture_output=True, text=True, timeout=60, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([p['pid'] for p in json.loads(result.stdout)['leftoverPreviews']], [701])


class Worktrees(Fixture):
    """The worktree cap (bin/machine capacity) and bin/machine prune-worktrees."""

    def setUp(self):
        super().setUp()
        self.trees = Path(self.env['AO_DATA_DIR']) / 'worktrees' / 'hackathon'
        self.archive_log = self.root / 'archived'
        self.env['SESSION_ARCHIVE'] = str(
            self.tool('session-archive', f'#!/bin/sh\necho "$@" >> {self.archive_log}\necho \'{{"action":"archived","reason":"ok"}}\'\n')
        )

    def tree(self, name, dirty=False, unpushed=False):
        path = self.trees / name
        path.mkdir(parents=True)
        run = lambda *a: subprocess.run(['git', '-C', str(path), *a], capture_output=True, check=True)
        run('init', '-q', '-b', 'main')
        run('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'c')
        if not unpushed:
            run('update-ref', 'refs/remotes/origin/main', 'HEAD')
        if dirty:
            (path / 'notes.txt').write_text('x')
        return path

    def test_capacity_refuses_at_the_worktree_cap_and_reads_it_from_ship_json(self):
        for i in range(15):
            (self.trees / f'hackathon-{i}').mkdir(parents=True)
        (self.trees / 'orchestrator').mkdir()
        self.assertIn(
            '15 AO worktrees for hackathon, the cap is 15', self.run_bin('capacity', 'check', '--project', 'hackathon', ok=1).stdout
        )
        self.sessions([], ship={'capacity': {'maxWorktrees': 16}})
        self.run_bin('capacity', 'check', '--project', 'hackathon', ok=0)

    def setup_sessions(self):
        self.tree('hackathon-1')
        self.tree('hackathon-2', dirty=True)
        self.tree('hackathon-3', unpushed=True)
        self.tree('hackathon-4')
        self.tree('hackathon-5')
        self.tree('stray-9')
        self.sessions([
            worker('hackathon-1', status='exited', state='exited'),
            worker('hackathon-2', status='terminated', state='exited'),
            worker('hackathon-3', status='exited', state='exited'),
            worker('hackathon-4', state='idle'),
            worker('hackathon-5'),
        ])  # fmt: skip

    def test_dry_run_lists_exited_and_terminated_sessions_and_changes_nothing(self):
        self.setup_sessions()
        rows = {r['session']: r for r in json.loads(self.run_bin('prune-worktrees', '--project', 'hackathon', '--json', ok=0).stdout)}
        self.assertEqual(rows['hackathon-1']['action'], 'clean and pushed')
        self.assertEqual(rows['hackathon-2']['action'], 'rescue first')
        self.assertIn('1 uncommitted', rows['hackathon-2']['detail'])
        self.assertEqual(rows['hackathon-3']['action'], 'rescue first')
        self.assertIn('1 commit(s) on no remote branch', rows['hackathon-3']['detail'])
        self.assertEqual(rows['hackathon-4']['action'], 'live, left alone')
        self.assertEqual(rows['hackathon-5']['action'], 'live, left alone')
        self.assertEqual(rows['stray-9']['action'], 'left')
        self.assertFalse(self.archive_log.exists())

    def test_apply_archives_through_session_archive_never_a_live_session_then_runs_cleanup(self):
        self.setup_sessions()
        self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', ok=0)
        self.assertEqual(
            sorted(self.archive_log.read_text().splitlines()),
            ['--apply --json hackathon-1', '--apply --json hackathon-2', '--apply --json hackathon-3'],
            'the archive rescues the dirty and unpushed ones first; live and unlisted ones are never passed',
        )
        calls = json.loads((self.root / 'ao.json').read_text())['calls']
        self.assertIn(['session', 'cleanup', '--project', 'hackathon'], calls)
        self.assertEqual(json.loads((self.root / 'ao.json').read_text())['cleanupStdin'], 'yes\n')

    def test_a_held_worktree_of_an_exited_session_is_never_archived_even_with_apply(self):
        self.setup_sessions()
        held_path = str(self.trees / 'hackathon-3')
        hold = ['hackathon-1', {'path': held_path, 'reason': 'leftovers saved as a patch; ticket 629 has not absorbed it'}]
        self.sessions(json.loads((self.root / 'ao.json').read_text())['sessions'], ship={'capacity': {'holdWorktrees': hold}})
        result = self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', ok=0)
        self.assertEqual(self.archive_log.read_text().splitlines(), ['--apply --json hackathon-2'], 'only the unheld exited session')
        self.assertRegex(result.stdout, r'hackathon-1 +exited +HELD \(held in ship.json\)')
        self.assertRegex(result.stdout, r'hackathon-3 +exited +HELD \(leftovers saved as a patch; ticket 629 has not absorbed it\)')
        self.assertTrue((self.trees / 'hackathon-1').exists())
        self.assertTrue((self.trees / 'hackathon-3').exists())

    def test_a_held_terminated_worktree_stops_ao_session_cleanup_for_its_project(self):
        self.setup_sessions()
        self.sessions(json.loads((self.root / 'ao.json').read_text())['sessions'], ship={'capacity': {'holdWorktrees': ['hackathon-2']}})
        result = self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', ok=0)
        self.assertNotIn('hackathon-2', self.archive_log.read_text())
        self.assertNotIn(['session', 'cleanup', '--project', 'hackathon'], json.loads((self.root / 'ao.json').read_text())['calls'])
        self.assertIn('ao session cleanup not run for hackathon', result.stderr)

    def test_an_unreadable_hold_list_leaves_the_project_alone(self):
        self.setup_sessions()
        (self.project / 'ship.json').write_text('{"capacity": {"holdWorktrees": [3]}}')
        result = self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', ok=1)
        self.assertIn('hackathon left alone, its hold list cannot be read', result.stderr)
        self.assertFalse(self.archive_log.exists())

    def test_without_session_archive_nothing_is_archived(self):
        self.setup_sessions()
        self.env['SESSION_ARCHIVE'] = str(self.root / 'missing')
        rows = json.loads(self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', '--json', ok=0).stdout)
        self.assertEqual({r.get('outcome') for r in rows if r['action'] in ('clean and pushed', 'rescue first')}, {'skipped'})
        self.assertTrue((self.trees / 'hackathon-2').exists())


class RetireIdle(Fixture):
    def setUp(self):
        super().setUp()
        self.archive_log = self.root / 'archived'
        self.env['SESSION_ARCHIVE'] = str(
            self.tool('session-archive', f'#!/bin/sh\necho "$@" >> {self.archive_log}\necho \'{{"action":"archived"}}\'\n')
        )
        old = '2026-11-12T07:30:00+00:00'
        self.sessions([
            worker('hackathon-1', state='idle', last=old),
            worker('hackathon-2', state='idle', last='2026-11-12T08:30:00+00:00'),
            worker('hackathon-3', state='idle', last=old, unpushed=2),
            worker('hackathon-4', state='idle', last=old, prs=[{'number': 7, 'state': 'open'}]),
            worker('hackathon-5', state='idle', last=old, prs=[{'number': 8, 'state': 'merged'}]),
            worker('hackathon-6', state='active', last=old),
            worker('hackathon-7', state='idle', last=old, kind='orchestrator'),
            {**worker('hackathon-8', state='idle', last=old), 'branchState': None},
        ])  # fmt: skip

    def test_only_idle_workers_past_2_hours_with_everything_pushed_and_no_open_pr(self):
        found = json.loads(self.run_bin('retire-idle', '--json', ok=0).stdout)
        self.assertEqual([f['id'] for f in found], ['hackathon-1', 'hackathon-5'])
        self.assertFalse(self.archive_log.exists(), 'dry run is the default')

    def test_apply_calls_session_archive_for_each_and_a_refusal_is_reported(self):
        self.run_bin('retire-idle', '--apply', ok=0)
        self.assertEqual(self.archive_log.read_text().splitlines(), ['--apply --json hackathon-1', '--apply --json hackathon-5'])
        self.tool('session-archive', '#!/bin/sh\necho \'{"action":"refused","reason":"dirty worktree"}\'\nexit 3\n')
        found = json.loads(self.run_bin('retire-idle', '--apply', '--json', ok=0).stdout)
        self.assertEqual({f['outcome'] for f in found}, {'refused'})
        self.assertEqual(found[0]['detail'], 'dirty worktree')

    def test_a_held_session_is_never_retired(self):
        (self.project / 'ship.json').write_text(json.dumps({'capacity': {'holdWorktrees': ['hackathon-1']}}))
        found = json.loads(self.run_bin('retire-idle', '--apply', '--json', ok=0).stdout)
        self.assertEqual([f['id'] for f in found], ['hackathon-5'])
        self.assertEqual(self.archive_log.read_text().splitlines(), ['--apply --json hackathon-5'])

    def test_without_session_archive_nothing_is_archived(self):
        self.env['SESSION_ARCHIVE'] = str(self.root / 'missing')
        found = json.loads(self.run_bin('retire-idle', '--apply', '--json', ok=0).stdout)
        self.assertEqual({f['outcome'] for f in found}, {'skipped'})

    def test_the_idle_limit_is_per_project(self):
        self.sessions(json.loads((self.root / 'ao.json').read_text())['sessions'], ship={'capacity': {'idleHours': 1}})
        found = json.loads(self.run_bin('retire-idle', '--json', ok=0).stdout)
        self.assertIn('hackathon-2', [f['id'] for f in found])


class DiskFloor(Fixture):
    def test_alerts_and_exits_3_below_the_floor(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=9.5)
        result = self.run_bin('disk-report', '--root', str(self.root / 'none'), '--top', '1', ok=3)
        first = result.stdout.splitlines()[0]
        self.assertTrue(first.startswith('DISK FLOOR ALERT: 9.5 GiB free'), first)
        self.assertIn('below the 10 GiB floor', first)
        self.assertIn('bin/machine worktree-sweep --apply', first)

    def test_quiet_above_the_floor_and_the_floor_comes_from_ship_json_or_the_flag(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=12)
        self.assertIn('Free disk: 12.0 GiB', self.run_bin('disk-report', '--root', str(self.root / 'none'), ok=0).stdout)
        self.sessions([], ship={'capacity': {'diskFloorGiB': 20}})
        self.run_bin('disk-report', '--root', str(self.root / 'none'), '--project', 'hackathon', ok=3)
        self.run_bin('disk-report', '--root', str(self.root / 'none'), '--floor', '5', ok=0)
        found = json.loads(self.run_bin('disk-report', '--root', str(self.root / 'none'), '--json', '--floor', '15', ok=3).stdout)
        self.assertTrue(found['floor']['below'])


class Cleanup(Fixture):
    """bin/machine cleanup: the threshold-driven clean-up of the ship-fixes brief, item 13. One test per rule."""

    def setUp(self):
        super().setUp()
        self.cleanup_fixture()

    def cleanup_fixture(self):
        self.env['REAP_ORPHANS'] = str(self.tool('reap', f'#!/bin/sh\necho "$@" >> {self.root / "reaped"}\necho reaped 0\n'))
        self.docker_log = self.root / 'docker-calls'
        self.env['CLEANUP_DOCKER'] = str(
            self.tool(
                'docker',
                (
                    f'#!/bin/sh\necho "$@" >> {self.docker_log}\n'
                    'case "$1" in ps) echo postgres:16; echo postgres:16; echo redis:7 ;; volume) echo braise_data; echo nestle-vn-objects ;; esac\n'
                ),
            )
        )
        old = '2026-11-12T07:00:00+00:00'
        merged, closed = {'number': 1, 'state': 'merged'}, {'number': 2, 'state': 'closed'}
        self.all_sessions = [
            worker('done-1', state='idle', last=old, prs=[merged]),
            worker('done-2', state='idle', last=old, prs=[merged, closed]),
            worker('open-pr', state='idle', last=old, prs=[merged, {'number': 3, 'state': 'open'}]),
            worker('draft-pr', state='idle', last=old, prs=[{'number': 4, 'state': 'draft'}]),
            worker('unpushed', state='idle', last=old, prs=[merged], unpushed=1),
            {**worker('unknown-push', state='idle', last=old, prs=[merged]), 'branchState': None},
            worker('running', state='active', prs=[merged]),
            worker('no-pr', state='idle', last=old),
            worker('orchestrator', state='idle', last=old, prs=[merged], kind='orchestrator'),
        ]
        self.sessions(self.all_sessions)

    def ao_calls(self):
        return json.loads((self.root / 'ao.json').read_text()).get('calls', [])

    def kills(self):
        return [c[2] for c in self.ao_calls() if c[:2] == ['session', 'kill']]

    def test_above_both_lines_it_changes_nothing(self):
        self.machine(pressure=1, swap=(8500, 10000), free_gib=25)
        result = self.run_bin('cleanup', '--apply', ok=0)
        self.assertIn('above both lines', result.stdout)
        self.assertEqual(self.kills(), [])
        self.assertNotIn(['session', 'cleanup'], self.ao_calls())

    def test_the_soft_line_is_under_25_gib_free_or_over_85_percent_swap(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=24.9)
        self.assertIn('SOFT LINE: 24.9 GiB free, under 25 GiB', self.run_bin('cleanup', ok=1).stdout)
        self.machine(pressure=1, swap=(8600, 10000), free_gib=100)
        self.assertIn('SOFT LINE: swap 86% used, over 85%', self.run_bin('cleanup', ok=1).stdout)

    def test_the_hard_line_is_under_10_gib_free_or_over_95_percent_swap(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=9.9)
        self.assertIn('HARD LINE: 9.9 GiB free, under 10 GiB', self.run_bin('cleanup', ok=3).stdout)
        self.machine(pressure=1, swap=(9600, 10000), free_gib=100)
        self.assertIn('HARD LINE: swap 96% used, over 95%', self.run_bin('cleanup', ok=3).stdout)

    def test_dry_run_is_the_default_and_ends_nothing(self):
        self.machine(pressure=1, swap=(9600, 10000), free_gib=5)
        result = self.run_bin('cleanup', ok=3)
        self.assertIn('2, would end', result.stdout)
        self.assertEqual(self.kills(), [])
        self.assertFalse((self.root / 'reaped').exists())
        self.assertNotIn(['session', 'cleanup'], self.ao_calls())

    def test_only_idle_workers_with_every_pr_merged_or_closed_and_nothing_unpushed_are_ended(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        self.run_bin('cleanup', '--apply', ok=1)
        self.assertEqual(
            sorted(self.kills()),
            ['done-1', 'done-2'],
            'never an open or draft PR, unpushed or unknown work, a running session, no PR, or an orchestrator',
        )

    def test_at_a_line_it_reaps_orphans_then_runs_ao_session_cleanup_answering_yes(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        self.run_bin('cleanup', '--apply', ok=1)
        self.assertEqual((self.root / 'reaped').read_text().split(), ['--apply'])
        calls = self.ao_calls()
        self.assertEqual(calls[-1][:2], ['session', 'ls'], 'AO is read again after the clean-up for the report')
        self.assertIn(['session', 'cleanup'], calls)
        self.assertGreater(calls.index(['session', 'cleanup']), max(i for i, c in enumerate(calls) if c[:2] == ['session', 'kill']))
        self.assertEqual(json.loads((self.root / 'ao.json').read_text())['cleanupStdin'], 'yes\n')

    def test_a_workspace_cleanup_skips_is_reported_with_its_files_and_never_deleted(self):
        tree = Path(self.env['AO_DATA_DIR']) / 'worktrees' / 'hackathon' / 'hackathon-102'
        tree.mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(tree)], check=True)
        (tree / '.claude').mkdir()
        (tree / '.claude' / 'settings.local.json').write_text('{}')
        state = json.loads((self.root / 'ao.json').read_text())
        state['terminated'] = [{**worker('hackathon-102'), 'isTerminated': True, 'status': 'terminated', 'activity': 'exited'}]
        (self.root / 'ao.json').write_text(json.dumps(state))
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        result = self.run_bin('cleanup', '--apply', ok=1)
        self.assertIn(f'hackathon-102  {tree}: .claude/settings.local.json', result.stdout)
        self.assertTrue((tree / '.claude' / 'settings.local.json').exists())

    def test_docker_images_in_use_and_volumes_are_reported_and_never_deleted(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=5)
        result = self.run_bin('cleanup', '--apply', ok=3)
        self.assertIn('Docker images in use (never deleted): postgres:16, redis:7', result.stdout)
        self.assertIn('Docker volumes (never deleted): 2: braise_data, nestle-vn-objects', result.stdout)
        calls = self.docker_log.read_text().splitlines()
        self.assertEqual(calls, ['ps --format {{.Image}}', 'volume ls --format {{.Name}}'], 'reads only: no rm, rmi, prune')

    def test_a_held_session_is_never_ended_and_holds_back_ao_session_cleanup(self):
        state = json.loads((self.root / 'ao.json').read_text())
        state['terminated'] = [{**worker('gone-1'), 'isTerminated': True, 'status': 'terminated', 'activity': 'exited'}]
        (self.root / 'ao.json').write_text(json.dumps(state))
        (self.project / 'ship.json').write_text(
            json.dumps({'capacity': {'holdWorktrees': [{'id': 'done-1', 'reason': 'patch not absorbed'}]}})
        )
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        result = self.run_bin('cleanup', '--apply', ok=1)
        self.assertEqual(self.kills(), ['done-2'])
        self.assertIn('HELD done-1: patch not absorbed', result.stdout)
        self.assertIn(['session', 'cleanup'], self.ao_calls(), 'only a held terminated session stops the cleanup')
        (self.project / 'ship.json').write_text(json.dumps({'capacity': {'holdWorktrees': ['gone-1']}}))
        result = self.run_bin('cleanup', '--apply', ok=1)
        self.assertIn('not run: it would reach held terminated worktrees (gone-1)', result.stdout)

    def test_unreadable_ao_touches_nothing(self):
        self.env['AO'] = str(self.tool('broken-ao', '#!/bin/sh\nexit 1\n'))
        self.machine(pressure=1, swap=(9900, 10000), free_gib=1)
        self.run_bin('cleanup', '--apply', ok=2)
        self.assertFalse((self.root / 'reaped').exists())


class OtherHarness(Fixture):
    """Under a harness that keeps no sessions on this Mac (claude-project, none), the machine scripts list and end none: each says so in
    one line, exits 0, and never calls AO; cleanup still runs the orphan reaper and its report at a line."""

    cleanup_fixture = Cleanup.cleanup_fixture
    ao_calls = Cleanup.ao_calls

    def setUp(self):
        super().setUp()
        self.cleanup_fixture()
        self.env['SF_HARNESS'] = 'claude-project'

    def test_cleanup_ends_no_session_and_still_reaps_orphans_at_a_line(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        result = self.run_bin('cleanup', '--apply', ok=1)
        self.assertIn('the claude-project harness keeps no sessions on this Mac to end or reclaim; nothing is touched', result.stderr)
        self.assertEqual(self.ao_calls(), [])
        self.assertEqual((self.root / 'reaped').read_text().split(), ['--apply'])
        self.assertIn('0, ended', result.stdout)

    def test_prune_worktrees_and_retire_idle_touch_nothing_and_say_why(self):
        for name, verb in (('prune-worktrees', 'prune'), ('retire-idle', 'retire')):
            result = self.run_bin(name, '--apply', ok=0)
            self.assertIn(f'the claude-project harness keeps no sessions on this Mac to {verb}', result.stdout)
            self.assertEqual(json.loads(self.run_bin(name, '--json', ok=0).stdout), [])
        self.env['SF_HARNESS'] = 'none'
        self.assertIn('the none harness keeps no sessions', self.run_bin('retire-idle', ok=0).stdout)
        self.assertEqual(self.ao_calls(), [])


class Thresholds(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(
            machine.DEFAULTS,
            {
                'softDiskGiB': 25,
                'softSwapPercent': 85,
                'hardDiskGiB': 10,
                'hardSwapPercent': 95,
                'maxWorkers': 6,
                'maxSessionsMachine': 12,
                'maxWorktrees': 15,
                'memoryPressureLevel': 3,
                'swapPercent': 80,
                'diskFloorGiB': 10,
                'idleHours': 2,
            },
        )


if __name__ == '__main__':
    unittest.main()
