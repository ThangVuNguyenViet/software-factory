"""bin/harness ao-patch against a fixture upstream git repository, with fake `ao` and `go` on PATH that record what they were asked to do."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AO_PATCH = ROOT / 'libexec' / 'ao-patch'

PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>{version}</string></dict></plist>
"""

FAKE_AO = r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
home = Path(os.environ['FAKE_AO_DIR'])
calls = home / 'calls.jsonl'
with calls.open('a') as f:
    f.write(json.dumps(sys.argv[1:]) + '\n')
db = home / 'sessions.json'
rows = json.loads(db.read_text()) if db.exists() else []
args = sys.argv[1:]
if args[:2] == ['session', 'ls']:
    every = '--all' in args
    project = args[args.index('--project') + 1] if '--project' in args else None
    shown = [r for r in rows if (every or r['projectId'] == project) and ('--include-terminated' in args or not r['isTerminated'])]
    print(json.dumps({'data': shown}))
elif args[:1] == ['spawn']:
    name = args[args.index('--name') + 1]
    sid = f'software-factory-{100 + len(rows)}'
    rows.append({'id': sid, 'projectId': args[args.index('--project') + 1], 'displayName': name, 'status': 'working',
                 'activity': 'active', 'isTerminated': False})
    db.write_text(json.dumps(rows))
    (home / f'{sid}.prompt').write_text(args[args.index('--prompt') + 1])
    print(f'Spawned {sid}')
elif args[:1] == ['status']:
    pid = int((home / 'daemon.pid').read_text()) if (home / 'daemon.pid').exists() else 1
    print(json.dumps({'state': 'ready', 'pid': pid, 'executablePath': os.environ.get('FAKE_AO_EXE', '/nowhere')}))
elif args[:1] == ['version']:
    exe = os.environ.get('FAKE_AO_EXE')
    import subprocess
    print(subprocess.run([exe, 'version'], capture_output=True, text=True).stdout.strip() if exe else '0.0.0 commit fake')
"""

FAKE_GO = r"""#!/usr/bin/env python3
import os, sys
from pathlib import Path
with open(os.path.join(os.environ['FAKE_AO_DIR'], 'go.jsonl'), 'a') as f:
    f.write(' '.join(sys.argv[1:]) + '\n')
if sys.argv[1] == 'version':
    print('go version go1.27.1 darwin/arm64')
elif sys.argv[1] == 'build':
    import re
    flags = sys.argv[sys.argv.index('-ldflags') + 1]
    commit = re.search(r'Commit=(\S+)', flags)[1]
    version = re.search(r'Version=(\S+)', flags)[1]
    out = Path(sys.argv[sys.argv.index('-o') + 1])
    out.write_text(os.environ['FAKE_DAEMON_SRC'].replace('@@STAMP@@', f'{version} commit {commit} patched'))
    out.chmod(0o755)
elif sys.argv[1] == 'test':
    with open(os.path.join(os.environ['FAKE_AO_DIR'], 'go-test-env.txt'), 'w') as f:
        f.write('\n'.join(sorted(k for k in os.environ if k.startswith('AO_'))))
    if os.environ.get('FAKE_GO_TEST_FAIL'):
        print('--- FAIL: TestDefault'); sys.exit(1)
    print('ok')
"""


FAKE_NPM = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.path.join(os.environ['FAKE_AO_DIR'], 'npm.jsonl'), 'a') as f:
    f.write(json.dumps({'cwd': os.getcwd(), 'args': sys.argv[1:]}) + '\n')
mode = os.environ.get('FAKE_VITEST')
if sys.argv[1:3] == ['vitest', 'related'] and mode:
    print(' FAIL  src/slow.test.tsx > times out under load')
    print(' FAIL  src/slow.test.tsx > another')
    sys.exit(1)
if sys.argv[1:3] == ['vitest', 'run'] and mode == 'broken':
    print(' FAIL  src/slow.test.tsx > still fails'); sys.exit(1)
"""


FAKE_LOGGER = r"""#!/bin/sh
printf '%s\n' "$(basename "$0") $*" >> "$FAKE_AO_DIR/net.log"
case "$(basename "$0")" in launchctl) exit "${FAKE_LAUNCHCTL_RC:-0}";; esac
"""


FAKE_KILL = r"""#!/usr/bin/env python3
# kill -9 <daemon pid>: the app respawns the daemon with the next pid, unless FAKE_NO_RESPAWN; FAKE_KILL_HOSTS drops the hosts too.
import json, os, sys
from pathlib import Path
home = Path(os.environ['FAKE_AO_DIR'])
with (home / 'calls.jsonl').open('a') as f:
    f.write(json.dumps(['kill', *sys.argv[1:]]) + '\n')
pid_file = home / 'daemon.pid'
pid = int(pid_file.read_text()) if pid_file.exists() else 1
if sys.argv[1:] == ['-9', str(pid)] and not os.environ.get('FAKE_NO_RESPAWN'):
    pid_file.write_text(str(pid + 1))
    if os.environ.get('FAKE_KILL_HOSTS'):
        (home / 'hosts').write_text('')
"""


FAKE_PGREP = r"""#!/usr/bin/env python3
import os, sys
from pathlib import Path
home = Path(os.environ['FAKE_AO_DIR'])
pattern = sys.argv[-1]
if '/Contents/MacOS/' in pattern:
    sys.exit(1 if os.environ.get('FAKE_NO_APP') else 0)
if 'chat-host|pty-host' in pattern:
    hosts = (home / 'hosts').read_text().split() if (home / 'hosts').exists() else []
    print('\n'.join(hosts))
    sys.exit(0 if hosts else 1)
sys.exit(1)
"""


FAKE_DAEMON = r"""#!/usr/bin/env python3
# The bundled daemon: `version` prints the stamp; `daemon` serves /healthz on AO_PORT.
import http.server, json, os, sys
VERSION = '@@STAMP@@'
if sys.argv[1:] == ['version']:
    print(VERSION); sys.exit(0)
if sys.argv[1:] == ['daemon']:
    if os.environ.get('FAKE_DAEMON_BROKEN'):
        sys.exit(3)
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({'status': 'ok'}).encode()
            self.send_response(200); self.end_headers(); self.wfile.write(body)
        def log_message(self, *a):
            pass
    http.server.HTTPServer(('127.0.0.1', int(os.environ['AO_PORT'])), H).serve_forever()
"""


FAKE_OSASCRIPT = r"""#!/bin/sh
printf '%s\n' "$*" >> "$FAKE_AO_DIR/notifications.log"
"""


class AoPatch(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='ao-patch-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fakes = self.root / 'fakebin'
        fakes.mkdir()
        fakes_all = (
            ('ao', FAKE_AO),
            ('go', FAKE_GO),
            ('npm', FAKE_NPM),
            ('npx', FAKE_NPM),
            ('osascript', FAKE_OSASCRIPT),
            ('launchctl', FAKE_LOGGER),
            ('kill', FAKE_KILL),
            ('pgrep', FAKE_PGREP),
            ('codesign', '#!/bin/sh\nexit 0\n'),
            ('gh', FAKE_LOGGER),
        )
        for name, body in fakes_all:
            (fakes / name).write_text(body)
            (fakes / name).chmod(0o755)
        self.fake = self.root / 'fake-ao'
        self.fake.mkdir()
        self.kit = self.root / 'kit'
        (self.kit / 'patches').mkdir(parents=True)
        self.cache = self.root / 'cache'
        self.app = self.root / 'Agent Orchestrator.app'
        self.env = {
            **os.environ,
            'PATH': f'{fakes}:{os.environ["PATH"]}',
            'HOME': str(self.root),
            'FAKE_AO_DIR': str(self.fake),
            'FAKE_DAEMON_SRC': FAKE_DAEMON,
            'AO_PATCH_KIT': str(self.kit),
            'AO_PATCH_CACHE': str(self.cache),
            'AO_PATCH_UPSTREAM': str(self.root / 'upstream.git'),
            'AO_PATCH_APP': str(self.app),
            'AO_PATCH_PROJECT': 'software-factory',
            'AO_PATCH_RESTART_WAIT': '0',
            'AO_PATCH_NO_GATE': '1',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
            'GIT_CONFIG_GLOBAL': '/dev/null',
        }
        self.env.pop('AO_SESSION_ID', None)
        self.upstream = self.root / 'upstream'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(self.upstream)], check=True, env=self.env)
        self.write('backend/go.mod', 'module example.com/ao\n\ngo 1.27.1\n')
        self.write('backend/internal/chat/default.go', 'package chat\n\nconst DefaultHarness = "claude-code"\n\nconst Other = 1\n')
        self.write('backend/cmd/ao/main.go', 'package main\n\nfunc main() {}\n')
        self.commit_and_tag('v0.1.0')
        subprocess.run(['git', 'clone', '-q', '--bare', str(self.upstream), str(self.root / 'upstream.git')], check=True, env=self.env)

    # ------------------------------------------------------------ fixtures

    def git(self, *args, cwd=None):
        return subprocess.run(
            ['git', '-C', str(cwd or self.upstream), *args], text=True, capture_output=True, check=True, env=self.env
        ).stdout

    def write(self, rel, text):
        path = self.upstream / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit_and_tag(self, tag, message='release'):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)
        self.git('tag', tag)
        if (self.root / 'upstream.git').exists():
            self.git('push', '-q', str(self.root / 'upstream.git'), 'main', '--tags')

    def make_patch(self, name, rel, old, new, why='Pi Chat is our default harness.', drop='upstream makes the default configurable'):
        """One more commit in the patch series (branch kit, cut from upstream main at the first patch), saved to the kit as name."""
        branches = self.git('branch', '--list', 'kit')
        self.git('checkout', '-q', 'kit' if branches.strip() else '-b', *([] if branches.strip() else ['kit']))
        path = self.upstream / rel
        path.write_text(path.read_text().replace(old, new))
        subject = name.split('-', 1)[1].removesuffix('.patch').replace('-', ' ')
        self.git('commit', '-q', '-am', f'{subject}\n\nWhy: {why}\nDrop-when: {drop}')
        out = self.git('format-patch', '-1', '--stdout', '--zero-commit', 'HEAD')
        self.git('checkout', '-q', 'main')
        (self.kit / 'patches' / name).write_text(out)

    def ao_patch(self, *args, check=None, env=None):
        p = subprocess.run(['python3', str(AO_PATCH), *args], text=True, capture_output=True, check=False, env={**self.env, **(env or {})})
        if check is not None:
            self.assertEqual(p.returncode, check, p.stdout + p.stderr)
        return p

    def spawns(self):
        calls = self.fake / 'calls.jsonl'
        return [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []

    def spawn_calls(self):
        return [c for c in self.spawns() if c[0] == 'spawn']

    def make_app(self, version):
        daemon = self.app / 'Contents/Resources/daemon/ao'
        daemon.parent.mkdir(parents=True, exist_ok=True)
        daemon.write_text(FAKE_DAEMON.replace('@@STAMP@@', f'{version} commit upstream'))
        daemon.chmod(0o755)
        (self.app / 'Contents/Info.plist').write_text(PLIST.format(version=version))
        return daemon

    # ------------------------------------------------------------ tests

    def test_clean_apply_writes_branch_and_lock(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        p = self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        self.assertIn('applied   0001-pi-default.patch', p.stdout)
        tree = self.cache / 'trees' / 'v0.1.0'
        self.assertIn('"pi"', (tree / 'backend/internal/chat/default.go').read_text())
        self.assertEqual(self.git('rev-parse', '--abbrev-ref', 'HEAD', cwd=tree).strip(), 'patched/v0.1.0')
        lock = json.loads((self.kit / 'upstream.lock').read_text())
        self.assertEqual((lock['tag'], lock['patches']), ('v0.1.0', ['0001-pi-default.patch']))
        self.assertEqual(lock['commit'], self.git('rev-parse', 'v0.1.0').strip())
        self.assertEqual(self.spawn_calls(), [])

    def test_patch_applies_cleanly_to_a_newer_release_that_moved_lines(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.write('backend/internal/chat/new.go', 'package chat\n')
        self.write(
            'backend/internal/chat/default.go', '// header\n\npackage chat\n\nconst DefaultHarness = "claude-code"\n\nconst Other = 1\n'
        )
        self.commit_and_tag('v0.2.0')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        p = self.ao_patch('rebase', '--tag', 'v0.2.0', check=0)
        self.assertIn('applied   0001-pi-default.patch', p.stdout)
        self.assertEqual(json.loads((self.kit / 'upstream.lock').read_text())['tag'], 'v0.2.0')

    def test_conflict_spawns_exactly_one_resolver_and_reruns_do_not_add_another(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        self.write('backend/internal/chat/default.go', 'package chat\n\nconst DefaultHarness = "codex"\n\nconst Other = 1\n')
        self.commit_and_tag('v0.2.0')
        first = self.ao_patch('rebase', '--tag', 'v0.2.0', check=1)
        self.assertIn('conflict  0001-pi-default.patch', first.stdout)
        spawned = self.spawn_calls()
        self.assertEqual(len(spawned), 1)
        self.assertEqual(spawned[0][spawned[0].index('--name') + 1], 'ao-patch: resolve v0.2.0')
        self.assertEqual(spawned[0][spawned[0].index('--project') + 1], 'software-factory')
        prompt = (self.fake / 'software-factory-100.prompt').read_text()
        for needle in (
            'git am -3 0001-pi-default.patch',
            'Why: Pi Chat is our default harness.',
            'Drop when: upstream makes',
            'am-0001-pi-default.patch.log',
            'bin/harness ao-patch export --tag v0.2.0',
            'bin/harness ao-patch rebase --tag v0.2.0',
            'Never touch /Applications/Agent Orchestrator.app',
            'open one PR',
        ):
            self.assertIn(needle, prompt)
        log = self.cache / 'logs/v0.2.0/am-0001-pi-default.patch.log'
        self.assertIn('git am -3', log.read_text())
        # The lock still names the last clean release.
        self.assertEqual(json.loads((self.kit / 'upstream.lock').read_text())['tag'], 'v0.1.0')

        second = self.ao_patch('rebase', '--tag', 'v0.2.0', check=1)
        self.assertIn('resolver software-factory-100 owns v0.2.0', second.stdout)
        # Once the resolver stops the git am (or it was aborted), a rerun that conflicts again still reports the same resolver.
        subprocess.run(['git', '-C', str(self.cache / 'trees/v0.2.0'), 'am', '--abort'], capture_output=True, check=True, env=self.env)
        third = self.ao_patch('rebase', '--tag', 'v0.2.0', check=1)
        self.assertIn('already owns v0.2.0', third.stdout)
        # The prompt carries the conflicting hunks and the rule.
        self.assertIn('Conflicting hunks:', prompt)
        self.assertIn('<<<<<<<', prompt)
        self.assertIn('fix the patch, keep the same behaviour, regenerate the patch file', prompt)
        self.assertIn('CLEAN on GitHub, do not merge', prompt)
        self.assertIn('attempt 1 of 2', prompt)
        # The first resolver ends without a fix: the next failure starts attempt 2, once.
        rows = json.loads((self.fake / 'sessions.json').read_text())
        rows[0]['isTerminated'] = True
        (self.fake / 'sessions.json').write_text(json.dumps(rows))
        retry = self.ao_patch('rebase', '--tag', 'v0.2.0', check=1)
        self.assertIn('spawned resolver 2 of 2', retry.stdout)
        self.ao_patch('rebase', '--tag', 'v0.2.0', check=1)
        self.assertEqual(len(self.spawn_calls()), 2)
        # The second ends too: the cap holds, the orchestrator gets one needs-input message and the Mac one notification.
        rows = json.loads((self.fake / 'sessions.json').read_text())
        for row in rows:
            row['isTerminated'] = True
        (self.fake / 'sessions.json').write_text(json.dumps(rows))
        capped = self.ao_patch('rebase', '--tag', 'v0.2.0', check=1, env={'AO_PATCH_ORCHESTRATOR': 'software-factory-5'})
        self.assertIn('ao-patch needs the owner: 2 resolver workers could not fix the patches for v0.2.0', capped.stdout)
        self.ao_patch('rebase', '--tag', 'v0.2.0', check=1, env={'AO_PATCH_ORCHESTRATOR': 'software-factory-5'})
        self.assertEqual(len(self.spawn_calls()), 2)
        sends = [c for c in self.spawns() if c[:1] == ['send']]
        self.assertEqual(len(sends), 1)
        self.assertEqual(sends[0][sends[0].index('--session') + 1], 'software-factory-5')
        self.assertTrue(sends[0][sends[0].index('--message') + 1].startswith('NEEDS INPUT: '))
        self.assertEqual((self.fake / 'notifications.log').read_text().count('needs the owner'), 1)
        # --respawn starts one more past the cap; AO forgetting every session never adds one by itself.
        self.ao_patch('rebase', '--tag', 'v0.2.0', '--respawn', check=1)
        self.assertEqual(len(self.spawn_calls()), 3)
        (self.fake / 'sessions.json').write_text('[]')
        self.ao_patch('rebase', '--tag', 'v0.2.0', check=1)
        self.ao_patch('watch', check=0)
        self.assertEqual(len(self.spawn_calls()), 3)

    def test_resolver_flow_export_then_rerun_is_clean(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.write('backend/internal/chat/default.go', 'package chat\n\nconst DefaultHarness = "codex"\n\nconst Other = 1\n')
        self.commit_and_tag('v0.2.0')
        self.ao_patch('rebase', '--tag', 'v0.2.0', check=1)
        tree = self.cache / 'trees' / 'v0.2.0'
        (tree / 'backend/internal/chat/default.go').write_text('package chat\n\nconst DefaultHarness = "pi"\n\nconst Other = 1\n')
        self.git('add', '-A', cwd=tree)
        subprocess.run(['git', '-C', str(tree), 'am', '--continue'], capture_output=True, check=True, env=self.env)
        self.ao_patch('export', '--tag', 'v0.2.0', check=0)
        refreshed = (self.kit / 'patches/0001-pi-default.patch').read_text()
        self.assertIn('-const DefaultHarness = "codex"', refreshed)
        self.assertIn('Why: Pi Chat is our default harness.', refreshed)
        self.ao_patch('rebase', '--tag', 'v0.2.0', check=0)
        self.assertEqual(json.loads((self.kit / 'upstream.lock').read_text())['tag'], 'v0.2.0')
        self.assertEqual(len(self.spawn_calls()), 1)

    def test_patch_already_upstream_is_reported_droppable(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.make_patch('0002-other-two.patch', 'backend/internal/chat/default.go', 'Other = 1', 'Other = 2', why='w', drop='d')
        self.write('backend/internal/chat/default.go', 'package chat\n\nconst DefaultHarness = "pi"\n\nconst Other = 1\n')
        self.commit_and_tag('v0.2.0')
        status = self.ao_patch('status', '--tag', 'v0.2.0', check=0)
        self.assertIn('0001-pi-default.patch: already upstream: droppable', status.stdout)
        self.assertIn('0002-other-two.patch: applies cleanly', status.stdout)
        self.assertIn('drop when: upstream makes the default configurable', status.stdout)
        p = self.ao_patch('rebase', '--tag', 'v0.2.0', check=0)
        self.assertIn('upstream  0001-pi-default.patch', p.stdout)
        self.assertIn('applied   0002-other-two.patch', p.stdout)
        self.assertEqual(json.loads((self.kit / 'upstream.lock').read_text())['patches'], ['0002-other-two.patch'])
        self.assertEqual(self.spawn_calls(), [])
        # export after the drop leaves only the patch that is still needed.
        self.ao_patch('export', '--tag', 'v0.2.0', check=0)
        self.assertEqual([p.name for p in (self.kit / 'patches').iterdir()], ['0001-other-two.patch'])

    def test_watch_reports_a_droppable_patch_once_and_the_lock_drops_it(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.make_patch('0002-other-two.patch', 'backend/internal/chat/default.go', 'Other = 1', 'Other = 2', why='w', drop='d')
        self.write('backend/internal/chat/default.go', 'package chat\n\nconst DefaultHarness = "pi"\n\nconst Other = 1\n')
        self.commit_and_tag('v0.2.0')
        self.make_app('0.2.0')
        first = self.ao_patch('watch', check=0)
        self.assertIn('v0.2.0 already contains 0001-pi-default.patch', first.stdout)
        self.assertIn('patched build for v0.2.0 is ready, run bin/harness ao-patch install', first.stdout)
        # The 6-hourly pass is current and quiet about it.
        self.assertNotIn('already contains', self.ao_patch('watch', check=0).stdout)
        # The step it names: rebase writes a lock without the dropped patch.
        self.ao_patch('rebase', '--tag', 'v0.2.0', check=0)
        self.assertEqual(json.loads((self.kit / 'upstream.lock').read_text())['patches'], ['0002-other-two.patch'])

    def test_a_failed_build_keeps_the_last_green_build_and_a_reset_keeps_uncommitted_work(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        self.ao_patch('build', '--tag', 'v0.1.0', check=0)
        green = json.loads((self.cache / 'builds/v0.1.0/build.json').read_text())
        self.ao_patch('build', '--tag', 'v0.1.0', check=1, env={'FAKE_GO_TEST_FAIL': '1'})
        self.assertEqual(json.loads((self.cache / 'builds/v0.1.0/build.json').read_text()), green)
        self.assertTrue((self.cache / 'builds/v0.1.0/ao').exists())
        tree = self.cache / 'trees/v0.1.0'
        (tree / 'backend/internal/chat/default.go').write_text('package chat // half-done fix\n')
        p = self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        self.assertIn('saved     uncommitted work', p.stdout)
        refs = self.git('for-each-ref', '--format=%(refname)', 'refs/ao-patch/saved/', cwd=tree).split()
        self.assertEqual(len(refs), 1)
        self.assertIn('half-done fix', self.git('show', f'{refs[0]}:backend/internal/chat/default.go', cwd=tree))

    def test_status_reports_conflicts_and_lock(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        self.write('backend/internal/chat/default.go', 'package chat\n\nconst DefaultHarness = "codex"\n\nconst Other = 1\n')
        self.commit_and_tag('v0.2.0')
        p = self.ao_patch('status', check=0)
        self.assertIn('latest     v0.2.0  (newer than the lock)', p.stdout)
        self.assertIn('lock       v0.1.0', p.stdout)
        self.assertIn('0001-pi-default.patch: conflicts', p.stdout)
        self.assertEqual(self.spawn_calls(), [])

    def test_build_runs_go_test_for_touched_packages_and_hands_off_failures_once(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        failing = self.ao_patch('build', '--tag', 'v0.1.0', check=1, env={'FAKE_GO_TEST_FAIL': '1'})
        self.assertIn('failed    go test', failing.stdout)
        self.assertEqual(len(self.spawn_calls()), 1)
        prompt = (self.fake / 'software-factory-100.prompt').read_text()
        self.assertIn('`go test`', prompt)
        self.assertIn('go-test.log', prompt)
        self.ao_patch('build', '--tag', 'v0.1.0', check=1, env={'FAKE_GO_TEST_FAIL': '1'})
        self.assertEqual(len(self.spawn_calls()), 1)
        ok = self.ao_patch('build', '--tag', 'v0.1.0', check=0)
        self.assertIn('passed    go test -count=1 ./internal/chat', ok.stdout)
        go = (self.fake / 'go.jsonl').read_text()
        self.assertIn('Version=0.1.0', go)
        self.assertIn('-o', go)
        record = json.loads((self.cache / 'builds/v0.1.0/build.json').read_text())
        self.assertTrue(record['ok'])

    def test_frontend_build_installs_the_local_packages_the_typecheck_reads(self):
        # frontend/tsconfig.json maps @aoagents/product-ui to its source; its react imports resolve from its own node_modules.
        self.write(
            'frontend/package.json',
            json.dumps({'dependencies': {'@aoagents/product-ui': 'file:../packages/product-ui', 'react': '^19.0.0'}}),
        )
        self.write('frontend/src/chat.ts', 'export const thought = 1\n')
        self.write('packages/product-ui/package.json', '{}')
        self.write('packages/product-ui/package-lock.json', '{}')
        self.write('package.json', '{}')
        self.write('package-lock.json', '{}')
        self.commit_and_tag('v0.1.1')
        self.make_patch('0001-thought.patch', 'frontend/src/chat.ts', '= 1', '= 2')
        self.ao_patch('rebase', '--tag', 'v0.1.1', check=0)
        p = self.ao_patch('build', '--tag', 'v0.1.1', check=0)
        self.assertIn('passed    npm ci packages/product-ui', p.stdout)
        tree = (self.cache / 'trees/v0.1.1').resolve()
        calls = [json.loads(line) for line in (self.fake / 'npm.jsonl').read_text().splitlines()]
        order = [(Path(c['cwd']).resolve().relative_to(tree).as_posix(), c['args'][:2]) for c in calls]
        self.assertEqual(
            order,
            [
                ('.', ['ci', '--ignore-scripts']),
                ('frontend', ['ci', '--ignore-scripts']),
                ('packages/product-ui', ['ci', '--ignore-scripts']),
                ('frontend', ['run', 'typecheck']),
                ('frontend', ['vitest', 'related']),
            ],
        )
        self.assertTrue((self.cache / 'logs/v0.1.1/npm-ci-packages-product-ui.log').exists())

    def frontend_patch(self):
        self.write('frontend/package.json', '{}')
        self.write('frontend/src/chat.ts', 'export const thought = 1\n')
        self.commit_and_tag('v0.1.1')
        self.make_patch('0001-thought.patch', 'frontend/src/chat.ts', '= 1', '= 2')
        self.ao_patch('rebase', '--tag', 'v0.1.1', check=0)

    def test_vitest_retries_only_the_failed_files_once_before_a_hand_off(self):
        self.frontend_patch()
        p = self.ao_patch('build', '--tag', 'v0.1.1', check=0, env={'FAKE_VITEST': 'flaky'})
        self.assertIn('retried   vitest on 1 failed file(s): passed', p.stdout)
        calls = [json.loads(line)['args'] for line in (self.fake / 'npm.jsonl').read_text().splitlines()]
        self.assertIn(['vitest', 'related', '--run', '--no-file-parallelism', 'src/chat.ts'], calls)
        self.assertIn(['vitest', 'run', '--no-file-parallelism', 'src/slow.test.tsx'], calls)
        self.assertEqual(self.spawn_calls(), [])

    def test_vitest_that_fails_again_hands_off(self):
        self.frontend_patch()
        p = self.ao_patch('build', '--tag', 'v0.1.1', check=1, env={'FAKE_VITEST': 'broken'})
        self.assertIn('failed again', p.stdout)
        self.assertEqual(len(self.spawn_calls()), 1)
        self.assertIn('retry of the failed files', (self.cache / 'logs/v0.1.1/vitest.log').read_text())

    def test_build_hides_the_ao_sessions_own_variables_from_go_test(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        self.ao_patch('build', '--tag', 'v0.1.0', check=0, env={'AO_TMUX_BINARY': '/x/tmux', 'AO_DATA_DIR': '/x'})
        seen = (self.fake / 'go-test-env.txt').read_text().split()
        self.assertNotIn('AO_TMUX_BINARY', seen)
        self.assertNotIn('AO_DATA_DIR', seen)
        self.assertIn('AO_PATCH_KIT', seen)

    def test_watch_without_patches_does_nothing(self):
        p = self.ao_patch('watch', check=0)
        self.assertIn('no patches', p.stdout)
        self.assertEqual(self.spawns(), [])

    def test_watch_rebuilds_for_the_installed_app_and_after_the_app_replaced_the_daemon(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        daemon = self.make_app('0.1.0')
        first = self.ao_patch('watch', check=0)
        self.assertIn('v0.1.0: rebasing', first.stdout)
        self.assertIn('patched build for v0.1.0 is ready, run bin/harness ao-patch install', first.stdout)
        again = self.ao_patch('watch', check=0)
        self.assertIn('v0.1.0: the patched build is current', again.stdout)
        self.assertNotIn('is ready', again.stdout)

        # Pretend install happened, then the app auto-updated to v0.2.0 and put its own daemon back.
        state_path = self.cache / 'state.json'
        state = json.loads(state_path.read_text())
        state['installed'] = {'tag': 'v0.1.0', 'head': 'x', 'sha256': 'patched-build', 'installed': 'then'}
        state_path.write_text(json.dumps(state))
        self.write('backend/internal/chat/other.go', 'package chat\n')
        self.commit_and_tag('v0.2.0')
        daemon = self.make_app('0.2.0')
        self.assertTrue(daemon.exists())
        after = self.ao_patch('watch', check=0)
        self.assertIn('the app replaced the patched daemon', after.stdout)
        self.assertIn('v0.2.0: rebasing', after.stdout)
        self.assertIn('patched build for v0.2.0 is ready, run bin/harness ao-patch install', after.stdout)
        self.assertTrue((self.cache / 'builds/v0.2.0/build.json').exists())
        self.assertIsNone(json.loads(state_path.read_text())['installed'])
        self.assertEqual(self.spawn_calls(), [])

    def test_check_is_local_and_starts_the_watch_only_when_the_app_changed(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.make_app('0.1.0')
        # Point upstream at a path that does not exist: any fetch or ls-remote would fail the pass.
        env = {'AO_PATCH_UPSTREAM': str(self.root / 'nowhere.git')}
        first = self.ao_patch('check', check=0, env=env)
        self.assertIn('the app changed', first.stdout)
        self.assertIn("'version': '0.1.0 commit upstream'", first.stdout)
        self.assertIn('started dev.dartdesk.ao-patch-watch for v0.1.0', first.stdout)
        net = (self.fake / 'net.log').read_text().splitlines()
        self.assertEqual(net, [f'launchctl kickstart gui/{os.getuid()}/dev.dartdesk.ao-patch-watch'])
        self.assertFalse((self.cache / 'src').exists())  # no git fetch, no clone
        # Nothing changed: the 10-minute poll exits at once and starts nothing.
        quiet = self.ao_patch('check', check=0, env=env)
        self.assertEqual(quiet.stdout, '')
        self.assertEqual(len((self.fake / 'net.log').read_text().splitlines()), 1)
        # The app auto-updates: a new daemon file and version start the watch again.
        self.make_app('0.2.0')
        (self.app / 'Contents/Resources/daemon/ao').write_text('#!/bin/sh\necho upstream 0.2.0\n')
        updated = self.ao_patch('check', check=0, env=env)
        self.assertIn("'tag': 'v0.2.0'", updated.stdout)
        self.assertIn('started dev.dartdesk.ao-patch-watch for v0.2.0', updated.stdout)
        self.assertNotIn('gh', (self.fake / 'net.log').read_text())

    def test_check_leaves_an_installed_current_patch_alone(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        daemon = self.make_app('0.1.0')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        self.ao_patch('build', '--tag', 'v0.1.0', check=0)
        import hashlib

        state_path = self.cache / 'state.json'
        state = json.loads(state_path.read_text())
        state['installed'] = {'tag': 'v0.1.0', 'head': 'x', 'sha256': hashlib.sha256(daemon.read_bytes()).hexdigest(), 'installed': 'then'}
        state_path.write_text(json.dumps(state))
        p = self.ao_patch('check', check=0)
        self.assertIn('the patched daemon is installed; nothing to do', p.stdout)
        self.assertFalse((self.fake / 'net.log').exists())

    def test_check_does_not_queue_behind_a_running_pass(self):
        import fcntl

        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.make_app('0.1.0')
        self.cache.mkdir(parents=True, exist_ok=True)
        with open(self.cache / '.lock', 'w') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            p = self.ao_patch('check', check=0)
        self.assertIn('another ao-patch pass is running', p.stdout)

    def test_install_refuses_while_sessions_are_working(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.make_app('0.1.0')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        self.ao_patch('build', '--tag', 'v0.1.0', check=0)
        (self.fake / 'sessions.json').write_text(
            json.dumps([{'id': 'braise-3', 'projectId': 'braise', 'displayName': 'x', 'activity': 'active', 'isTerminated': False}])
        )
        p = self.ao_patch('install', check=2)
        self.assertIn('sessions are working (braise-3)', p.stderr)
        self.assertIn("VERSION = '0.1.0 commit upstream'", (self.app / 'Contents/Resources/daemon/ao').read_text())

    def installable(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        daemon = self.make_app('0.1.0')
        self.ao_patch('rebase', '--tag', 'v0.1.0', check=0)
        self.ao_patch('build', '--tag', 'v0.1.0', check=0)
        (self.fake / 'daemon.pid').write_text('500')
        (self.fake / 'hosts').write_text('601\n602\n603\n')
        return daemon, {'FAKE_AO_EXE': str(daemon)}

    def test_install_swaps_the_daemon_and_kills_it_so_the_app_respawns_it_with_agents_kept(self):
        daemon, env = self.installable()
        p = self.ao_patch('install', check=0, env=env)
        head = json.loads((self.cache / 'builds/v0.1.0/build.json').read_text())['head'][:12]
        self.assertIn(f'0.1.0 commit {head} patched', daemon.read_text())
        self.assertIn('the app respawned the daemon (pid 500 -> 501); 3 of 3 session hosts kept', p.stdout)
        calls = self.spawns()
        self.assertIn(['kill', '-9', '500'], calls)
        # Never the graceful stop or an app quit: both end agents or leave the daemon down.
        self.assertNotIn(['stop', '--timeout', '30s'], calls)
        self.assertFalse(
            any('quit' in line for line in (self.fake / 'notifications.log').read_text().splitlines())
            if (self.fake / 'notifications.log').exists()
            else False
        )
        backup = self.cache / 'backup/0.1.0/ao'
        self.assertIn('commit upstream', backup.read_text())
        state = json.loads((self.cache / 'state.json').read_text())
        self.assertEqual(state['installed']['tag'], 'v0.1.0')

    def test_install_rolls_back_when_the_app_does_not_respawn_the_daemon(self):
        daemon, env = self.installable()
        p = self.ao_patch('install', check=2, env={**env, 'FAKE_NO_RESPAWN': '1'})
        self.assertIn('rolled back to the upstream daemon', p.stderr)
        self.assertIn("VERSION = '0.1.0 commit upstream'", daemon.read_text())
        self.assertIsNone(json.loads((self.cache / 'state.json').read_text())['installed'])

    def test_install_reports_session_hosts_lost_in_the_restart(self):
        _, env = self.installable()
        p = self.ao_patch('install', check=0, env={**env, 'FAKE_KILL_HOSTS': '1'})
        self.assertIn('0 of 3 session hosts kept (lost [601, 602, 603])', p.stdout)

    def test_install_leaves_the_app_alone_when_the_clone_rehearsal_fails_healthz(self):
        daemon, env = self.installable()
        before = daemon.read_text()
        p = self.ao_patch('install', check=2, env={**env, 'FAKE_DAEMON_BROKEN': '1'})
        self.assertIn('the patched daemon exited (3) in the clone', p.stderr)
        self.assertEqual(daemon.read_text(), before)
        self.assertNotIn(['kill', '-9', '500'], self.spawns())

    def test_install_refuses_when_the_app_is_not_running(self):
        _, env = self.installable()
        p = self.ao_patch('install', check=2, env={**env, 'FAKE_NO_APP': '1'})
        self.assertIn('rolled back', p.stderr)
        self.assertIn('the app is not running', p.stderr)

    def test_ready_notice_names_the_install_and_rollback_commands(self):
        self.make_patch('0001-pi-default.patch', 'backend/internal/chat/default.go', '"claude-code"', '"pi"')
        self.make_app('0.1.0')
        p = self.ao_patch('watch', check=0)
        self.assertIn('patched build for v0.1.0 is ready, run bin/harness ao-patch install. Command: ', p.stdout)
        daemon = self.app / 'Contents/Resources/daemon/ao'
        self.assertIn(f"Rollback: cp -p '{self.cache}/backup/0.1.0/ao' '{daemon}' && kill -9 $(pgrep -f '^{daemon} daemon$')", p.stdout)
        self.assertEqual(self.ao_patch('watch', check=0).stdout.count('is ready'), 0)

    def test_install_needs_a_green_build_for_the_installed_tag(self):
        self.make_app('0.1.0')
        p = self.ao_patch('install', '--force', check=2)
        self.assertIn('no green build for the installed app v0.1.0', p.stderr)

    def test_check_plist_watches_the_daemon_and_polls_every_ten_minutes(self):
        out = subprocess.run(
            ['plutil', '-convert', 'json', '-o', '-', str(ROOT / 'launchd' / 'dev.dartdesk.ao-patch-check.plist')],
            capture_output=True,
            check=True,
        )
        plist = json.loads(out.stdout)
        self.assertEqual(plist['ProgramArguments'][2:], ['check'])
        self.assertTrue(plist['ProgramArguments'][0].endswith('/bin/harness'))
        self.assertEqual(plist['ProgramArguments'][1], 'ao-patch')
        self.assertEqual(plist['StartInterval'], 600)
        self.assertEqual(
            plist['WatchPaths'],
            [
                '/Applications/Agent Orchestrator.app/Contents/Resources/daemon/ao',
                '/Applications/Agent Orchestrator.app/Contents/Info.plist',
            ],
        )
        # `ao` lives inside the app bundle; launchd's PATH must reach it for spawn, report and session ls.
        self.assertTrue(plist['EnvironmentVariables']['PATH'].startswith('/Applications/Agent Orchestrator.app/Contents/Resources/daemon:'))
        self.assertNotIn('--auto-install', plist['ProgramArguments'])

    def test_watch_plist_runs_every_six_hours(self):
        out = subprocess.run(
            ['plutil', '-convert', 'json', '-o', '-', str(ROOT / 'launchd' / 'dev.dartdesk.ao-patch-watch.plist')],
            capture_output=True,
            check=True,
        )
        plist = json.loads(out.stdout)
        self.assertEqual(plist['StartInterval'], 6 * 3600)
        self.assertEqual(plist['ProgramArguments'][-1], 'watch')
        self.assertTrue(plist['ProgramArguments'][0].endswith('/bin/harness'))
        self.assertEqual(plist['ProgramArguments'][1], 'ao-patch')

    def test_every_kit_patch_has_why_and_drop_when(self):
        for path in sorted((ROOT / 'ao-patches' / 'patches').glob('*.patch')):
            head = path.read_text().split('\n---\n', 1)[0]
            self.assertRegex(head, r'(?m)^Why: \S', path.name)
            self.assertRegex(head, r'(?m)^Drop-when: \S', path.name)

    def test_ao_merge_leaves_hosted_ci_out_of_its_precondition(self):
        # Owner, 2026-11-13: no part of the workflow depends on GitHub Actions. Without this patch `ao pr merge` refuses every PR with
        # PR_PRECONDITIONS_UNMET while Actions is refused for billing.
        (patch,) = (ROOT / 'ao-patches' / 'patches').glob('*-Merge-a-pinned-head-without-waiting-on-hosted-CI.patch')
        text = patch.read_text()
        self.assertIn('CI:                 domain.CIPassing,', text)
        self.assertIn('TestActionServiceMerge_HostedCIDoesNotBlockAPinnedHead', text)
        self.assertRegex(text.split('\n---\n', 1)[0], r'(?m)^Drop-when: upstream lets a project or AO setting leave CI out')


if __name__ == '__main__':
    unittest.main()
