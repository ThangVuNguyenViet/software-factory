"""#596: bin/sf-install makes a machine match what software-factory expects; the tick fixes drift on every machine, doctor shows it.
Real files in a temp HOME and a temp git clone; fake `orca` and `ssh` on PATH (the pattern of tests/test_dispatch_*)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_tracer import Dispatch  # noqa: E402

FAKE_ORCA = r'''#!/usr/bin/env python3
import json, os, sys
log = os.environ['FAKE_LOG']
open(log, 'a').write(json.dumps(sys.argv[1:]) + '\n')
if sys.argv[1:3] == ['project', 'setups']:
    print(open(os.environ['FAKE_SETUPS']).read())
if sys.argv[1:3] == ['automations', 'list']:
    made = [json.loads(l) for l in open(log) if '"automations", "create"' in l]
    gone = [json.loads(l)[-1] for l in open(log) if '"automations", "remove"' in l]
    have = [{'id': 'old-sync', 'name': 'GOD needs-you sync'}] if os.environ.get('FAKE_OLD_SYNC') else []
    have += [{'id': f'a{i}', 'name': m[m.index('--name') + 1]} for i, m in enumerate(made)]
    print(json.dumps({'result': {'automations': [a for a in have if a['id'] not in gone]}}))
'''


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.sf = self.home / 'Workspace' / 'software-factory'
        (self.sf / 'hooks' / 'pi').mkdir(parents=True)
        (self.sf / 'hooks' / 'claude').mkdir(parents=True)
        (self.sf / 'hooks' / 'pi' / 'sync-main-on-start.ts').write_text('//')
        (self.sf / 'hooks' / 'pi' / 'x.test.mjs').write_text('//')
        (self.sf / 'hooks' / 'claude' / 'git-guardrail').write_text('#!/bin/sh\n')
        (self.sf / 'dispatcher.yaml').write_text('repos:\n  - acme/app   # a comment\n  - acme/gone\nmachines:\n  local: {}\n')
        self.repo = self.home / 'Workspace' / 'app'
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        (self.home / 'AGENTS.md').write_text('x')
        (self.home / '.agents' / 'skills').mkdir(parents=True)
        (self.home / '.claude').mkdir()
        (self.home / '.claude' / 'settings.json').write_text('{"hooks": {"PreToolUse": []}}')
        self.bin = self.home / 'bin'
        self.bin.mkdir()
        (self.bin / 'orca').write_text(FAKE_ORCA)
        (self.bin / 'orca').chmod(0o755)
        self.log = self.home / 'orca.log'
        self.setups = self.home / 'setups.json'
        self.setups.write_text(json.dumps({'result': {'setups': [{'id': 's1', 'path': str(self.repo), 'worktreeBasePath': '/elsewhere'}]}}))

    def run_install(self, *args):
        env = {**{k: v for k, v in os.environ.items() if k not in ('GOD_HOME', 'GOD_STATE_DIR')}, 'HOME': str(self.home), 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'SOFTWARE_FACTORY': str(self.sf),
               'FAKE_LOG': str(self.log), 'FAKE_SETUPS': str(self.setups), 'CLAUDE_SETTINGS': str(self.home / '.claude' / 'settings.json')}
        return subprocess.run([sys.executable, str(ROOT / 'bin' / 'sf-install'), *args], capture_output=True, text=True, env=env, check=False)

    def test_check_reports_every_drift_and_changes_nothing(self):
        done = self.run_install('--check')
        self.assertEqual(done.returncode, 1)
        for want in ('pi extension sync-main-on-start.ts: missing', 'claude git-guardrail hook', 'app hooks/pre-push: missing',
                     'app /worktrees/ in .git/info/exclude', 'app Orca worktree base: is /elsewhere', 'gone: not checked out'):
            self.assertIn(want, done.stdout)
        self.assertFalse((self.home / '.pi').exists())
        self.assertFalse((self.repo / '.git' / 'hooks' / 'pre-push').exists())
        self.assertNotIn('setup-update', self.log.read_text())

    def test_it_fixes_what_it_can_and_names_what_it_cannot(self):
        done = self.run_install()
        self.assertEqual(done.returncode, 1)                  # acme/gone is not checked out; the SDLC block is the sdlc-sync PR's
        self.assertIn('fixed: pi extension sync-main-on-start.ts', done.stdout)
        link = self.home / '.pi' / 'agent' / 'extensions' / 'sync-main-on-start.ts'
        self.assertEqual(os.readlink(link), str(self.sf / 'hooks' / 'pi' / 'sync-main-on-start.ts'))
        self.assertFalse((self.home / '.pi' / 'agent' / 'extensions' / 'x.test.mjs').exists())
        hooks = json.loads((self.home / '.claude' / 'settings.json').read_text())['hooks']['PreToolUse']
        self.assertEqual(hooks[0]['hooks'][0]['command'], str(self.sf / 'hooks' / 'claude' / 'git-guardrail'))
        hook = self.repo / '.git' / 'hooks' / 'pre-push'
        self.assertIn('software-factory pre-push', hook.read_text())
        self.assertTrue(os.access(hook, os.X_OK))
        self.assertIn('/worktrees/\n', (self.repo / '.git' / 'info' / 'exclude').read_text())
        self.assertIn(['project', 'setup-update', '--setup', 's1', '--worktree-base-path', str(self.repo / 'worktrees')],
                      [json.loads(l) for l in self.log.read_text().splitlines()])
        self.assertIn('drift: gone: not checked out', done.stdout)

    def test_every_clone_marks_agent_commits(self):
        """#662: a one-line prepare-commit-msg runs software-factory's hooks/prepare-commit-msg, which marks an agent session's commits."""
        self.assertIn('app hooks/prepare-commit-msg: missing', self.run_install('--check').stdout)
        self.run_install()
        hook = self.repo / '.git' / 'hooks' / 'prepare-commit-msg'
        self.assertIn('software-factory prepare-commit-msg', hook.read_text())
        self.assertIn('hooks/prepare-commit-msg', hook.read_text())
        self.assertTrue(os.access(hook, os.X_OK))
        self.assertNotIn('prepare-commit-msg', self.run_install('--check').stdout)

    def test_a_clone_whose_hooks_live_elsewhere_is_named(self):
        """Critic, PR #669: with core.hooksPath set git never runs .git/hooks, so the commit mark cannot be installed there."""
        subprocess.run(['git', '-C', str(self.repo), 'config', 'core.hooksPath', 'scripts/hooks'], check=True)
        self.assertIn('app hooks/prepare-commit-msg: core.hooksPath is scripts/hooks', self.run_install('--check').stdout)
        self.run_install()
        self.assertFalse((self.repo / '.git' / 'hooks' / 'prepare-commit-msg').exists())

    def test_a_second_run_changes_nothing_and_a_repointed_link_is_repaired(self):
        self.run_install()
        self.setups.write_text(json.dumps({'result': {'setups': [{'id': 's1', 'path': str(self.repo), 'worktreeBasePath': str(self.repo / 'worktrees')}]}}))
        link = self.home / '.pi' / 'agent' / 'extensions' / 'sync-main-on-start.ts'
        self.assertNotIn('fixed', self.run_install().stdout)
        link.unlink()
        link.symlink_to('/old/software-factory-main/hooks/pi/sync-main-on-start.ts')
        done = self.run_install('--check')
        self.assertIn('pi extension sync-main-on-start.ts: links to /old/', done.stdout)
        self.assertIn('fixed: pi extension', self.run_install().stdout)

    def test_review_packages_are_installed_and_a_stale_grill_css_is_named(self):
        """Coordinator, 5 Dec 2026: shiki colours the review diffs, and review/grill.css is a copy of grill-with-ui's."""
        review = self.sf / 'review'
        review.mkdir()
        (review / 'package.json').write_text('{"dependencies": {"shiki": "4.6.0"}}')
        (review / 'pnpm-lock.yaml').write_text('')
        (self.bin / 'pnpm').write_text('#!/bin/sh\nmkdir -p node_modules/shiki && echo {} > node_modules/shiki/package.json\n')
        (self.bin / 'pnpm').chmod(0o755)
        (review / 'grill.css').write_text(':root{}')
        grill = self.home / '.agents' / 'skills' / 'grill-with-ui'
        grill.mkdir()
        (grill / 'grill.css').write_text(':root{--bg:x}')
        self.assertIn('review/node_modules: missing shiki', self.run_install('--check').stdout)
        done = self.run_install()
        self.assertIn('fixed: review/node_modules', done.stdout)
        self.assertTrue((review / 'node_modules' / 'shiki' / 'package.json').exists())
        self.assertIn('drift: review/grill.css: differs from', done.stdout)
        (grill / 'grill.css').write_text(':root{}')
        self.assertNotIn('grill.css', self.run_install('--check').stdout)

    def test_pi_subagent_models_are_pinned_and_other_settings_kept(self):
        settings = self.home / '.pi' / 'agent' / 'settings.json'
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({'theme': 'dark', 'subagents': {'agentOverrides': {'scout': {'model': 'x', 'thinking': 'low'}}}}))
        self.assertIn('pi subagent models: reviewer not pinned', self.run_install('--check').stdout)
        self.assertIn('fixed: pi subagent models', self.run_install().stdout)
        got = json.loads(settings.read_text())
        self.assertEqual(got['theme'], 'dark')
        self.assertEqual(got['subagents']['agentOverrides']['scout'], {'model': 'x', 'thinking': 'low'})   # research is agy now: left alone
        self.assertEqual(got['subagents']['agentOverrides']['reviewer']['model'], 'anthropic/claude-opus-5-5')
        self.assertNotIn('pi subagent', self.run_install('--check').stdout)

    def pi_agent(self) -> Path:
        (self.sf / 'pi').mkdir(exist_ok=True)
        (self.sf / 'pi' / 'one-provider').write_bytes((ROOT / 'pi' / 'one-provider').read_bytes())
        return self.home / '.pi' / 'agent'

    def test_pi_names_claude_models_one_way_and_keeps_the_proxy_and_every_model(self):
        """Owner, 9 Dec 2026: anthropic/ and claude-code/ (and cliproxy/) were the same proxy under three names. my-pc's files that day."""
        agent = self.pi_agent()
        agent.mkdir(parents=True, exist_ok=True)
        proxy = {'baseUrl': 'http://127.0.0.1:8317', 'apiKey': 'k'}
        opus, only_alias = {'id': 'claude-opus-5-5', 'reasoning': True}, {'id': 'claude-fable-9', 'provider': 'claude-code', 'api': 'x'}
        (agent / 'models.json').write_text(json.dumps({'providers': {
            'cliproxy': {**proxy, 'api': 'anthropic-messages', 'models': [opus]},
            'claude-code': {**proxy, 'api': 'anthropic-messages', 'models': [opus, only_alias]},
            'openai': {'baseUrl': 'http://o'}}}))
        (agent / 'models-store.json').write_text(json.dumps({'anthropic': {'models': [opus]}}))
        (agent / 'settings.json').write_text(json.dumps({
            'defaultProvider': 'cliproxy', 'packages': ['npm:pi-memory', 'https://github.com/earendil-works/pi-claude-code'],
            'compaction': {'modelOverrides': {'claude-code/claude-opus-5-5': {'reserveTokens': 1}}},
            'subagents': {'agentOverrides': {'reviewer': {'model': 'anthropic/claude-opus-5-5'}, 'scout': {'model': 'claude-code/claude-haiku-5-5'}}}}))
        (agent / 'auth.json').write_text(json.dumps({'claude-code': {'type': 'api_key'}, 'anthropic': {'type': 'oauth'}, 'openai': {'type': 'oauth'}}))
        (agent / 'bin').mkdir()
        (agent / 'bin' / 'pi-claude-code-alias.py').write_text('#')
        # the Mac, 9 Dec 14:00: a /multilogin account sent its own OAuth token to the proxy, which answered 401 Invalid API key
        (agent / 'multiprovider-auth.json').write_text(json.dumps({'version': 1, 'providers': {'anthropic': {
            'includeUpstream': False, 'accounts': [{'label': 'justinvu', 'enabled': True, 'credential': {'type': 'oauth'}}]},
            'openai': {'includeUpstream': True, 'accounts': []}}}))
        self.assertIn('pi providers: models.json: claude-code, cliproxy folded into anthropic', self.run_install('--check').stdout)
        self.run_install()
        models = json.loads((agent / 'models.json').read_text())['providers']
        self.assertEqual(sorted(models), ['anthropic', 'openai'])
        self.assertEqual((models['anthropic']['baseUrl'], models['anthropic']['apiKey']), ('http://127.0.0.1:8317', 'k'))
        self.assertEqual(models['anthropic']['models'], [{'id': 'claude-fable-9'}])     # Pi's own catalog has opus already
        settings = json.loads((agent / 'settings.json').read_text())
        self.assertEqual(settings['defaultProvider'], 'anthropic')
        self.assertNotIn('https://github.com/earendil-works/pi-claude-code', settings['packages'])
        self.assertEqual(settings['compaction']['modelOverrides'], {'anthropic/claude-opus-5-5': {'reserveTokens': 1}})
        self.assertEqual(settings['subagents']['agentOverrides']['scout']['model'], 'anthropic/claude-haiku-5-5')
        self.assertEqual(json.loads((agent / 'auth.json').read_text()), {'openai': {'type': 'oauth'}})
        self.assertFalse((agent / 'bin' / 'pi-claude-code-alias.py').exists())
        self.assertEqual(list(json.loads((agent / 'multiprovider-auth.json').read_text())['providers']), ['openai'])   # the proxy is the only Claude multilogin
        self.assertTrue(list(agent.glob('models.json.bak-*-one-anthropic')))
        self.assertNotIn('pi providers', self.run_install('--check').stdout)

    def test_an_anthropic_provider_with_its_own_endpoint_keeps_it(self):
        agent = self.pi_agent()
        agent.mkdir(parents=True, exist_ok=True)
        (agent / 'models.json').write_text(json.dumps({'providers': {'anthropic': {'baseUrl': 'http://mine', 'apiKey': 'a'},
                                                                      'claude-code': {'baseUrl': 'http://other', 'apiKey': 'b'}}}))
        self.run_install()
        self.assertEqual(json.loads((agent / 'models.json').read_text())['providers'], {'anthropic': {'baseUrl': 'http://mine', 'apiKey': 'a'}})

    def test_the_critics_reviewer_tool_is_added_to_pis_packages_and_other_packages_kept(self):
        # sf#755: npm:pi-subagents was missing from the Mac's packages, so a worker had no subagent tool for its critic
        settings = self.home / '.pi' / 'agent' / 'settings.json'
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({'packages': ['npm:pi-memory', {'source': 'git:github.com/x/y'}], 'theme': 'dark'}))
        self.assertIn("pi reviewer tool: the critic's reviewer tool (pi-subagents) is not installed in Pi", self.run_install('--check').stdout)
        self.assertIn('fixed: pi reviewer tool', self.run_install().stdout)
        got = json.loads(settings.read_text())
        self.assertEqual((got['packages'], got['theme']), (['npm:pi-memory', {'source': 'git:github.com/x/y'}, 'npm:pi-subagents'], 'dark'))
        self.assertNotIn('pi reviewer tool', self.run_install('--check').stdout)
        settings.write_text(json.dumps({'packages': [{'source': 'npm:pi-subagents@0.9.1'}]}))
        self.assertNotIn('pi reviewer tool', self.run_install('--check').stdout)

    def test_the_dream_automation_is_made_once_on_the_mac_with_its_precheck(self):
        god = self.home / '.orca' / 'bots' / 'god'
        god.mkdir(parents=True)        # brother-vm keeps GOD's state folder too, but not its chat: no automations there (6 Dec 2026)
        self.assertNotIn('orca automation', self.run_install('--check').stdout)
        (god / '.pi' / 'extensions').mkdir(parents=True)
        (god / '.pi' / 'extensions' / 'god-router.ts').write_text('')
        self.assertIn('orca automation GOD dream: missing', self.run_install('--check').stdout)
        self.assertIn('fixed: orca automation GOD dream', self.run_install().stdout)
        made = [json.loads(l) for l in self.log.read_text().splitlines() if '"automations", "create"' in l]
        self.assertEqual(len(made), 1)        # owner, 6 Dec 2026: the Needs-you sync is no automation any more (a watch in GOD's router)
        cmd = made[0]
        self.assertEqual((cmd[cmd.index('--trigger') + 1], cmd[cmd.index('--time') + 1], cmd[cmd.index('--provider') + 1]), ('daily', '03:00', 'pi'))
        self.assertTrue(cmd[cmd.index('--precheck') + 1].endswith('dream --pending'))
        self.assertIn('claude-sonnet-5-5', ' '.join(cmd))
        self.assertNotIn('GOD dream', self.run_install('--check').stdout)

    def test_the_retired_needs_you_automation_is_removed_and_never_made_again(self):
        god = self.home / '.orca' / 'bots' / 'god'
        (god / '.pi' / 'extensions').mkdir(parents=True)
        (god / '.pi' / 'extensions' / 'god-router.ts').write_text('watchNeedsYou')
        os.environ['FAKE_OLD_SYNC'] = '1'
        try:
            self.assertIn('orca automation GOD needs-you sync: retired', self.run_install('--check').stdout)
            self.run_install()
            removed = [json.loads(l) for l in self.log.read_text().splitlines() if '"automations", "remove"' in l]
            self.assertEqual(removed, [['automations', 'remove', '--id', 'old-sync']])
            self.assertNotIn('needs-you sync', self.run_install('--check').stdout)
            self.assertFalse(any('needs-you sync' in l for l in self.log.read_text().splitlines() if '"create"' in l))
        finally:
            del os.environ['FAKE_OLD_SYNC']

    def test_a_router_without_the_watch_is_reported(self):
        god = self.home / '.orca' / 'bots' / 'god'
        (god / '.pi' / 'extensions').mkdir(parents=True)
        (god / '.pi' / 'extensions' / 'god-router.ts').write_text('old router')
        self.assertIn("GOD's router extension: has no Needs-you watch", self.run_install('--check').stdout)

    def test_gods_home_matching_the_repo_is_checked_where_gods_chat_lives(self):
        from dispatcher import install
        god = self.home / '.orca' / 'bots' / 'god'
        (god / '.pi' / 'extensions').mkdir(parents=True)
        sf = self.home / 'sf'
        (sf / 'god' / 'router').mkdir(parents=True)
        (sf / 'god' / 'router' / 'core.mjs').write_text('new')
        (god / '.pi' / 'extensions' / 'god-router.ts').write_text('')
        (god / '.pi' / 'router').mkdir()
        (god / '.pi' / 'router' / 'core.mjs').write_text('old')
        old = os.environ.get('GOD_HOME')
        os.environ['GOD_HOME'] = str(god)
        self.addCleanup(lambda: os.environ.pop('GOD_HOME') if old is None else os.environ.__setitem__('GOD_HOME', old))
        got = install.god_items(sf)
        self.assertEqual(len(got), 1)
        self.assertIn('.pi/router/core.mjs', got[0][1])
        (god / '.pi' / 'router' / 'core.mjs').write_text('new')
        self.assertEqual(install.god_items(sf), [])

    def test_a_repo_without_a_setup_script_is_drift(self):
        # #615: every repo runs scripts/orca-setup.sh (env files, Pi trust, installs) in each new worktree
        self.assertIn('app orca.yaml scripts.setup: missing', self.run_install('--check').stdout)
        (self.repo / 'orca.yaml').write_text('# x\nscripts:\n  # comment\n  setup: |\n    bash scripts/orca-setup.sh\n')
        self.assertNotIn('scripts.setup', self.run_install('--check').stdout)
        (self.repo / 'orca.yaml').write_text('scripts:\n  archive: rm -rf x\n')
        self.assertIn('app orca.yaml scripts.setup: missing', self.run_install('--check').stdout)

    def test_an_orca_setup_command_that_overrides_orca_yaml_is_drift(self):
        self.setups.write_text(json.dumps({'result': {'setups': [{'id': 's1', 'path': str(self.repo), 'worktreeBasePath': str(self.repo / 'worktrees'),
                                                                 'hookSettings': {'commandSourcePolicy': 'local-only', 'scripts': {'setup': 'pnpm install'}}}]}}))
        self.assertIn('app Orca setup command: Orca runs its own "pnpm install" instead of orca.yaml', self.run_install('--check').stdout)

    def test_a_clone_whose_own_config_carries_the_test_author_gets_the_owners_back(self):
        """sf#768: a test run inside a hook wrote user.name t, user.email t@t into the shared checkout's config; 197 commits carried it."""
        git = lambda *a: subprocess.run(['git', '-C', str(self.repo), *a], capture_output=True, text=True, check=False).stdout.strip()
        git('config', 'user.name', 't')
        git('config', 'user.email', 't@t')
        self.assertIn('app git author: the clone\'s own config sets t <t@t>', self.run_install('--check').stdout)
        self.assertEqual(git('config', '--local', 'user.email'), 't@t')
        self.run_install()
        self.assertEqual(git('config', '--local', 'user.name'), '')
        self.assertEqual(git('config', '--local', 'user.email'), '')
        self.assertNotIn('git author', self.run_install('--check').stdout)

    def test_a_clone_with_an_author_of_its_own_is_left_alone(self):
        subprocess.run(['git', '-C', str(self.repo), 'config', 'user.email', 'me@example.com'], check=True)
        self.run_install()
        self.assertNotIn('git author', self.run_install('--check').stdout)
        done = subprocess.run(['git', '-C', str(self.repo), 'config', '--local', 'user.email'], capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.strip(), 'me@example.com')

    def test_a_pre_push_hook_of_the_clones_own_is_left_alone(self):
        hook = self.repo / '.git' / 'hooks' / 'pre-push'
        hook.write_text('#!/bin/sh\necho mine\n')
        done = self.run_install()
        self.assertIn('the clone has a pre-push hook of its own', done.stdout)
        self.assertIn('echo mine', hook.read_text())

    def test_gods_worker_tools_are_installed_on_a_machine_without_gods_chat_and_local_files_are_kept(self):
        """#697 (carehub#1216 q1 A): brother-vm had no ~/.orca/bots/god/bin, so the critic did not start on #1165's first head."""
        worker = self.sf / 'god' / 'worker'
        (worker / 'lib').mkdir(parents=True)
        (worker / 'templates').mkdir()
        (worker / 'review-gate.mjs').write_text('gate v2')
        (worker / 'spawn-gate.sh').write_text('#!/bin/sh\nexit 0\n')
        (worker / 'spawn-gate.sh').chmod(0o755)
        (worker / 'lib' / 'manifest.mjs').write_text('lib')
        (worker / 'templates' / 'reviewer-spec.md').write_text('spec')
        god = self.home / '.orca' / 'bots' / 'god'
        (god / 'bin').mkdir(parents=True)                       # GOD's state folder, no chat: brother-vm
        (god / 'bin' / 'review-gate.mjs').write_text('gate v1')
        (god / 'bin' / 'mine.sh').write_text('local only')
        check = self.run_install('--check')
        self.assertIn("drift: GOD's worker tools: differ from god/worker: bin/lib/manifest.mjs, bin/review-gate.mjs, bin/spawn-gate.sh, "
                      'templates/reviewer-spec.md', check.stdout)
        self.assertEqual((god / 'bin' / 'review-gate.mjs').read_text(), 'gate v1')
        self.assertIn("fixed: GOD's worker tools", self.run_install().stdout)
        self.assertEqual((god / 'bin' / 'review-gate.mjs').read_text(), 'gate v2')
        self.assertEqual((god / 'bin' / 'lib' / 'manifest.mjs').read_text(), 'lib')
        self.assertEqual((god / 'templates' / 'reviewer-spec.md').read_text(), 'spec')
        self.assertTrue(os.access(god / 'bin' / 'spawn-gate.sh', os.X_OK))
        self.assertEqual((god / 'bin' / 'mine.sh').read_text(), 'local only')
        self.assertNotIn('worker tools', self.run_install('--check').stdout)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'a systemd user timer')
    def test_one_install_puts_the_sweeps_timer_and_gods_worker_tools_on_a_machine_together(self):
        """Joint (sf#790 with #697): brother-vm gets the sweep's timer (ADR 0035 item 7) and the gate GOD's queue runs (god/worker) from
        the same sf-install, each fixed without undoing the other."""
        worker = self.sf / 'god' / 'worker'
        worker.mkdir(parents=True)
        (worker / 'spawn-gate.sh').write_text('#!/bin/sh\nexit 0\n')
        god = self.home / '.orca' / 'bots' / 'god'
        (god / 'bin').mkdir(parents=True)
        enabled = self.home / 'timer-enabled'
        (self.bin / 'systemctl').write_text(f'#!/bin/sh\ncase "$*" in *is-enabled*) [ -e {enabled} ]; exit $? ;; *enable*) touch {enabled} ;; esac\n')
        (self.bin / 'systemctl').chmod(0o755)
        check = self.run_install('--check').stdout
        self.assertIn('drift: sweep timer: missing', check)
        self.assertIn("drift: GOD's worker tools", check)
        fixed = self.run_install().stdout
        self.assertIn('fixed: sweep timer', fixed)
        self.assertIn("fixed: GOD's worker tools", fixed)
        unit = self.home / '.config' / 'systemd' / 'user' / 'sf-sweep.service'
        self.assertIn(f'{self.sf}/bin/dispatch sweep', unit.read_text())
        self.assertEqual((god / 'bin' / 'spawn-gate.sh').read_text(), '#!/bin/sh\nexit 0\n')
        again = self.run_install('--check').stdout
        self.assertNotIn('sweep timer', again)
        self.assertNotIn('worker tools', again)

    def test_the_macs_live_tools_are_pulled_into_god_worker_and_until_then_the_mac_names_them(self):
        """#697: the tools live only in the Mac's ~/.orca/bots/god; one command copies them into the repo for a commit, and the Mac's
        own sf-install says so while the repo has none (it never overwrites GOD's live tools with nothing)."""
        god = self.home / '.orca' / 'bots' / 'god'
        (god / '.pi' / 'extensions').mkdir(parents=True)
        (god / '.pi' / 'extensions' / 'god-router.ts').write_text('')     # GOD's chat lives here: the Mac
        for rel, text in (('bin/review-gate.mjs', 'gate'), ('bin/queue.mjs', 'queue'), ('bin/spawn-gate.sh', 'gate.sh'),
                          ('bin/lib/io.mjs', 'io'), ('bin/ops/drain.sh', 'ops'), ('bin/node_modules/x/index.js', 'dep'),
                          ('bin/other.mjs', 'not a worker tool'), ('templates/reviewer-spec.md', 'spec'), ('templates/notes.txt', 'x')):
            (god / rel).parent.mkdir(parents=True, exist_ok=True)
            (god / rel).write_text(text)
        (god / 'bin' / 'spawn-gate.sh').chmod(0o755)
        self.assertIn("drift: GOD's worker tools: god/worker is empty: run bin/sf-install --pull-worker-tools on this machine and commit",
                      self.run_install('--check').stdout)
        done = self.run_install('--pull-worker-tools', str(self.sf))
        self.assertEqual(done.returncode, 0, done.stderr)
        worker = self.sf / 'god' / 'worker'
        got = sorted(p.relative_to(worker).as_posix() for p in worker.rglob('*') if p.is_file())
        self.assertEqual(got, ['lib/io.mjs', 'ops/drain.sh', 'queue.mjs', 'review-gate.mjs', 'spawn-gate.sh', 'templates/reviewer-spec.md'])
        self.assertTrue(os.access(worker / 'spawn-gate.sh', os.X_OK))
        self.assertNotIn('worker tools', self.run_install('--check').stdout)      # the repo now matches the Mac byte for byte

    def git(self, repo, *args):
        return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', *args], capture_output=True, text=True, check=True).stdout.strip()

    def sf_clone(self):
        """self.sf as a clone of a bare origin, and a second clone that pushes to it."""
        self.git(self.sf, 'init', '-q', '-b', 'main')
        self.git(self.sf, 'add', '-A')
        self.git(self.sf, 'commit', '-qm', 'one')
        origin = self.home / 'origin.git'
        subprocess.run(['git', 'clone', '-q', '--bare', str(self.sf), str(origin)], check=True)
        self.git(self.sf, 'remote', 'add', 'origin', str(origin))
        self.git(self.sf, 'fetch', '-q', 'origin')
        other = self.home / 'other'
        subprocess.run(['git', 'clone', '-q', str(origin), str(other)], check=True)
        return other

    def push_commit(self, other, name):
        (other / name).write_text(name)
        self.git(other, 'add', name)
        self.git(other, 'commit', '-qm', name)
        self.git(other, 'push', '-q', 'origin', 'main')

    def test_software_factory_behind_origin_main_is_fast_forwarded_and_a_branch_or_local_edit_is_drift(self):
        """#697: brother-vm's software-factory was 51 commits behind origin/main, so its bin/dispatch was old."""
        other = self.sf_clone()
        self.push_commit(other, 'two')
        self.push_commit(other, 'three')
        self.assertIn('drift: software-factory: 2 commits behind origin/main', self.run_install('--check').stdout)
        self.assertFalse((self.sf / 'three').exists())
        self.assertIn('fixed: software-factory', self.run_install().stdout)
        self.assertEqual(self.git(self.sf, 'rev-parse', 'HEAD'), self.git(other, 'rev-parse', 'HEAD'))
        self.assertNotIn('software-factory:', self.run_install('--check').stdout)
        self.push_commit(other, 'four')
        (self.sf / 'two').write_text('edited here')
        done = self.run_install()
        self.assertIn('drift: software-factory: 1 commit behind origin/main, with local changes', done.stdout)
        self.assertEqual((self.sf / 'two').read_text(), 'edited here')
        self.git(self.sf, 'checkout', '-q', '--', 'two')
        self.git(self.sf, 'checkout', '-qb', 'wip')
        self.assertIn('drift: software-factory: on branch wip, not main', self.run_install().stdout)

    def test_a_hung_fetch_of_software_factory_is_a_drift_line_not_a_crash(self):
        """Critic of #781 (Must-Fix): one git fetch that times out must not abort every other line and fix of the run."""
        from unittest import mock
        from dispatcher import install
        self.sf_clone()
        real = subprocess.run

        def hung(cmd, *a, **kw):
            if 'fetch' in cmd:
                raise subprocess.TimeoutExpired(cmd, kw.get('timeout'))
            return real(cmd, *a, **kw)
        with mock.patch.object(install.subprocess, 'run', hung):
            got = install.sf_current_items(self.sf)
        self.assertEqual([(w, y) for w, y, _ in got], [('software-factory', 'cannot fetch origin main: timed out after 120s')])

    def test_a_god_path_a_brief_names_is_red_when_missing_on_this_machine(self):
        """#697: briefs and critic-decide name ~/.orca/bots/god paths; one missing on the machine a worker runs on is a red line."""
        (self.sf / 'sdlc' / 'roles').mkdir(parents=True)
        (self.sf / 'sdlc' / 'roles' / 'review.md').write_text(
            'Spec: ~/.orca/bots/god/templates/reviewer-spec.md. Then run `~/.orca/bots/god/bin/review-gate.mjs verify`.\n'
            'The record: ~/.orca/bots/god/state/critic-decisions.json; lessons in ~/.orca/bots/god/wiki.\n')
        god = self.home / '.orca' / 'bots' / 'god'
        (god / 'state').mkdir(parents=True)                     # state files are written on first use; the wiki lives with GOD's chat
        (god / 'templates').mkdir()
        (god / 'templates' / 'reviewer-spec.md').write_text('x')
        done = self.run_install('--check')
        self.assertEqual(done.returncode, 1)
        self.assertIn('drift: GOD path ~/.orca/bots/god/bin/review-gate.mjs: missing (named in sdlc/roles/review.md)', done.stdout)
        self.assertNotIn('reviewer-spec.md: missing', done.stdout)
        self.assertNotIn('critic-decisions.json', done.stdout)
        self.assertNotIn('god/wiki', done.stdout)
        (god / 'bin').mkdir()
        (god / 'bin' / 'review-gate.mjs').write_text('x')
        self.assertNotIn('GOD path', self.run_install('--check').stdout)
        (god / 'templates' / 'reviewer-spec.md').unlink()
        self.assertIn('drift: GOD path ~/.orca/bots/god/templates/reviewer-spec.md: missing', self.run_install('--check').stdout)

    def test_machine_other_than_local_runs_it_over_ssh(self):
        ssh = self.bin / 'ssh'
        ssh.write_text('#!/bin/sh\necho "$@" > "$FAKE_LOG.ssh"\necho "drift: x: y"\nexit 1\n')
        ssh.chmod(0o755)
        done = self.run_install('--check', '--machine', 'brother-vm')
        self.assertEqual(done.returncode, 1)
        self.assertEqual((self.home / 'orca.log.ssh').read_text().strip(), 'brother-vm ~/Workspace/software-factory/bin/sf-install --check')


class Tick(Dispatch):
    def installs(self):
        return self.calls('sf-install')

    def test_a_tick_checks_both_machines_and_fixes_only_one_that_differs(self):
        self.seed()
        (self.bin / 'sf-install').write_text(
            '#!/bin/sh\necho "$@" >> "$FAKE_STATE.calls"\ncase "$*" in *--check*) [ "$2" = brother-vm ] && { echo "drift: pre-push: missing"; exit 1; };; esac\nexit 0\n')
        self.assertEqual(self.run_cli('tick').returncode, 0)
        calls = (Path(str(self.state_file) + '.calls')).read_text().splitlines()
        self.assertEqual(sorted(calls), ['--machine brother-vm', '--machine brother-vm --check', '--machine local --check'])

    def test_a_dry_run_tick_never_fixes(self):
        self.seed()
        (self.bin / 'sf-install').write_text('#!/bin/sh\necho "$@" >> "$FAKE_STATE.calls"\necho "drift: a: b"\nexit 1\n')
        self.run_cli('tick', '--dry-run')
        self.assertTrue(all('--check' in l for l in Path(str(self.state_file) + '.calls').read_text().splitlines()))

    def test_drift_left_is_said_on_stderr_and_never_fails_the_tick(self):
        self.seed()
        (self.bin / 'sf-install').write_text('#!/bin/sh\necho "drift: gone: not checked out"\nexit 1\n')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0)
        self.assertIn('sf-install local: drift: gone: not checked out', done.stderr)

    def test_doctor_lists_install_drift_per_machine_and_exits_1(self):
        self.seed()
        (self.bin / 'sf-install').write_text('#!/bin/sh\n[ "$2" = brother-vm ] && { echo "drift: x: missing"; exit 1; }\nexit 0\n')
        done = self.run_cli('doctor')
        self.assertEqual(done.returncode, 1)
        self.assertIn('drift: brother-vm: drift: x: missing', done.stdout)
        self.assertNotIn('drift: local', done.stdout)


if __name__ == '__main__':
    unittest.main()
