"""pane/profile_sync.py and pane/setup check --drift: the profiles install on their own (after a merge, at Pane's start, on a heartbeat),
swap only when no run holds them, and drift that does not heal in 15 minutes raises one card. runpane, the clock, the service folders
and git's origin are fakes; the files are a throwaway PANE_DIR."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SETUP = ROOT / 'pane' / 'setup'
SYNC = ROOT / 'pane' / 'profile_sync.py'
sys.path.insert(0, str(ROOT / 'pane'))
import choices as choices_rule
import profile_sync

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
# profile runs from $SF_FAKE_RUNS; any other command prints {"ok":true}
case "$*" in
  "profiles runs"*) cat "$SF_FAKE_RUNS" ;;
  *) echo '{"ok":true}' ;;
esac
"""


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pane_dir = self.root / 'pane'
        self.source = self.root / 'profiles'
        self.skills = self.root / 'agent-skills'
        for folder in (self.pane_dir, self.source, self.skills / 'probe-skill'):
            folder.mkdir(parents=True)
        (self.skills / 'probe-skill' / 'SKILL.md').write_text('---\nname: probe-skill\n---\nv1\n')
        self.profile('1.0.0')
        self.runpane = self.root / 'runpane'
        self.runpane.write_text(FAKE_RUNPANE)
        self.runpane.chmod(0o755)
        self.runs_file = self.root / 'runs.json'
        self.runs([])
        self.env = {
            'PANE_DIR': str(self.pane_dir),
            'SF_RUNPANE': str(self.runpane),
            'SF_FAKE_RUNS': str(self.runs_file),
            'SF_PANE_PROFILES': str(self.source),
            'AGENT_SKILLS_DIR': str(self.skills),
            'SF_PROFILE_SYNC_NOW': '1000000',
        }
        patched = mock.patch.dict(os.environ, self.env)
        patched.start()
        self.addCleanup(patched.stop)

    def profile(self, version):
        (self.source / 'sf-probe.profile.yaml').write_text(PROBE.format(version=version))

    def runs(self, runs):
        self.runs_file.write_text(json.dumps({'ok': True, 'runs': runs}))

    def holding(self):
        self.runs([{'id': 'abcdef12-run', 'profile': 'sf-probe', 'state': 'running'}])

    def installed(self):
        return (self.pane_dir / 'profiles' / 'sf-probe.profile.yaml').read_text()

    def at(self, minutes):
        os.environ['SF_PROFILE_SYNC_NOW'] = str(1000000 + minutes * 60)

    def setup(self, *args):
        return subprocess.run([sys.executable, str(SETUP), *args], capture_output=True, text=True, env=os.environ.copy(), check=False)


class DriftCheck(Fixture):
    def test_drift_names_each_profile_and_skill_that_differs_with_version_and_hash(self):
        done = self.setup('check', '--drift')
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('drift: profile sf-probe: installed not installed, repo 1.0.0 (', done.stdout)
        self.assertIn('drift: skill probe-skill (for sf-probe): installed not installed, repo ', done.stdout)

        self.assertEqual(self.setup('install').returncode, 0)
        done = self.setup('check', '--drift')
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn('match', done.stdout)

        self.profile('2.0.0')
        (self.skills / 'probe-skill' / 'SKILL.md').write_text('v2\n')
        lines = [line for line in self.setup('check', '--drift').stdout.splitlines() if line.startswith('drift:')]
        self.assertEqual(len(lines), 2, lines)
        self.assertRegex(lines[0], r'^drift: profile sf-probe: installed 1\.0\.0 \([0-9a-f]{12}\), repo 2\.0\.0 \([0-9a-f]{12}\)$')
        self.assertRegex(lines[1], r'^drift: skill probe-skill \(for sf-probe\): installed [0-9a-f]{12}, repo [0-9a-f]{12}$')
        shown = json.loads(self.setup('check', '--drift', '--json').stdout)['drift']
        self.assertEqual([(d['kind'], d['name']) for d in shown], [('profile', 'sf-probe'), ('skill', 'probe-skill')])

    def test_a_disabled_profile_is_not_drift(self):
        (self.pane_dir / 'profiles.disabled').mkdir()
        (self.pane_dir / 'profiles.disabled' / 'sf-probe.profile.yaml').write_text('# off\n')
        self.assertEqual(self.setup('check', '--drift').returncode, 0)


class InstallsOnItsOwn(Fixture):
    def test_sync_installs_when_no_run_holds_the_profile(self):
        done = profile_sync.sync(popen=self.fail_popen)
        self.assertEqual(done['installed'], ['sf-probe'])
        self.assertEqual(done['drift'], [])
        self.assertIn('1.0.0', self.installed())
        self.assertEqual(profile_sync.load().get('key'), None)

    def test_a_held_profile_is_skipped_then_installed_when_its_run_goes_idle(self):
        profile_sync.sync(popen=self.fail_popen)
        self.profile('2.0.0')
        self.holding()
        done = profile_sync.sync(popen=self.fail_popen)
        self.assertEqual(done['installed'], [])
        self.assertEqual(done['kept'], [{'profile': 'sf-probe', 'runs': ['abcdef12']}])
        self.assertIn('1.0.0', self.installed())
        self.assertEqual([d['name'] for d in done['drift']], ['sf-probe'])

        # follow: the heartbeat's syncs keep it while the run holds it; the run ends and its agent.idle event installs it.
        def lines():
            yield json.dumps({'kind': 'pr.checks'}) + '\n'  # not a wake event: no sync
            self.runs([{'id': 'abcdef12-run', 'profile': 'sf-probe', 'state': 'ended'}])
            yield json.dumps({'kind': 'agent.idle', 'pane': 'x'}) + '\n'

        stream = mock.Mock(stdout=lines(), wait=mock.Mock(return_value=0))
        out = io.StringIO()
        with mock.patch('sys.stdout', out):
            profile_sync.follow(heartbeat=5, popen=lambda *a, **k: stream, rounds=1)
        shown = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(shown), 2, shown)  # the start's sync, then the idle event's
        self.assertEqual(shown[0]['installed'], [])
        self.assertEqual(shown[1]['installed'], ['sf-probe'])
        self.assertIn('2.0.0', self.installed())

    def test_the_heartbeat_syncs_when_no_event_comes(self):
        profile_sync.sync(popen=self.fail_popen)
        self.profile('2.0.0')
        stream = mock.Mock(stdout=iter(()), wait=mock.Mock(return_value=0))
        with (
            mock.patch.object(profile_sync.queue.Queue, 'get', side_effect=profile_sync.queue.Empty),
            mock.patch('sys.stdout', io.StringIO()),
        ):
            profile_sync.follow(heartbeat=0.01, popen=lambda *a, **k: stream, rounds=1)
        self.assertIn('2.0.0', self.installed())

    def test_follow_watches_idle_and_exited_events_on_its_own_cursor(self):
        command = profile_sync.follow_command()
        self.assertEqual(command[command.index('--kinds') + 1], 'agent.idle,panel.exited')
        self.assertEqual(command[command.index('--as') + 1], 'sf-profile-sync')

    def fail_popen(self, *args, **kwargs):
        raise AssertionError(f'no card was due: {args}')


class OneCardAfterFifteenMinutes(Fixture):
    def setUp(self):
        super().setUp()
        self.posted = []
        profile_sync.sync(popen=self.popen)
        self.profile('2.0.0')
        self.holding()

    def popen(self, command, **kwargs):
        self.posted.append(command)

    def test_one_card_after_fifteen_minutes_and_only_one_for_the_set(self):
        for minutes in (0, 5, 14):
            self.at(minutes)
            self.assertFalse(profile_sync.sync(popen=self.popen)['carded'])
        self.assertEqual(self.posted, [])
        self.at(15)
        done = profile_sync.sync(popen=self.popen)
        self.assertTrue(done['carded'])
        self.assertEqual(len(self.posted), 1)
        self.assertEqual(self.posted[0][-3:], ['card', '--key', done['key']])
        for minutes in (16, 40, 120):
            self.at(minutes)
            self.assertFalse(profile_sync.sync(popen=self.popen)['carded'])
        self.assertEqual(len(self.posted), 1)

        # Another set drifts (a second held profile joins): a new set, a new 15 minutes, a new card.
        other = PROBE.format(version='1.0.0').replace('sf-probe', 'sf-other')
        (self.pane_dir / 'profiles' / 'sf-other.profile.yaml').write_text(other)
        (self.source / 'sf-other.profile.yaml').write_text(other.replace('1.0.0', '2.0.0'))
        self.runs([{'id': 'abcdef12-run', 'profile': p, 'state': 'running'} for p in ('sf-probe', 'sf-other')])
        self.at(121)
        moved = profile_sync.sync(popen=self.popen)
        self.assertNotEqual(moved['key'], done['key'])
        self.assertFalse(moved['carded'])
        self.at(136)
        self.assertTrue(profile_sync.sync(popen=self.popen)['carded'])
        self.assertEqual(len(self.posted), 2)

    def test_drift_that_heals_clears_the_record(self):
        self.at(10)
        profile_sync.sync(popen=self.popen)
        self.runs([])
        self.at(12)
        self.assertEqual(profile_sync.sync(popen=self.popen)['drift'], [])
        self.assertNotIn('key', profile_sync.load())

    def test_the_card_has_three_answers_wait_recommended_while_a_run_holds_it(self):
        self.at(15)
        key = profile_sync.sync(popen=self.popen)['key']
        args = profile_sync.card_args(profile_sync.load())
        choices_rule.check_card_args(args)
        choices = json.loads(args[args.index('--choices') + 1])
        self.assertEqual([c['label'] for c in choices], [profile_sync.SWAP, profile_sync.WAIT, profile_sync.HOLD])
        self.assertEqual([c['label'] for c in choices if c.get('recommended')], [profile_sync.WAIT])
        self.assertIn('run abcdef12 still uses it', args[args.index('--context') + 1])
        self.assertIn('profile sf-probe: installed 1.0.0', args[args.index('--context') + 1])

        with mock.patch('sys.stdout', io.StringIO()):
            self.assertEqual(profile_sync.card(key, ask=lambda a: {'answer': profile_sync.SWAP}), profile_sync.SWAP)
        self.assertIn('2.0.0', self.installed())  # --replace, run or not
        self.assertEqual(profile_sync.load()['answer'], profile_sync.SWAP)

    def test_hold_stops_installs_and_cards_for_that_set(self):
        self.at(15)
        key = profile_sync.sync(popen=self.popen)['key']
        self.assertEqual(profile_sync.card(key, ask=lambda a: {'answer': profile_sync.HOLD}), profile_sync.HOLD)
        self.runs([])  # the run ended: without Hold this would install
        self.at(60)
        done = profile_sync.sync(popen=self.popen)
        self.assertTrue(done.get('held'))
        self.assertIn('1.0.0', self.installed())
        self.assertEqual(len(self.posted), 1)

    def test_a_card_pane_could_not_show_is_asked_again_on_the_next_heartbeat(self):
        import cards

        self.at(0)
        profile_sync.sync(popen=self.popen)
        self.at(15)
        key = profile_sync.sync(popen=self.popen)['key']

        def unavailable(args):
            raise cards.Unavailable('Pane is not running')

        with mock.patch('sys.stdout', io.StringIO()):
            self.assertIsNone(profile_sync.card(key, ask=unavailable))
        self.at(17)
        self.assertTrue(profile_sync.sync(popen=self.popen)['carded'])
        self.assertEqual(len(self.posted), 2)

    def test_the_card_goes_out_as_a_script_outside_any_tab(self):
        os.environ.update(PANE_SESSION_DIR='/s', PANE_PANEL_ID='p1')
        seen = []
        self.at(0)
        profile_sync.sync(popen=self.popen)
        self.at(15)
        profile_sync.sync(popen=lambda command, **kwargs: seen.append(kwargs['env']))
        self.assertNotIn('PANE_SESSION_DIR', seen[0])
        self.assertNotIn('PANE_PANEL_ID', seen[0])
        self.assertEqual(seen[0]['PANE_DIR'], str(self.pane_dir))

    def test_a_card_for_a_set_that_moved_on_is_not_asked(self):
        self.assertIsNone(profile_sync.card('not-the-key', ask=lambda a: self.fail('asked')))


class Services(Fixture):
    def test_the_linux_service_runs_follow_with_pane_and_installs_before_each_start(self):
        units = self.root / 'systemd'
        os.environ.update(SF_PANE_PLATFORM='linux', SF_SYSTEMD_USER_DIR=str(units))
        done = profile_sync.service_install(run=self.fail_run)
        self.assertEqual(len(done['written']), 2)
        service = (units / 'sf-profile-sync.service').read_text()
        self.assertIn('PartOf=pane-remote-daemon.service', service)
        self.assertIn('WantedBy=pane-remote-daemon.service', service)
        self.assertIn(f'Environment=PANE_DIR={self.pane_dir}', service)
        self.assertIn('profile_sync.py follow', service)
        drop_in = (units / 'pane-remote-daemon.service.d' / 'sf-profile-sync.conf').read_text()
        self.assertIn('ExecStartPre=-', drop_in)
        self.assertIn('sync --no-card', drop_in)
        self.assertEqual(profile_sync.service_install(run=self.fail_run)['written'], [])

    def test_the_mac_launch_agent_runs_follow_for_this_pane_dir(self):
        agents = self.root / 'LaunchAgents'
        os.environ.update(SF_PANE_PLATFORM='darwin', SF_PANE_LAUNCH_AGENTS=str(agents))
        self.assertEqual(len(profile_sync.service_install(run=self.fail_run)['written']), 1)
        plist = (agents / 'dev.dartdesk.profile-sync.plist').read_text()
        self.assertIn('<key>RunAtLoad</key><true/>', plist)
        self.assertIn(f'<key>PANE_DIR</key><string>{self.pane_dir}</string>', plist)
        self.assertEqual(profile_sync.service_install(run=self.fail_run)['written'], [])

    def fail_run(self, *args, **kwargs):
        raise AssertionError('a test service folder is never loaded into launchd or systemd')


class Bootstrap(Fixture):
    def setUp(self):
        super().setUp()
        del os.environ['SF_PANE_PROFILES']  # bootstrap installs from the checkout it makes
        origin = self.root / 'origin'
        (origin / 'pane' / 'profiles').mkdir(parents=True)
        for name in ('setup', 'profile_sync.py', 'live.py', 'cards.py', 'choices.py', 'pi_only.py'):
            (origin / 'pane' / name).write_bytes((ROOT / 'pane' / name).read_bytes())
        (origin / 'pane' / 'setup').chmod(0o755)
        (origin / 'pane' / 'profiles' / 'sf-probe.profile.yaml').write_text(PROBE.format(version='1.0.0'))
        for args in (('init', '-q', '-b', 'main'), ('add', '.'), ('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'x')):
            subprocess.run(['git', '-C', str(origin), *args], check=True, capture_output=True)
        self.origin = origin
        os.environ.update(SF_REPO_URL=str(origin), SF_PANE_PLATFORM='linux', SF_SYSTEMD_USER_DIR=str(self.root / 'systemd'))

    def test_bootstrap_clones_installs_and_a_rerun_changes_nothing(self):
        checkout = self.root / 'Workspace' / 'software-factory'
        first = profile_sync.bootstrap(checkout)
        self.assertEqual(first['git'], 'cloned', first)
        self.assertEqual(first['install']['installed'], ['sf-probe'])
        self.assertEqual(len(first['service']['written']), 2)
        self.assertIn(str(checkout / 'pane' / 'profile_sync.py'), (self.root / 'systemd' / 'sf-profile-sync.service').read_text())
        self.assertIn('1.0.0', self.installed())

        again = profile_sync.bootstrap(checkout)
        self.assertEqual(again['git'], 'unchanged')
        self.assertEqual(again['install']['installed'], [])
        self.assertEqual(again['service']['written'], [])

        # main moves: the next bootstrap fast-forwards and installs the new version.
        (self.origin / 'pane' / 'profiles' / 'sf-probe.profile.yaml').write_text(PROBE.format(version='2.0.0'))
        subprocess.run(['git', '-C', str(self.origin), '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qam', 'y'], check=True)
        moved = profile_sync.bootstrap(checkout)
        self.assertEqual((moved['git'], moved['install']['installed']), ('updated', ['sf-probe']))
        self.assertIn('2.0.0', self.installed())

    def test_bootstrap_leaves_a_checkout_on_another_branch(self):
        checkout = self.root / 'sf'
        profile_sync.bootstrap(checkout)
        subprocess.run(['git', '-C', str(checkout), 'checkout', '-qb', 'work'], check=True)
        self.assertIn('is on work, not main', profile_sync.bootstrap(checkout)['error'])


if __name__ == '__main__':
    unittest.main()
