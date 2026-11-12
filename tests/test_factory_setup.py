"""bin/factory-setup against a fake `ao` and `gh` and real git repositories in a temporary folder."""

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'bin' / 'factory-setup'

# A stand-in for the AO CLI. It keeps projects and automations in a JSON file, logs every call, and implements set-config
# field flags the way AO documents them: a named field changes, every other field stays, a repeatable flag replaces its list.
# DROP_FIELD simulates a CLI that loses a field on write, so the read-back check has something to catch.
FAKE_AO = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ['FAKE_AO_STATE']
    state = json.load(open(state_path))
    args = sys.argv[1:]
    state['calls'].append(args)
    def save():
        json.dump(state, open(state_path, 'w'), indent=2)
    def flag(name):
        return [args[i + 1] for i, a in enumerate(args) if a == name]
    if args[:2] == ['project', 'get']:
        project = state['projects'].get(args[2])
        save()
        if project is None:
            sys.exit('no such project')
        print(json.dumps({'status': 'ok', 'project': project}))
    elif args[:2] == ['project', 'ls']:
        save()
        print(json.dumps({'projects': [{'id': key} for key in state['projects']]}))
    elif args[:2] == ['project', 'set-config']:
        if '--config-json' in args or '--clear' in args:
            save()
            sys.exit('fake ao: whole-config replacement is not allowed in tests')
        config = state['projects'][args[2]].setdefault('config', {})
        for name, key in (('--orchestrator-rules-file', 'orchestratorRulesFile'), ('--agent-rules-file', 'agentRulesFile')):
            if flag(name):
                config[key] = flag(name)[-1]
        if flag('--post-create'):
            config['postCreate'] = flag('--post-create')
        if os.environ.get('DROP_FIELD'):
            config.pop(os.environ['DROP_FIELD'], None)
        save()
    elif args[:2] == ['automation', 'list']:
        project = flag('--project')[0]
        save()
        print(json.dumps({'automations': [a for a in state['automations'] if a['projectId'] == project]}))
    elif args[:2] == ['automation', 'create']:
        # AO lists an automation's name as displayName.
        state['automations'].append({'projectId': flag('--project')[0], 'displayName': flag('--name')[0], 'cron': flag('--cron')[0],
                                     'timezone': flag('--timezone')[0], 'kind': flag('--kind')[0], 'prompt': flag('--prompt')[0]})
        save()
    else:
        save()
        sys.exit('fake ao: unexpected ' + ' '.join(args))
    """
)

FAKE_GH = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    log = os.environ['FAKE_GH_LOG']
    calls = json.load(open(log)) if os.path.exists(log) else []
    calls.append(sys.argv[1:])
    json.dump(calls, open(log, 'w'))
    prs_path = os.environ['FAKE_GH_LOG'] + '.prs'
    prs = json.load(open(prs_path)) if os.path.exists(prs_path) else json.loads(os.environ.get('FAKE_GH_PRS', '[]'))
    if sys.argv[1:3] == ['pr', 'list']:
        print(json.dumps(prs))
    elif sys.argv[1:3] == ['pr', 'create']:
        prs.append({'url': 'https://github.com/acme/app/pull/7', 'state': 'OPEN'})
        json.dump(prs, open(prs_path, 'w'))
        print('https://github.com/acme/app/pull/7')
    """
)

FULL_CONFIG = {
    'containerReap': {},
    'agentConfig': {'permissions': 'bypass-permissions'},
    'worker': {'agent': 'claude-code', 'agentConfig': {'model': 'claude-sonnet-5-5', 'effort': 'high'}},
    'orchestrator': {'agent': 'claude-code', 'agentConfig': {}},
    'trackerIntake': {},
    'reviewers': [{'harness': 'claude-code', 'agentConfig': {'model': 'claude-sonnet-5-5'}}],
    'postCreate': ['make deps'],
}


def load_factory_setup():
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader('factory_setup', str(SCRIPT))
    spec = importlib.util.spec_from_loader('factory_setup', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class Fixture(unittest.TestCase):
    """A project repository with a GitHub-like origin, and a fake ao and gh."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='factory-setup-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.env = {
            **os.environ,
            'HOME': str(self.root),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
            'GIT_CONFIG_GLOBAL': '/dev/null',
            'AO': str(self.tool('ao', FAKE_AO)),
            'GH': str(self.tool('gh', FAKE_GH)),
            'FAKE_AO_STATE': str(self.root / 'ao.json'),
            'FAKE_GH_LOG': str(self.root / 'gh.json'),
            'SOFTWARE_FACTORY': '/factory',
        }
        self.origin = self.root / 'origin.git'
        self.run_git(self.root, 'init', '--bare', '-b', 'main', str(self.origin))
        self.repo = self.root / 'app'
        self.run_git(self.root, 'clone', str(self.origin), str(self.repo))
        self.run_git(self.repo, 'remote', 'set-url', 'origin', 'git@github.com:acme/app.git')
        self.run_git(self.repo, 'config', f'url.{self.origin}.insteadOf', 'git@github.com:acme/app.git')
        (self.repo / 'README.md').write_text('app\n')
        self.commit('README.md')
        self.save_state({'app': {'id': 'app', 'path': str(self.repo), 'defaultBranch': 'main', 'config': dict(FULL_CONFIG)}}, [])

    def tool(self, name, source):
        path = self.root / 'bin' / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(source)
        path.chmod(0o755)
        return path

    def run_git(self, cwd, *args):
        return subprocess.run(['git', '-C', str(cwd), *args], env=self.env, check=True, capture_output=True, text=True)

    def commit(self, *paths, message='c'):
        self.run_git(self.repo, 'add', *paths)
        self.run_git(self.repo, 'commit', '-m', message)
        self.run_git(self.repo, 'push', 'origin', 'HEAD:main')

    def save_state(self, projects, automations):
        Path(self.env['FAKE_AO_STATE']).write_text(json.dumps({'projects': projects, 'automations': automations, 'calls': []}))

    def state(self):
        return json.loads(Path(self.env['FAKE_AO_STATE']).read_text())

    def gh_calls(self):
        log = Path(self.env['FAKE_GH_LOG'])
        return json.loads(log.read_text()) if log.exists() else []

    def setup(self, *args, env=None, ok=True):
        result = subprocess.run(
            [str(SCRIPT), *args, 'app'], env={**self.env, **(env or {})}, capture_output=True, text=True, timeout=60, check=False
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result

    def writes(self):
        return [c for c in self.state()['calls'] if c[:2] in (['project', 'set-config'], ['automation', 'create'])]

    def install_rules(self):
        for name in ('orchestrator-rules.md', 'worker-rules.md'):
            (self.repo / 'ao').mkdir(exist_ok=True)
            (self.repo / 'ao' / name).write_text('managed by software-factory bin/factory-setup\n')
        self.commit('ao')

    def main_head(self):
        return self.run_git(self.origin, 'rev-parse', 'main').stdout.strip()


class FactorySetup(Fixture):
    def test_rules_missing_opens_a_pr_and_leaves_rules_config_alone(self):
        main_before = self.main_head()
        result = self.setup()
        config = self.state()['projects']['app']['config']
        self.assertNotIn('agentRulesFile', config)
        self.assertNotIn('orchestratorRulesFile', config)
        self.assertIn('skipped until both files are on origin/main', result.stdout)
        self.assertEqual(self.main_head(), main_before, 'never commits to the default branch')
        branches = self.run_git(self.origin, 'branch', '--list', 'factory-setup/rules-*').stdout.split()
        self.assertEqual(len(branches), 1)
        pushed = self.run_git(self.origin, 'show', f'{branches[0]}:ao/worker-rules.md').stdout
        self.assertTrue(pushed.startswith('<!-- managed by software-factory bin/factory-setup.'))
        self.assertIn((ROOT / 'ao' / 'worker-rules.md').read_text(), pushed)
        create = [c for c in self.gh_calls() if c[:2] == ['pr', 'create']]
        self.assertEqual(len(create), 1)
        self.assertEqual(create[0][create[0].index('--base') + 1], 'main')

    def test_a_ticket_trailer_goes_on_the_rules_commit(self):
        self.setup(env={'FACTORY_SETUP_TICKET': '672'})
        branch = self.run_git(self.origin, 'branch', '--list', 'factory-setup/rules-*').stdout.split()[0]
        self.assertIn('Ticket: 672', self.run_git(self.origin, 'log', '-1', '--format=%B', branch).stdout)

    def test_open_rules_pr_is_not_opened_twice(self):
        self.setup()
        result = self.setup()
        self.assertEqual(len([c for c in self.gh_calls() if c[:2] == ['pr', 'create']]), 1)
        self.assertIn('= rules PR already open', result.stdout)

    def test_closed_rules_pr_is_reported_not_reopened(self):
        result = self.setup(env={'FAKE_GH_PRS': '[{"url": "https://github.com/acme/app/pull/3", "state": "CLOSED"}]'})
        self.assertFalse([c for c in self.gh_calls() if c[:2] == ['pr', 'create']])
        self.assertIn('closed without merging', result.stdout)

    def test_rules_on_default_branch_set_the_fields_with_field_flags(self):
        self.install_rules()
        self.setup()
        config = self.state()['projects']['app']['config']
        self.assertEqual(config['agentRulesFile'], 'ao/worker-rules.md')
        self.assertEqual(config['orchestratorRulesFile'], 'ao/orchestrator-rules.md')

    def test_never_replaces_the_whole_config_and_keeps_every_other_field(self):
        self.install_rules()
        (self.repo / 'pnpm-lock.yaml').write_text('lockfileVersion: 9\n')
        self.commit('pnpm-lock.yaml')
        self.setup()
        calls = self.state()['calls']
        self.assertFalse([c for c in calls if '--config-json' in c or '--clear' in c])
        config = self.state()['projects']['app']['config']
        for key, value in FULL_CONFIG.items():
            if key != 'postCreate':
                self.assertEqual(config[key], value, key)
        self.assertEqual(config['postCreate'], ['make deps', '/factory/bin/worktree-bootstrap .'])

    def test_a_field_lost_on_write_fails_the_run(self):
        self.install_rules()
        result = self.setup(env={'DROP_FIELD': 'reviewers'}, ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('does not own: reviewers', result.stderr)

    def test_post_create_only_with_worktreeinclude_or_pnpm_lockfile(self):
        self.install_rules()
        self.setup()
        self.assertEqual(self.state()['projects']['app']['config']['postCreate'], ['make deps'])
        (self.repo / '.worktreeinclude').write_text('.env\n')
        self.commit('.worktreeinclude')
        self.setup()
        self.assertIn('/factory/bin/worktree-bootstrap .', self.state()['projects']['app']['config']['postCreate'])

    def test_second_run_changes_nothing(self):
        self.install_rules()
        (self.repo / '.worktreeinclude').write_text('.env\n')
        self.commit('.worktreeinclude')
        self.setup()
        self.save_state(self.state()['projects'], self.state()['automations'])
        result = self.setup()
        self.assertEqual(self.writes(), [])
        self.assertIn('= config: nothing to change', result.stdout)
        self.assertIn('= automation "Weekly research scan" exists', result.stdout)

    def test_automation_created_once_with_the_schedule(self):
        self.setup()
        automations = self.state()['automations']
        self.assertEqual(len(automations), 1)
        made = automations[0]
        self.assertEqual(
            (made['displayName'], made['cron'], made['timezone'], made['kind']),
            ('Weekly research scan', '0 9 * * 1', 'Asia/Ho_Chi_Minh', 'worker'),
        )
        for phrase in ('never start implementation', 'ao browser screenshot', '--state all', 'ONE proposal', 'Smallest experiment'):
            self.assertIn(phrase, made['prompt'])
        self.setup()
        self.assertEqual(len(self.state()['automations']), 1)

    def test_existing_automation_with_the_name_is_kept(self):
        existing = {'projectId': 'app', 'displayName': 'Weekly research scan', 'prompt': 'custom'}
        self.save_state(self.state()['projects'], [existing])
        self.setup()
        self.assertEqual(self.state()['automations'], [existing])

    def test_workers_request_review_is_reported_not_written(self):
        self.install_rules()
        result = self.setup()
        self.assertIn('workersRequestReview is not true', result.stdout)
        self.assertNotIn('workersRequestReview', self.state()['projects']['app']['config'])

    def test_dry_run_prints_the_diff_and_writes_nothing(self):
        self.install_rules()
        (self.repo / 'pnpm-lock.yaml').write_text('lockfileVersion: 9\n')
        self.commit('pnpm-lock.yaml')
        result = self.setup('--dry-run')
        self.assertEqual(self.writes(), [])
        self.assertFalse([c for c in self.gh_calls() if c[:2] == ['pr', 'create']])
        self.assertIn('+    "/factory/bin/worktree-bootstrap ."', result.stdout)
        self.assertIn('+ automation "Weekly research scan"', result.stdout)

    def test_stale_rules_files_get_a_pr_but_keep_the_config(self):
        self.install_rules()
        result = self.setup()
        self.assertIn('+ opened rules PR', result.stdout)
        self.assertEqual(self.state()['projects']['app']['config']['agentRulesFile'], 'ao/worker-rules.md')


class FactorySetupCheck(Fixture):
    """--check: a project lacking the rules files or the ready gate fails, and names what it lacks."""

    def check(self, *projects):
        return subprocess.run([str(SCRIPT), '--check', *projects], env=self.env, capture_output=True, text=True, timeout=60, check=False)

    def wire_gate(self):
        workflows = self.repo / '.github' / 'workflows'
        workflows.mkdir(parents=True)
        (workflows / 'ship-reviewed-checks.yml').write_text(
            'permissions:\n  statuses: write\n  pull-requests: write\njobs:\n  r:\n    uses: acme/software-factory/.github/workflows/ship-reviewed.yml@main\n'
        )
        self.commit('.github')

    def test_a_bare_project_fails_naming_each_gap(self):
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn('app: lacks 3', result.stdout)
        self.assertIn('orchestratorRulesFile is not set', result.stdout)
        self.assertIn('agentRulesFile is not set', result.stdout)
        self.assertIn('no workflow on origin/main runs the ready gate', result.stdout)
        self.assertEqual(self.writes(), [], '--check changes nothing')

    def test_rules_set_but_absent_from_the_default_branch_fail(self):
        self.state_config({'orchestratorRulesFile': 'ao/orchestrator-rules.md', 'agentRulesFile': 'ao/worker-rules.md'})
        self.wire_gate()
        result = self.check('app')
        self.assertEqual(result.returncode, 1)
        self.assertIn('names ao/worker-rules.md, which is not on origin/main', result.stdout)

    def test_a_project_with_rules_and_gate_passes(self):
        self.install_rules()
        self.wire_gate()
        self.state_config({'orchestratorRulesFile': 'ao/orchestrator-rules.md', 'agentRulesFile': 'ao/worker-rules.md'})
        result = self.check('app')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn('app: ok', result.stdout)
        self.assertIn('no ui.globs', result.stdout, 'a project without UI globs is warned, not failed')

    def test_the_rules_pr_adds_the_ready_gate_once_software_factory_has_it(self):
        branch = self.run_git(ROOT, 'rev-parse', 'HEAD').stdout.strip()
        missing = subprocess.run(
            [str(SCRIPT), '--dry-run', 'app'], env={**self.env, 'SOFTWARE_FACTORY_REF': branch}, capture_output=True, text=True, check=False
        )
        self.assertIn('ready gate not installed', missing.stdout, 'not offered while ship-reviewed.yml is not on software-factory yet')
        factory = subprocess.run(
            ['git', '-C', str(ROOT), 'remote', 'get-url', 'origin'], capture_output=True, text=True, check=True
        ).stdout.strip()
        owner = factory.split(':')[-1].split('/')[-2]
        self.run_git(self.repo, 'remote', 'set-url', 'origin', f'git@github.com:{owner}/app.git')
        self.run_git(self.repo, 'config', f'url.{self.origin}.insteadOf', f'git@github.com:{owner}/app.git')
        with_gate = self.fake_factory_ref_with_gate()
        result = subprocess.run(
            [str(SCRIPT), '--dry-run', 'app'],
            env={**self.env, 'SOFTWARE_FACTORY_REF': with_gate},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertIn('+++ b/app:.github/workflows/ship-reviewed-checks.yml', result.stdout)
        self.assertIn(f'uses: {owner}/software-factory/.github/workflows/ship-reviewed.yml@main', result.stdout)
        self.assertIn('+  statuses: write', result.stdout, 'a caller without permissions fails at startup')
        self.assertIn('+  pull-requests: write', result.stdout)
        workflows = self.repo / '.github' / 'workflows'
        workflows.mkdir(parents=True)
        (workflows / 'own-gate.yml').write_text('run: node scripts/ship/ready-gate.mjs --all\n')
        self.commit('.github')
        again = subprocess.run(
            [str(SCRIPT), '--dry-run', 'app'],
            env={**self.env, 'SOFTWARE_FACTORY_REF': with_gate},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotIn('ship-reviewed-checks.yml', again.stdout, "a project with its own gate (hackathon's) gets no second one")

    def fake_factory_ref_with_gate(self):
        """A commit object in software-factory's repository whose tree has ship-reviewed.yml, without touching any branch."""
        blob = subprocess.run(
            ['git', '-C', str(ROOT), 'hash-object', '-w', '--stdin'],
            input='name: ship reviewed\n',
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        tree = subprocess.run(
            ['git', '-C', str(ROOT), 'mktree'], input=f'100644 blob {blob}\tship-reviewed.yml\n', capture_output=True, text=True, check=True
        ).stdout.strip()
        github = subprocess.run(
            ['git', '-C', str(ROOT), 'mktree'], input=f'040000 tree {tree}\tworkflows\n', capture_output=True, text=True, check=True
        ).stdout.strip()
        root = subprocess.run(
            ['git', '-C', str(ROOT), 'mktree'], input=f'040000 tree {github}\t.github\n', capture_output=True, text=True, check=True
        ).stdout.strip()
        return subprocess.run(
            ['git', '-C', str(ROOT), 'commit-tree', root, '-m', 'gate'], env=self.env, capture_output=True, text=True, check=True
        ).stdout.strip()

    def test_a_caller_without_write_permissions_fails(self):
        self.install_rules()
        self.state_config({'orchestratorRulesFile': 'ao/orchestrator-rules.md', 'agentRulesFile': 'ao/worker-rules.md'})
        workflows = self.repo / '.github' / 'workflows'
        workflows.mkdir(parents=True)
        (workflows / 'ship-reviewed-checks.yml').write_text(
            'jobs:\n  r:\n    uses: acme/software-factory/.github/workflows/ship-reviewed.yml@main\n'
        )
        self.commit('.github')
        result = self.check('app')
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('calls the ready gate without statuses: write, pull-requests: write', result.stdout)

    def test_the_caller_it_installs_grants_the_permissions(self):
        fs = load_factory_setup()
        for grant in fs.CALLER_PERMISSIONS:
            self.assertIn(grant, fs.READY_GATE_CALLER)

    def state_config(self, fields):
        state = self.state()
        state['projects']['app']['config'].update(fields)
        Path(self.env['FAKE_AO_STATE']).write_text(json.dumps(state))


if __name__ == '__main__':
    unittest.main()
