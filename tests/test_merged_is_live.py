"""Merged is live (sf#411): the software-factory checkout follows origin/main whatever merged it, the profiles install from it, and
the queue keeper that does both is loaded and passing.

- a keeper pass fast-forwards a checkout that is behind origin/main, then installs the profiles (idle-only, pane/profile_sync.py sync);
- bootstrap on a fresh machine installs and loads the keeper service (a LaunchAgent on macOS, a systemd user unit on Linux);
- pane/setup check exits 1 when the keeper is not loaded, its last pass is older than 15 minutes, or the checkout is behind.

git runs for real against a throwaway origin; runpane, launchctl and systemctl are fakes; nothing reaches the network."""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SETUP = ROOT / 'pane' / 'setup'
sys.path.insert(0, str(ROOT / 'pane'))
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import keeper
import live
import profile_sync
from test_queue_keeper import FakeWorld

PROBE = """format: pane-profile/1
name: sf-probe
version: {version}
title: Probe
description: A run waits on one card.
skills: [probe-skill]
flow:
  start: hold
  hold:
    ask: Hold this run
    choices: {{ Done: end }}
"""
FAKE_RUNPANE = """#!/bin/sh
case "$*" in
  "profiles runs"*) echo '{"ok":true,"runs":[]}' ;;
  *) echo '{"ok":true}' ;;
esac
"""
# One fake for launchctl and systemctl: it keeps whether the keeper is loaded in $SF_FAKE_CTL_STATE and logs every call.
FAKE_CTL = """#!/bin/sh
echo "$*" >> "$SF_FAKE_CTL_LOG"
case "$*" in
  "print "*|"--user is-active "*)
    if [ -f "$SF_FAKE_CTL_STATE" ]; then echo active; exit 0; fi
    echo inactive; exit 3 ;;
  "bootstrap "*|"--user enable --now "*|"--user restart "*) touch "$SF_FAKE_CTL_STATE" ;;
  "bootout "*|"--user stop "*) rm -f "$SF_FAKE_CTL_STATE" ;;
esac
exit 0
"""
GIT = ['git', '-c', 'user.name=t', '-c', 'user.email=t@t']


def git(folder, *args):
    return subprocess.run([*GIT, '-C', str(folder), *args], check=True, capture_output=True, text=True).stdout.strip()


class Fixture(unittest.TestCase):
    """An origin with the files a checkout needs to install, a clone of it, a throwaway PANE_DIR and fake service managers."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pane_dir = self.root / 'pane'
        self.skills = self.root / 'agent-skills'
        (self.skills / 'probe-skill').mkdir(parents=True)
        (self.skills / 'probe-skill' / 'SKILL.md').write_text('---\nname: probe-skill\n---\n')
        self.origin = self.root / 'origin'
        (self.origin / 'pane' / 'profiles').mkdir(parents=True)
        for name in ('setup', 'profile_sync.py', 'live.py', 'cards.py', 'choices.py'):
            (self.origin / 'pane' / name).write_bytes((ROOT / 'pane' / name).read_bytes())
        (self.origin / 'pane' / 'setup').chmod(0o755)
        self.publish('1.0.0')
        self.runpane = self.fake('runpane', FAKE_RUNPANE)
        self.ctl = self.fake('ctl', FAKE_CTL)
        self.ctl_log = self.root / 'ctl.log'
        self.ctl_log.touch()
        self.env = {
            'PANE_DIR': str(self.pane_dir),
            'SF_RUNPANE': str(self.runpane),
            'AGENT_SKILLS_DIR': str(self.skills),
            'SF_REPO_URL': str(self.origin),
            'SF_PANE_PLATFORM': 'linux',
            'SF_SYSTEMD_USER_DIR': str(self.root / 'systemd'),
            'SF_PANE_LAUNCH_AGENTS': str(self.root / 'LaunchAgents'),
            'SF_SYSTEMCTL': str(self.ctl),
            'SF_LAUNCHCTL': str(self.ctl),
            'SF_FAKE_CTL_LOG': str(self.ctl_log),
            'SF_FAKE_CTL_STATE': str(self.root / 'ctl.loaded'),
        }
        patched = mock.patch.dict(os.environ, self.env)
        patched.start()
        self.addCleanup(patched.stop)
        os.environ.pop('SF_PANE_PROFILES', None)  # install reads the checkout's own profiles

    def fake(self, name, text):
        path = self.root / name
        path.write_text(text)
        path.chmod(0o755)
        return path

    def publish(self, version):
        """A merge on origin/main, however it was made (gh pr merge, the web, a push)."""
        (self.origin / 'pane' / 'profiles' / 'sf-probe.profile.yaml').write_text(PROBE.format(version=version))
        if not (self.origin / '.git').exists():
            git(self.origin, 'init', '-q', '-b', 'main')
        git(self.origin, 'add', '.')
        git(self.origin, 'commit', '-qm', f'probe {version}')
        return git(self.origin, 'rev-parse', 'HEAD')

    def clone(self):
        checkout = self.root / 'Workspace' / 'software-factory'
        subprocess.run(['git', 'clone', '-q', '--branch', 'main', str(self.origin), str(checkout)], check=True, capture_output=True)
        return checkout

    def installed(self):
        return (self.pane_dir / 'profiles' / 'sf-probe.profile.yaml').read_text()

    def last_pass(self, checkout, minutes_ago):
        out = checkout / 'plans' / 'reports' / 'loop' / 'keeper'
        out.mkdir(parents=True, exist_ok=True)
        at = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - minutes_ago * 60))
        (out / 'last.json').write_text(json.dumps({'at': at}))

    def calls(self):
        return self.ctl_log.read_text().splitlines()


class AKeeperPassMakesMergedLive(Fixture):
    def test_a_checkout_behind_origin_main_is_fast_forwarded_and_installed_in_one_pass(self):
        checkout = self.clone()
        self.assertEqual(live.catch_up(checkout)['moved'], False)
        head = self.publish('2.0.0')  # merged with plain `gh pr merge`: no after_merge.py ran

        with tempfile.TemporaryDirectory() as out:
            report, status = keeper.once(
                world=FakeWorld(), sources={}, config={}, out=Path(out), live=lambda: keeper.keep_live(root=checkout)
            )
        self.assertEqual(status, 0, report['checkout'])
        self.assertEqual(git(checkout, 'rev-parse', 'HEAD'), head)
        self.assertEqual(report['checkout']['moved'], True)
        self.assertEqual(report['checkout']['behind'], 1)
        self.assertEqual(report['checkout']['install']['installed'], ['sf-probe'])
        self.assertIn('version: 2.0.0', self.installed())

    def test_a_checkout_at_origin_main_is_left_and_still_installs(self):
        checkout = self.clone()
        done = keeper.keep_live(root=checkout)
        self.assertEqual((done['moved'], done['behind']), (False, 0))
        self.assertIn('version: 1.0.0', self.installed())

    def test_a_checkout_on_another_branch_is_never_moved_or_installed_from(self):
        checkout = self.clone()
        git(checkout, 'checkout', '-qb', 'work')
        self.publish('2.0.0')
        done = keeper.keep_live(root=checkout)
        self.assertIn('is on work, not main', done['skipped'])
        self.assertFalse((self.pane_dir / 'profiles' / 'sf-probe.profile.yaml').exists())

    def test_a_checkout_that_cannot_fast_forward_fails_the_pass(self):
        checkout = self.clone()
        (checkout / 'local.txt').write_text('x')
        git(checkout, 'add', '.')
        git(checkout, 'commit', '-qm', 'local work on main')
        self.publish('2.0.0')
        with tempfile.TemporaryDirectory() as out:
            report, status = keeper.once(
                world=FakeWorld(), sources={}, config={}, out=Path(out), live=lambda: keeper.keep_live(root=checkout)
            )
        self.assertEqual(status, 1)
        self.assertIn('could not be brought to origin/main', report['checkout']['error'])

    def test_watch_ends_after_a_pass_that_moved_the_checkout_so_its_service_restarts_it_on_the_new_code(self):
        passes = []

        def once(**kwargs):
            passes.append(kwargs)
            return {'started': [], 'breaches': [], 'checkout': {'moved': len(passes) == 2, 'to': 'abc123'}}, 0

        with tempfile.TemporaryDirectory() as out, mock.patch('sys.stdout', io.StringIO()):
            status = keeper.watch(out=Path(out), next_event=lambda *a, **k: None, once=once, until=5)
        self.assertEqual((status, len(passes)), (0, 2))


class BootstrapLoadsTheKeeper(Fixture):
    def test_a_fresh_linux_machine_bootstraps_to_a_loaded_keeper_and_a_rerun_changes_nothing(self):
        checkout = self.root / 'Workspace' / 'software-factory'
        self.assertIn(f'the queue keeper ({live.KEEPER_UNIT}) is not loaded', ' '.join(live.keeper_problems(checkout)))

        done = profile_sync.bootstrap(checkout)
        self.assertEqual(done['git'], 'cloned', done)
        unit = (self.root / 'systemd' / live.KEEPER_UNIT).read_text()
        self.assertIn(f'{checkout / "loop" / "scripts" / "keeper.py"} watch', unit)
        self.assertIn(f'Environment=PANE_DIR={self.pane_dir}', unit)
        self.assertIn('Restart=always', unit)
        self.assertIn('WantedBy=default.target', unit)
        self.assertTrue(done['keeper']['loaded'], done)
        self.assertIn(f'--user enable --now {live.KEEPER_UNIT}', self.calls())
        self.assertTrue(live.keeper_loaded())

        before = len(self.calls())
        again = profile_sync.bootstrap(checkout)
        self.assertEqual(again['keeper']['written'], [])
        self.assertEqual([c for c in self.calls()[before:] if 'is-active' not in c], [])

    def test_bootstrap_loads_a_keeper_whose_unit_is_written_but_not_running(self):
        checkout = self.root / 'Workspace' / 'software-factory'
        profile_sync.bootstrap(checkout)
        (self.root / 'ctl.loaded').unlink()
        self.assertFalse(live.keeper_loaded())
        self.assertTrue(profile_sync.bootstrap(checkout)['keeper']['loaded'])
        self.assertTrue(live.keeper_loaded())

    def test_a_fresh_mac_bootstraps_to_a_loaded_launch_agent(self):
        os.environ['SF_PANE_PLATFORM'] = 'darwin'
        checkout = self.root / 'Workspace' / 'software-factory'
        done = profile_sync.bootstrap(checkout)
        plist = (self.root / 'LaunchAgents' / f'{live.KEEPER_LABEL}.plist').read_text()
        self.assertIn(f'<string>{checkout / "loop" / "scripts" / "keeper.py"}</string>', plist)
        self.assertIn(f'<key>PANE_DIR</key><string>{self.pane_dir}</string>', plist)
        self.assertIn('<key>KeepAlive</key><true/>', plist)
        self.assertTrue(done['keeper']['loaded'])
        uid = os.getuid()
        self.assertIn(f'bootstrap gui/{uid} {self.root / "LaunchAgents" / (live.KEEPER_LABEL + ".plist")}', self.calls())
        self.assertTrue(live.keeper_loaded())

    def test_the_repo_launch_agent_is_the_one_bootstrap_writes_for_the_owners_mac(self):
        home = Path('/Users/vietthangvunguyen')
        written = live.launch_agent(home / 'Workspace' / 'software-factory', home=home, pane=home / '.pane')
        self.assertEqual(written, (ROOT / 'launchd' / f'{live.KEEPER_LABEL}.plist').read_text())

    def test_a_test_service_folder_is_never_loaded_into_the_real_service_manager(self):
        os.environ.pop('SF_SYSTEMCTL')
        ran = []
        live.keeper_service_install(self.clone(), run=lambda *a, **k: ran.append(a))
        self.assertEqual(ran, [])

    def test_pane_setup_bootstrap_runs_the_bootstrap(self):
        checkout = self.root / 'sf'
        done = subprocess.run(
            [sys.executable, str(SETUP), 'bootstrap', '--dir', str(checkout)], capture_output=True, text=True, check=False
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        shown = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(shown['git'], 'cloned')
        self.assertTrue(shown['keeper']['loaded'])
        self.assertIn('version: 1.0.0', self.installed())


class CheckSaysWhenMergedIsNotLive(Fixture):
    def setUp(self):
        super().setUp()
        self.checkout = self.root / 'Workspace' / 'software-factory'
        profile_sync.bootstrap(self.checkout)
        self.last_pass(self.checkout, minutes_ago=3)

    def test_a_loaded_keeper_with_a_recent_pass_and_a_checkout_at_main_passes(self):
        self.assertEqual(live.problems(self.checkout), [])

    def test_an_unloaded_keeper_fails(self):
        (self.root / 'ctl.loaded').unlink()
        found = live.problems(self.checkout)
        self.assertEqual(len(found), 1, found)
        self.assertIn(f'the queue keeper ({live.KEEPER_UNIT}) is not loaded', found[0])
        self.assertIn('pane/setup bootstrap', found[0])

    def test_a_last_pass_older_than_fifteen_minutes_fails(self):
        self.last_pass(self.checkout, minutes_ago=16)
        found = live.problems(self.checkout)
        self.assertEqual(len(found), 1, found)
        self.assertRegex(found[0], r"the queue keeper's last pass was 16 min ago")

    def test_a_keeper_that_never_passed_fails(self):
        (self.checkout / 'plans' / 'reports' / 'loop' / 'keeper' / 'last.json').unlink()
        self.assertIn('the queue keeper has never finished a pass', ' '.join(live.problems(self.checkout)))

    def test_a_checkout_behind_origin_main_fails(self):
        self.publish('2.0.0')
        self.publish('3.0.0')
        found = live.problems(self.checkout)
        self.assertEqual(len(found), 1, found)
        self.assertIn(f'{self.checkout} is 2 commits behind origin/main', found[0])

    def test_a_checkout_off_main_fails(self):
        git(self.checkout, 'checkout', '-qb', 'work')
        self.assertIn(f'{self.checkout} is on work, not main', ' '.join(live.problems(self.checkout)))

    def test_no_checkout_fails(self):
        self.assertIn('no software-factory checkout at', ' '.join(live.problems(self.root / 'nowhere')))

    def test_the_full_pane_setup_check_exits_1_when_the_keeper_is_not_loaded(self):
        (self.root / 'ctl.loaded').unlink()
        env = {**os.environ, 'SF_CHECKOUT': str(self.checkout)}
        done = subprocess.run([str(SETUP), 'check', '--json'], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertTrue(any('the queue keeper' in p for p in json.loads(done.stdout)['problems']), done.stdout)


if __name__ == '__main__':
    unittest.main()
