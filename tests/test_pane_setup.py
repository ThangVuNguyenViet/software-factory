"""Pane setup for the factory (sf#287): pane/setup check says what stops this Mac's Pane from running the factory, and pane/setup
install puts our profiles where Pane reads them. The settings, the daemon and the version are read from a throwaway PANE_DIR with
fakes for runpane and the Pane executable; profiles installed, missing and invalid are checked against a real isolated Pane."""

import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parent.parent
SETUP = ROOT / 'pane' / 'setup'
FIXTURES = ROOT / 'tests' / 'fixtures' / 'pane'
TESTED = json.loads((ROOT / 'pane' / 'pane.json').read_text())['tested']
sys.path.insert(0, str(ROOT / 'pane' / 'testing'))
sys.path.insert(0, str(ROOT / 'pane'))
import choices as choices_rule
import pi_only
from isolated_pane import PROFILES, IsolatedPane, pane_installed

AGREED = {'profilesEnabled': True, 'missionControlEnabled': True, 'autopilotEnabled': True}
OURS = sorted(
    re.search(r'^name:\s*(\S+)\s*$', f.read_text(), re.MULTILINE).group(1) for f in (ROOT / 'pane' / 'profiles').glob('*.profile.yaml')
)
VALID = {'ok': True, 'profiles': [{'name': name, 'valid': True, 'errors': []} for name in ['greenfield', *OURS]]}
NAMED_SKILLS = sorted(
    {
        s.strip()
        for f in (ROOT / 'pane' / 'profiles').glob('*.profile.yaml')
        for group in re.findall(r'^\s*skills:\s*\[([^\]]*)\]', f.read_text(), re.MULTILINE)
        for s in group.split(',')
        if s.strip()
    }
)


def daemon_plist(arguments, environment=None):
    entries = ''.join(f'<string>{a}</string>' for a in arguments)
    env = ''.join(f'<key>{k}</key><string>{v}</string>' for k, v in (environment or {}).items())
    env_block = f'<key>EnvironmentVariables</key><dict>{env}</dict>' if environment else ''
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>Label</key><string>x.pane.daemon</string>'
        f'<key>ProgramArguments</key><array>{entries}</array>{env_block}</dict></plist>\n'
    )


class PaneSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pane_dir = self.root / 'pane'
        self.agents = self.root / 'LaunchAgents'
        self.pane_dir.mkdir()
        self.agents.mkdir()
        self.settings(AGREED)
        self.inbox('true')
        self.daemon(['/Applications/Pane.app/Contents/MacOS/Pane', '--daemon-headless', '--pane-dir', str(self.pane_dir)])
        self.listed = VALID
        self.version = TESTED
        self.live_checkout()
        pi = self.root / 'pi'
        pi.mkdir()
        (pi / 'settings.json').write_text(json.dumps({'defaultProvider': 'claude-code', 'defaultModel': 'claude-sonnet-5-5'}))
        self.pi_dir = pi

        self.shims = self.root / 'sf-bin'  # the Pi-only runpane shim first on PATH, as pane/setup install leaves it (sf#415)
        self.shims.mkdir()
        (self.shims / 'runpane').write_text(pi_only.shim_script())
        (self.shims / 'runpane').chmod(0o755)

    def live_checkout(self):
        """Merged is live (sf#411): a checkout of main at origin/main, its keeper loaded (a fake launchctl) and passed just now."""
        origin = self.root / 'origin'
        origin.mkdir()
        git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@t']
        subprocess.run([*git, '-C', str(origin), 'init', '-q', '-b', 'main'], check=True)
        subprocess.run([*git, '-C', str(origin), 'commit', '-q', '--allow-empty', '-m', 'x'], check=True)
        self.checkout = self.root / 'software-factory'
        subprocess.run(['git', 'clone', '-q', str(origin), str(self.checkout)], check=True, capture_output=True)
        (self.checkout / 'plans/reports/loop/keeper').mkdir(parents=True)
        at = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        (self.checkout / 'plans/reports/loop/keeper/last.json').write_text(json.dumps({'at': at}))

    def settings(self, config):
        (self.pane_dir / 'config.json').write_text(json.dumps(config))

    def inbox(self, value):
        with sqlite3.connect(self.pane_dir / 'sessions.db') as db:
            db.execute(
                'create table if not exists user_preferences (id integer primary key, key text not null unique, value text not null)'
            )
            db.execute('delete from user_preferences')
            if value is not None:
                db.execute('insert into user_preferences (key, value) values (?, ?)', ('sidebar_attention_inbox', value))

    def daemon(self, arguments, environment=None, name='x.pane.daemon.plist'):
        for old in self.agents.glob('*.plist'):
            old.unlink()
        if arguments:
            (self.agents / name).write_text(daemon_plist(arguments, environment))

    def check(self, *args, listed_exit=0, env=None):
        env = {
            **os.environ,
            'SF_PANE_PLATFORM': 'darwin',
            'PI_CODING_AGENT_DIR': str(self.pi_dir),
            'PANE_DIR': str(self.pane_dir),
            'SF_RUNPANE': str(FIXTURES / 'runpane'),
            'SF_FAKE_RUNPANE_OUT': json.dumps(self.listed),
            'SF_FAKE_RUNPANE_EXIT': str(listed_exit),
            'SF_PANE_APP': str(FIXTURES / 'pane-app'),
            'SF_FAKE_PANE_VERSION': self.version,
            'SF_PANE_LAUNCH_AGENTS': str(self.agents),
            'SF_CHECKOUT': str(self.checkout),
            'SF_LAUNCHCTL': str(FIXTURES / 'systemctl-active'),
            'SF_SYSTEMCTL': str(FIXTURES / 'systemctl-active'),
            'PATH': f'{self.shims}{os.pathsep}{os.environ.get("PATH", "")}',
            **(env or {}),
        }
        return subprocess.run([str(SETUP), 'check', *args], capture_output=True, text=True, env=env, timeout=120, check=False)

    def test_the_agreed_setup_passes(self):
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('can run the factory', done.stdout)
        self.assertNotIn('note:', done.stdout)

    def test_each_setting_the_owner_agreed_is_checked_and_named_with_where_to_change_it(self):
        self.settings({'autopilotEnabled': False})
        self.inbox(None)
        done = self.check()
        self.assertEqual(done.returncode, 1, done.stdout)
        for line in (
            '- Profiles is off: turn it on in Pane, Settings > Advanced > Experimental > Profiles',
            '- Mission Control is off: turn it on in Pane, Settings > Advanced > Experimental > Mission Control',
            '- Autopilot is off: turn it on in Pane, Settings > Advanced > Experimental > Autopilot',
            '- the attention inbox is off: turn it on in Pane, Settings > Advanced > Experimental > Attention inbox',
        ):
            self.assertIn(line, done.stdout)

    def test_autopilot_never_set_counts_as_off(self):
        self.settings({'profilesEnabled': True, 'missionControlEnabled': True})
        done = self.check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('- Autopilot is off', done.stdout)

    def test_the_headless_daemon_must_serve_this_pane_dir(self):
        self.daemon(None)
        done = self.check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(f'- no headless daemon is installed for {self.pane_dir}', done.stdout)
        self.assertIn(f'runpane install daemon --pane-dir {self.pane_dir}', done.stdout)

        # runpane install daemon's default, ~/.pane_remote, is another workspace: its daemon would run none of this Pane's work.
        self.daemon(['/Applications/Pane.app/Contents/MacOS/Pane', '--daemon-headless', '--pane-dir', str(self.root / 'pane_remote')])
        done = self.check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(f'serves {self.root / "pane_remote"}', done.stdout)

        self.daemon(['/Applications/Pane.app/Contents/MacOS/Pane', '--daemon-headless'], {'PANE_DIR': str(self.pane_dir)})
        self.assertEqual(self.check().returncode, 0)

    def test_a_launch_agent_that_is_not_the_daemon_does_not_count(self):
        self.daemon(['/Applications/Pane.app/Contents/MacOS/Pane', '--pane-dir', str(self.pane_dir)])
        self.assertIn('no headless daemon is installed', self.check().stdout)

    def test_on_linux_the_systemd_user_service_is_the_headless_daemon(self):
        # The brother's VM: Pane's own pane-remote-daemon unit runs <PANE_DIR>/remote-daemon/start.sh, which exports PANE_DIR and
        # execs Pane with --daemon-headless; the check used to look only for a macOS LaunchAgent and failed there.
        self.daemon(None)
        units = self.root / 'systemd'
        (units / 'pane-remote-daemon.service.d').mkdir(parents=True)
        start = self.pane_dir / 'remote-daemon' / 'start.sh'
        start.parent.mkdir()
        start.write_text(
            f"#!/usr/bin/env sh\nset -eu\nexport PANE_DIR='{self.pane_dir}'\n"
            'exec /bin/sh -lc \'exec "$pane_executable" --ozone-platform=headless --daemon-headless --pane-dir "$PANE_DIR"\'\n'
        )
        unit = units / 'pane-remote-daemon.service'
        unit.write_text(f'[Unit]\nDescription=Pane Remote Daemon\n\n[Service]\nType=simple\nExecStart="{start}"\nRestart=on-failure\n')
        (units / 'pane-remote-daemon.service.d' / 'override.conf').write_text('[Service]\nEnvironment=ELECTRON_DISABLE_SANDBOX=1\n')
        linux = {'SF_PANE_PLATFORM': 'linux', 'SF_SYSTEMD_USER_DIR': str(units)}
        done = self.check(env=linux)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

        # A unit for another PANE_DIR does not count, and says which it serves.
        unit.write_text(f'[Service]\nEnvironment="PANE_DIR={self.root / "other"}"\nExecStart=/usr/bin/pane --daemon-headless\n')
        done = self.check(env=linux)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(f'pane-remote-daemon.service serves {self.root / "other"}', done.stdout)

        # A service that does not start the headless daemon does not count.
        unit.write_text('[Service]\nExecStart=/usr/bin/cloudflared tunnel run\n')
        self.assertIn(f'- no headless daemon is installed for {self.pane_dir}', self.check(env=linux).stdout)

    def test_a_path_whose_runpane_is_not_the_pi_only_shim_is_a_note(self):
        """sf#415: an orchestrator whose runpane is Pane's own can start a non-Pi worker; the check says where the shim goes."""
        plain = self.root / 'plain'
        plain.mkdir()
        (plain / 'runpane').write_text('#!/bin/sh\n')
        (plain / 'runpane').chmod(0o755)
        done = self.check('--json', env={'PATH': f'{plain}{os.pathsep}/usr/bin{os.pathsep}/bin'})
        notes = json.loads(done.stdout)['notes']
        self.assertTrue(any(f'the runpane on PATH ({plain / "runpane"}) is not the Pi-only shim' in n for n in notes), notes)
        self.assertTrue(any(str(self.pane_dir / 'sf-bin') in n for n in notes), notes)
        self.assertNotIn('Pi-only', json.dumps(json.loads(self.check('--json').stdout)), 'the shim first on PATH: no note')

    def test_another_pane_version_is_a_note_never_a_block(self):
        self.version = '9.9.9'
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn(f'note: Pane 9.9.9 runs here; the profiles were tested on {TESTED}', done.stdout)

    def test_unreachable_pane_fails_the_start_check(self):
        self.listed = {'ok': False, 'error': {'code': 'ENOENT', 'message': 'Could not connect to Pane daemon at /tmp/x.sock (ENOENT).'}}
        done = self.check('--start', '--json', listed_exit=1)
        self.assertEqual(done.returncode, 1, done.stdout)
        problems = json.loads(done.stdout)['problems']
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(f'Pane is not reachable for {self.pane_dir} (Could not connect to Pane daemon', problems[0])

    def test_the_start_check_reads_only_what_a_run_needs(self):
        self.settings({})
        self.inbox(None)
        self.daemon(None)
        done = self.check('--start', '--json')
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(json.loads(done.stdout), {'problems': [], 'notes': []})

    def test_a_missing_or_invalid_profile_fails_the_start_check(self):
        self.listed = {'ok': True, 'profiles': [{'name': 'greenfield', 'valid': True, 'errors': []}]}
        self.assertIn('profile sf-ticket is not installed in Pane: run pane/setup install', self.check('--start').stdout)
        self.listed = {
            'ok': True,
            'profiles': [
                {'name': 'sf-ticket', 'valid': False, 'errors': [{'code': 'SKILL_MISSING', 'message': 'review is not installed.'}]}
            ],
        }
        done = self.check('--start')
        self.assertEqual(done.returncode, 1)
        self.assertIn('- profile sf-ticket is invalid in Pane: review is not installed.', done.stdout)


@unittest.skipUnless(pane_installed(), 'needs the Pane app (set SF_PANE_APP)')
class InstallInIsolatedPane(unittest.TestCase):
    """The check and install against a real headless Pane with its own PANE_DIR: none of the owner's Pane data is touched."""

    def setUp(self):
        self.pane = IsolatedPane()
        self.addCleanup(self.pane.close)
        self.pane.start()
        # The person's agent skills folder (Matt Pocock's skills), as stand-ins, so the test reads nothing from this Mac's home.
        skills = tempfile.TemporaryDirectory()
        self.addCleanup(skills.cleanup)
        self.agent_skills = Path(skills.name)
        for skill in NAMED_SKILLS:
            (self.agent_skills / skill).mkdir()
            (self.agent_skills / skill / 'SKILL.md').write_text(f'---\nname: {skill}\ndescription: stand-in\n---\n')

    def setup(self, *args):
        env = {**self.pane.env(), 'SF_RUNPANE': self.pane.runpane_bin(), 'AGENT_SKILLS_DIR': str(self.agent_skills)}
        return subprocess.run([str(SETUP), *args], capture_output=True, text=True, env=env, timeout=180, check=False)

    def test_install_puts_every_profile_in_pane_and_the_start_check_passes(self):
        done = self.setup('check', '--start')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('- profile sf-ticket is not installed in Pane: run pane/setup install', done.stdout)

        installed = self.setup('install')
        self.assertEqual(installed.returncode, 0, installed.stderr)
        for source in PROFILES.glob('*.profile.yaml'):
            self.assertEqual((self.pane.pane_dir / 'profiles' / source.name).read_bytes(), source.read_bytes())
        # Repo skills (including symlinked skills/ui-research -> ../procedures/ui-research and skills/to-spec) and agent skills are copied.
        self.assertIn('installed skill ui-research for sf-research from', installed.stdout)
        self.assertIn('installed skill to-spec for sf-matt-pocock from', installed.stdout)
        self.assertEqual(
            (self.pane.pane_dir / 'profiles' / 'skills' / 'to-spec' / 'SKILL.md').read_bytes(),
            (ROOT / 'skills' / 'to-spec' / 'SKILL.md').read_bytes(),
        )
        for skill in (
            'ui-research',
            'to-spec',
            'research-and-product-design',
            'tech-deep-dive',
            'deep-dive',
            'competitor-profiling',
            'mdxcn',
            'prototype',
            'impeccable',
            'design-os-designer',
            'visual-critique',
            'deslop',
        ):
            self.assertTrue((self.pane.pane_dir / 'profiles' / 'skills' / skill / 'SKILL.md').is_file(), skill)
        done = self.setup('check', '--start')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        for name in ('sf-research', 'sf-matt-pocock', 'sf-matt-ticket'):
            shown = self.pane.runpane('profiles', 'show', name)['profile']
            self.assertTrue(shown['valid'], shown['errors'])
        matt = self.pane.runpane('profiles', 'show', 'sf-matt-pocock')['profile']
        self.assertEqual(matt['version'], '0.9.1')
        matt_steps = [step['id'] for step in matt['profile']['flow']['steps']]
        for step_id in ('spec-page', 'decide-spec', 'route-spec', 'approve-spec'):
            self.assertIn(step_id, matt_steps)
        research = self.pane.runpane('profiles', 'show', 'sf-research')['profile']
        self.assertEqual(research['version'], '0.2.2')
        research_steps = [step['id'] for step in research['profile']['flow']['steps']]
        for step_id in ('research-page', 'decide-research', 'route-research', 'decide', 'handoff'):
            self.assertIn(step_id, research_steps)

    def test_a_profile_the_person_disabled_stays_out(self):
        self.pane.pane_dir.joinpath('profiles.disabled').mkdir(exist_ok=True)
        (self.pane.pane_dir / 'profiles.disabled' / 'sf-ticket.profile.yaml').write_text('# disabled by the person\n')
        installed = self.setup('install', '--replace')
        self.assertIn('sf-ticket: disabled in', installed.stdout)
        self.assertFalse((self.pane.pane_dir / 'profiles' / 'sf-ticket.profile.yaml').exists())
        done = self.setup('check', '--start')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_an_invalid_installed_profile_fails_and_install_swaps_it_only_when_told(self):
        broken = (PROFILES / 'sf-ticket.profile.yaml').read_text().replace('skills: [principled-review, review]', 'skills: [no-such-skill]')
        self.pane.pane_dir.joinpath('profiles').mkdir(exist_ok=True)
        (self.pane.pane_dir / 'profiles' / 'sf-ticket.profile.yaml').write_text(broken)
        done = self.setup('check', '--start')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('- profile sf-ticket is invalid in Pane:', done.stdout)

        # No run holds it, so the changed file is installed (sf#297); the held case is in InstallKeepsActiveRuns.
        kept = self.setup('install')
        self.assertIn('installed sf-ticket into', kept.stdout)
        done = self.setup('check', '--start')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


@unittest.skipUnless(pane_installed(), 'needs the Pane app (set SF_PANE_APP)')
class InstallKeepsActiveRuns(unittest.TestCase):
    """sf#297: Pane does not pin a run to the profile version it started on, so an install that differs waits for the runs using it."""

    V1 = """format: pane-profile/1
name: sf-pin-probe
version: 1.0.0
title: Pin probe
description: A run waits on one card.
flow:
  start: hold
  hold:
    ask: Hold this run
    choices: { Done: end }
"""

    def setUp(self):
        self.pane = IsolatedPane()
        self.addCleanup(self.pane.close)
        self.pane.start()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name)
        (self.source / 'sf-pin-probe.profile.yaml').write_text(self.V1)
        self.repo = self.pane.fixture_repo('pin')

    def install(self, *args):
        env = {**self.pane.env(), 'SF_RUNPANE': self.pane.runpane_bin(), 'SF_PANE_PROFILES': str(self.source)}
        return subprocess.run([str(SETUP), 'install', *args], capture_output=True, text=True, env=env, timeout=180, check=False)

    def installed(self):
        return (self.pane.pane_dir / 'profiles' / 'sf-pin-probe.profile.yaml').read_text()

    def test_a_changed_profile_waits_for_its_active_run_and_installs_after(self):
        self.assertIn('installed sf-pin-probe', self.install().stdout)
        run = self.pane.runpane('profiles', 'launch', 'sf-pin-probe', '--prompt', 'x', '--repo', self.repo, '--yes')['run']
        self.pane.waiting_on(run['id'], 'hold')
        (self.source / 'sf-pin-probe.profile.yaml').write_text(self.V1.replace('1.0.0', '2.0.0'))

        kept = self.install()
        self.assertIn('sf-pin-probe: the installed file differs and was left as it is', kept.stdout)
        self.assertIn(f'run {run["id"][:8]} is still using it', kept.stdout)
        self.assertIn('1.0.0', self.installed())
        self.assertEqual(self.pane.run(run['id'])['profileVersion'], '1.0.0')

        self.pane.answer(self.pane.waiting_on(run['id'], 'hold'), choice='Done')
        self.pane.wait(run['id'], lambda r: r['state'] == 'ended', what='the run to end')
        self.assertIn('installed sf-pin-probe', self.install().stdout)
        self.assertIn('2.0.0', self.installed())

    def test_replace_swaps_it_even_with_a_run_active(self):
        self.install()
        run = self.pane.runpane('profiles', 'launch', 'sf-pin-probe', '--prompt', 'x', '--repo', self.repo, '--yes')['run']
        self.pane.waiting_on(run['id'], 'hold')
        (self.source / 'sf-pin-probe.profile.yaml').write_text(self.V1.replace('1.0.0', '2.0.0'))
        self.assertIn('installed sf-pin-probe', self.install('--replace').stdout)
        self.assertIn('2.0.0', self.installed())


BLOCKER_SENTENCE = (
    'When you report needs you, put the exact blocker and what you need decided in --summary, in one or two sentences the owner can '
    'answer from a card, for example \\"Blocked: fast-checks fail on X; retry, or skip it?\\". A bare \\"needs you\\" is not a report.'
)


class NeedsYouCardsSayWhatIsBlocked(unittest.TestCase):
    """A needs-you card's title is a static ask, so its body (the worker's --summary) must carry the blocker (software-factory fix-needs-you-summary)."""

    def profiles(self):
        return sorted((ROOT / 'pane' / 'profiles').glob('*.profile.yaml'))

    def test_every_needs_you_goal_asks_for_the_blocker(self):
        checked = 0
        for f in self.profiles():
            lines = f.read_text().split('\n')
            for i, line in enumerate(lines):
                if 'goal:' not in line:
                    continue
                if any('outcomes' in x and 'needs you' in x for x in lines[i : i + 3]):
                    checked += 1
                    self.assertIn(BLOCKER_SENTENCE, line, f'{f.name}: the goal on line {i + 1} lacks the blocker sentence')
        self.assertGreaterEqual(checked, 4)

    def test_every_needs_you_sample_is_a_specific_blocker(self):
        checked = 0
        for f in self.profiles():
            lines = f.read_text().split('\n')
            for i, line in enumerate(lines):
                if line.strip() != 'needs you:':
                    continue
                for sample in lines[i + 1 :]:
                    if not sample.strip().startswith('- '):
                        break
                    text = sample.strip()[2:].strip('"')
                    checked += 1
                    self.assertGreaterEqual(len(text.split()), 5, f'{f.name}: sample {text!r} is too short')
                    self.assertNotEqual(text.lower(), 'needs you', f'{f.name}: bare outcome name as a sample')
        self.assertGreaterEqual(checked, 8)

    def test_every_pi_model_names_its_provider(self):
        """pi refuses a bare model name as ambiguous across providers (pi/claude-sonnet-5-5); every profile names the provider."""
        for f in self.profiles():
            for model in re.findall(r'^\s+runs:\s*(\S+)', f.read_text(), re.MULTILINE):
                if model.startswith('pi/'):
                    self.assertRegex(model, r'^pi/[\w-]+/[\w.-]+$', f'{f.name}: {model} must be pi/<provider>/<model>')

    def test_the_fallback_asks_name_where_the_unavailable_reason_is(self):
        asks = {('sf-matt-ticket', 'decision'), ('sf-matt-pocock', 'approve-spec'), ('sf-research', 'decide')}
        seen = set()
        for f in self.profiles():
            name = re.search(r'^name:\s*(\S+)', f.read_text(), re.MULTILINE).group(1)
            for step, chunk in self.steps(f).items():
                if (name, step) in asks:
                    seen.add((name, step))
                    self.assertIn('notify.err', chunk, f'{name}.{step}')
        self.assertEqual(seen, asks)

    def test_generic_ask_titles_name_the_blocked_thing(self):
        for f in self.profiles():
            text = f.read_text()
            for old in (
                'Unblock the implementer',
                'Unblock the builder',
                "Answer the planner's question",
                "Answer the researcher's question",
            ):
                self.assertNotIn(old, text, f.name)

    # Asks the owner answers by typing content, not by choosing a path. Everything else must be buttons, the first one recommended.
    TYPED: ClassVar[dict] = {
        ('sf-improve-architecture', 'answer'): "the owner types the answer to the architect's question",
        ('sf-matt-pocock', 'answer-planner'): "the owner types the answer to the planner's question",
        ('sf-research', 'answer-research'): "the owner types the answer to the researcher's question",
        ('sf-research', 'answer-sota-first'): "the owner types the answer to the researcher's question",
        ('sf-research', 'answer-sota-after-ui'): "the owner types the answer to the researcher's question",
        ('sf-ticket', 'changes'): 'the owner types what should change in the next round',
        ('sf-matt-ticket', 'answer'): "the owner types the answer to the implementer's blocker",
    }

    def steps(self, f):
        """{step id: its text} for the flow section, block or one-line style."""
        text = f.read_text().split('\nsamples:')[0]
        text = text.split('\nflow:', 1)[1]
        chunks = re.split(r'^  (?=[\w-]+:)', text, flags=re.MULTILINE)[1:]
        return {c.split(':', 1)[0]: c for c in chunks}

    def choices(self, chunk):
        found = re.search(r'choices:\s*\{(.*?)\}', chunk, re.DOTALL)
        if not found:
            return None
        return [(a.strip('"'), b) for a, b in re.findall(r'\s*("[^"]*"|[^,{}:]+?)\s*:\s*([\w-]+)', found.group(1))]

    def test_every_ask_is_three_to_five_buttons_with_the_recommended_path_first(self):
        for f in self.profiles():
            name = re.search(r'^name:\s*(\S+)', f.read_text(), re.MULTILINE).group(1)
            steps = self.steps(f)
            for step, chunk in steps.items():
                if 'ask:' not in chunk or 'agent:' in chunk or 'run:' in chunk:
                    continue
                if (name, step) in self.TYPED:
                    self.assertIsNone(self.choices(chunk), f'{name}.{step} is allowlisted as typed but has choices')
                    continue
                picks = self.choices(chunk)
                self.assertTrue(picks, f'{name}.{step} is an ask without choices: make it buttons or allowlist it with a reason')
                for label, target in picks:
                    self.assertTrue(target == 'end' or target in steps, f'{name}.{step}: choice {label!r} goes to unknown {target}')
                # Pane tags an ask's first choice recommended: the answer rule (pane/choices.py) holds there too, plain suggestions.
                self.assertTrue(3 <= len(picks) <= 5, f'{name}.{step}: an ask offers 3 to 5 answers, not {len(picks)}')
                shaped = [{'label': label, 'recommended': k == 0} for k, (label, _) in enumerate(picks)]
                self.assertEqual(choices_rule.problems(shaped, f'{name}.{step}'), [])
                self.assertNotEqual(picks[0][1], 'end', f'{name}.{step}: the first (recommended) choice must not be end')
        for name, why in self.TYPED.items():
            self.assertTrue(why)

    def test_every_outcome_a_goal_reports_exists(self):
        checked = 0
        for f in self.profiles():
            for step, chunk in self.steps(f).items():
                outs = re.search(r'outcomes:\s*\{(.*?)\}', chunk, re.DOTALL)
                goal = re.search(r'goal:\s*"(.*)"', chunk)
                if not (outs and goal):
                    continue
                names = {a.strip() for a in re.findall(r'([^,{}:]+?)\s*:\s*[\w-]+', outs.group(1))}
                for said in re.findall(
                    r'(?:^|\. |then |you )[Rr]eport(?:ing)? ([A-Za-z][A-Za-z -]*?)(?= with| in| instead| only| when|[.,;"]|$)',
                    goal.group(1),
                ):
                    checked += 1
                    self.assertIn(said, names, f'{f.name} {step}: the goal reports {said!r}, which is not among {sorted(names)}')
        self.assertGreaterEqual(checked, 6)


if __name__ == '__main__':
    unittest.main()
