"""bin/loop factory-setup against a fake `ao` and `gh` and real git repositories in a temporary folder."""

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'libexec' / 'factory-setup'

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
        for name, key in (('--orchestrator-rules-file', 'orchestratorRulesFile'), ('--agent-rules-file', 'agentRulesFile'),
                          ('--orchestrator-rules', 'orchestratorRules'), ('--agent-rules', 'agentRules')):
            if flag(name):
                config[key] = flag(name)[-1]
        if flag('--post-create'):
            config['postCreate'] = flag('--post-create')
        if flag('--pre-remove'):
            config['preRemove'] = flag('--pre-remove')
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


def factory_commit(files=None, drop=()):
    """A commit object in software-factory's repository: HEAD's tree with `files` ({path: text}) written and `drop` removed, touching no
    branch, index or working file. Tests read software-factory's rules from it (SOFTWARE_FACTORY_REF) instead of origin/main."""

    def git(*args, stdin=None, env=None):
        return subprocess.run(
            ['git', '-C', str(ROOT), *args], input=stdin, env=env, capture_output=True, text=True, check=True
        ).stdout.strip()

    with tempfile.TemporaryDirectory() as scratch:
        env = {
            **os.environ,
            'GIT_INDEX_FILE': str(Path(scratch) / 'index'),
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        git('read-tree', 'HEAD', env=env)
        for path, text in (files or {}).items():
            blob = git('hash-object', '-w', '--stdin', stdin=text)
            git('update-index', '--add', '--cacheinfo', f'100644,{blob},{path}', env=env)
        for path in drop:
            git('update-index', '--force-remove', path, env=env)
        tree = git('write-tree', env=env)
        return git('commit-tree', tree, '-p', 'HEAD', '-m', 'factory', env=env)


def factory_text(ref, path):
    return subprocess.run(['git', '-C', str(ROOT), 'show', f'{ref}:{path}'], capture_output=True, text=True, check=True).stdout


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
            'SOFTWARE_FACTORY_REF': self.factory_ref(),
            'PI_SETTINGS': str(self.root / 'pi-settings.json'),
        }
        # Pi on this fake Mac loads software-factory's ao-role-tools, which holds the spawn guard.
        (self.root / 'pi-settings.json').write_text(json.dumps({'packages': ['npm:other', str(ROOT / 'pi' / 'ao-role-tools')]}))
        self.origin = self.root / 'origin.git'
        self.run_git(self.root, 'init', '--bare', '-b', 'main', str(self.origin))
        self.repo = self.root / 'app'
        self.run_git(self.root, 'clone', str(self.origin), str(self.repo))
        self.run_git(self.repo, 'remote', 'set-url', 'origin', 'git@github.com:acme/app.git')
        self.run_git(self.repo, 'config', f'url.{self.origin}.insteadOf', 'git@github.com:acme/app.git')
        (self.repo / 'README.md').write_text('app\n')
        self.commit('README.md')
        self.save_state(
            {
                'app': {
                    'id': 'app',
                    'path': str(self.repo),
                    'repo': 'git@github.com:acme/app.git',
                    'defaultBranch': 'main',
                    'config': dict(FULL_CONFIG),
                }
            },
            [],
        )

    # Built once: the same commit for every test, since commit-tree with a fixed tree, parent and author time would differ only by time.
    _factory_ref = None

    @classmethod
    def factory_ref(cls):
        if Fixture._factory_ref is None:
            Fixture._factory_ref = factory_commit()
        return Fixture._factory_ref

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
        """Project-only rules files, as factory-setup leaves them."""
        fs = load_factory_setup()
        for name in ('orchestrator-rules.md', 'worker-rules.md'):
            (self.repo / 'ao').mkdir(exist_ok=True)
            (self.repo / 'ao' / name).write_text(fs.PROJECT_HEADER)
        self.commit('ao')

    def install_old_copy(self, extra=''):
        """The copies factory-setup used to install: a "managed by" header, all of software-factory's rules, and maybe a project line."""
        for name in ('orchestrator-rules.md', 'worker-rules.md'):
            (self.repo / 'ao').mkdir(exist_ok=True)
            path = f'ao/{name}'
            (self.repo / path).write_text(
                f'<!-- managed by software-factory bin/loop factory-setup. Edit {path} in software-factory -->\n\n'
                + factory_text(self.factory_ref(), path)
                + extra
            )
        self.commit('ao')

    def shared(self, ref=None):
        ref = ref or self.factory_ref()
        return {'agentRules': factory_text(ref, 'ao/worker-rules.md'), 'orchestratorRules': factory_text(ref, 'ao/orchestrator-rules.md')}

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
        self.assertEqual(pushed, load_factory_setup().PROJECT_HEADER, 'a new project file holds no shared rule')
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
        self.assertEqual(config['postCreate'], ['make deps', '/factory/bin/machine worktree-bootstrap .'])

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
        self.assertIn('/factory/bin/machine worktree-bootstrap .', self.state()['projects']['app']['config']['postCreate'])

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
        self.assertIn('+    "/factory/bin/machine worktree-bootstrap ."', result.stdout)
        self.assertIn('+ automation "Weekly research scan"', result.stdout)

    def test_stale_rules_files_get_a_pr_but_keep_the_config(self):
        self.install_old_copy()
        result = self.setup()
        self.assertIn('+ opened rules PR', result.stdout)
        self.assertEqual(self.state()['projects']['app']['config']['agentRulesFile'], 'ao/worker-rules.md')


class SharedRulesInline(Fixture):
    """Option A (owner, 2026-11-13): software-factory's rules reach a project through its inline AO rules, read from software-factory's
    main, and the project's own files keep only its own lines. AO 0.14.11 gives a session the inline rules and then the file."""

    def test_the_inline_rules_are_software_factorys_rules_on_main(self):
        self.install_rules()
        self.setup()
        config = self.state()['projects']['app']['config']
        for field, text in self.shared().items():
            self.assertEqual(config[field], text, field)
        flags = next(c for c in self.state()['calls'] if c[:2] == ['project', 'set-config'])
        self.assertIn('--agent-rules', flags)
        self.assertIn('--orchestrator-rules', flags)

    def test_an_unmerged_rule_never_reaches_a_project(self):
        self.install_rules()
        (ROOT / 'ao' / 'worker-rules.md').read_text()  # this checkout's copy may carry a branch's rule; main's is what is written
        later = factory_commit({'ao/worker-rules.md': factory_text(self.factory_ref(), 'ao/worker-rules.md') + '- BRANCH-ONLY rule.\n'})
        self.setup()
        self.assertNotIn('BRANCH-ONLY', self.state()['projects']['app']['config']['agentRules'])
        self.setup(env={'SOFTWARE_FACTORY_REF': later})
        self.assertIn('- BRANCH-ONLY rule.', self.state()['projects']['app']['config']['agentRules'])

    def test_an_old_copy_is_trimmed_to_the_projects_own_lines(self):
        self.install_old_copy(extra='\n# This project\n\n- PROJECT-ONLY: run make e2e before the gate.\n')
        self.setup()
        branch = self.run_git(self.origin, 'branch', '--list', 'factory-setup/rules-*').stdout.split()[0]
        pushed = self.run_git(self.origin, 'show', f'{branch}:ao/worker-rules.md').stdout
        fs = load_factory_setup()
        self.assertEqual(pushed, fs.PROJECT_HEADER + '\n# This project\n\n- PROJECT-ONLY: run make e2e before the gate.\n')

    def test_a_line_an_older_software_factory_had_is_dropped_too(self):
        old = factory_text(self.factory_ref(), 'ao/worker-rules.md')
        self.assertIn('- Report meaningful milestones', old)
        renamed = old.replace('- Report meaningful milestones', '- Report the meaningful milestones')
        newer = factory_commit({'ao/worker-rules.md': renamed})
        self.install_old_copy()
        self.setup(env={'SOFTWARE_FACTORY_REF': newer})
        branch = self.run_git(self.origin, 'branch', '--list', 'factory-setup/rules-*').stdout.split()[0]
        self.assertEqual(self.run_git(self.origin, 'show', f'{branch}:ao/worker-rules.md').stdout, load_factory_setup().PROJECT_HEADER)

    def sync(self, *args, env=None):
        return subprocess.run(
            [str(SCRIPT), '--sync-rules', *args], env={**self.env, **(env or {})}, capture_output=True, text=True, timeout=60, check=False
        )

    def test_sync_rules_writes_once_and_leaves_a_matching_project_alone(self):
        self.install_rules()
        self.state_config({'agentRulesFile': 'ao/worker-rules.md', 'orchestratorRulesFile': 'ao/orchestrator-rules.md'})
        first = self.sync()
        self.assertEqual(first.returncode, 0, first.stderr + first.stdout)
        self.assertEqual(len(self.writes()), 1)
        self.save_state(self.state()['projects'], self.state()['automations'])
        again = self.sync()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.writes(), [], 'a project whose config already matches is not written')
        self.assertFalse([c for c in self.gh_calls() if c[:2] == ['pr', 'create']], 'project-only files need no PR')
        self.assertIn('= config: the shared rules match', again.stdout)

    def test_sync_rules_follows_a_new_rule_on_main_and_keeps_every_other_field(self):
        self.install_rules()
        self.state_config({'agentRulesFile': 'ao/worker-rules.md', 'orchestratorRulesFile': 'ao/orchestrator-rules.md'})
        self.sync()
        later = factory_commit({'ao/worker-rules.md': factory_text(self.factory_ref(), 'ao/worker-rules.md') + '- A rule merged later.\n'})
        self.sync(env={'SOFTWARE_FACTORY_REF': later})
        config = self.state()['projects']['app']['config']
        self.assertTrue(config['agentRules'].endswith('- A rule merged later.\n'))
        for key, value in FULL_CONFIG.items():
            self.assertEqual(config[key], value, key)

    def test_sync_rules_skips_a_project_factory_setup_never_set_up(self):
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.writes(), [])
        self.assertNotIn('## app', result.stdout)

    def test_sync_rules_dry_run_writes_nothing(self):
        self.install_rules()
        self.state_config({'agentRulesFile': 'ao/worker-rules.md'})
        result = self.sync('--dry-run', 'app')
        self.assertEqual(self.writes(), [])
        self.assertIn('+++ b/app.config.agentRules', result.stdout)

    def state_config(self, fields):
        state = self.state()
        state['projects']['app']['config'].update(fields)
        Path(self.env['FAKE_AO_STATE']).write_text(json.dumps(state))


class FactorySetupCheck(Fixture):
    """--check: a project lacking the rules files fails, and names what it lacks. No GitHub Actions workflow is ever required."""

    def setUp(self):
        super().setUp()
        self.state_config({'worker': {'agent': 'pi'}, 'orchestrator': {'agent': 'pi'}})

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
        (self.root / 'pi-settings.json').write_text('{}')
        result = self.check()
        self.assertIn('app: lacks 6', result.stdout)
        self.assertIn('preRemove lacks the rescue hook', result.stdout)
        self.assertIn('spawn guard missing for Pi sessions', result.stdout)
        self.assertIn('orchestratorRulesFile is not set', result.stdout)
        self.assertIn('agentRulesFile is not set', result.stdout)
        self.assertNotIn('ready gate', result.stdout, 'hosted CI is optional: no workflow is a gap (owner, 2026-11-13)')
        self.assertEqual(self.writes(), [], '--check changes nothing')

    def test_rules_set_but_absent_from_the_default_branch_fail(self):
        self.state_config({'orchestratorRulesFile': 'ao/orchestrator-rules.md', 'agentRulesFile': 'ao/worker-rules.md'})
        self.wire_gate()
        result = self.check('app')
        self.assertEqual(result.returncode, 1)
        self.assertIn('names ao/worker-rules.md, which is not on origin/main', result.stdout)

    def configured(self):
        return {
            'orchestratorRulesFile': 'ao/orchestrator-rules.md',
            'agentRulesFile': 'ao/worker-rules.md',
            'preRemove': ['/factory/bin/machine session-archive --pre-remove'],
            **self.shared(),
        }

    def test_a_project_with_rules_and_gate_passes(self):
        self.install_rules()
        self.wire_gate()
        self.state_config(self.configured())
        result = self.check('app')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn('app: ok', result.stdout)
        self.assertIn('no ui.globs', result.stdout, 'a project without UI globs is warned, not failed')

    def ready(self):
        self.install_rules()
        self.wire_gate()
        self.state_config(self.configured())

    def test_pi_sessions_without_the_spawn_guard_fail(self):
        self.ready()
        (self.root / 'pi-settings.json').write_text(json.dumps({'packages': ['npm:pi-multiprovider']}))
        result = self.check('app')
        self.assertEqual(result.returncode, 1)
        self.assertIn('spawn guard missing for Pi sessions', result.stdout)
        old = self.root / 'old-checkout' / 'pi' / 'ao-role-tools'
        old.mkdir(parents=True)
        (self.root / 'pi-settings.json').write_text(json.dumps({'packages': [{'source': str(old)}]}))
        self.assertIn('has no capacity-guard.mjs', self.check('app').stdout, 'a checkout from before the guard does not count')

    def test_claude_code_projects_need_the_hook_and_other_harnesses_fail(self):
        self.ready()
        self.state_config({'worker': {'agent': 'claude-code'}, 'orchestrator': {'agent': 'claude-code'}})
        result = self.check('app')
        self.assertEqual(result.returncode, 1)
        self.assertIn('.claude/settings.json on origin/main does not run bin/machine capacity claude-hook', result.stdout)
        dry = subprocess.run([str(SCRIPT), '--dry-run', 'app'], env=self.env, capture_output=True, text=True, check=False)
        self.assertIn('+++ b/app:.claude/settings.json', dry.stdout, 'the rules PR adds the hook')
        self.assertIn('/factory/bin/machine capacity claude-hook', dry.stdout)
        (self.repo / '.claude').mkdir()
        (self.repo / '.claude' / 'settings.json').write_text(
            json.dumps(
                {
                    'hooks': {
                        'PreToolUse': [
                            {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': '/f/bin/machine capacity claude-hook'}]}
                        ]
                    }
                }
            )
        )
        self.commit('.claude')
        self.assertEqual(self.check('app').returncode, 0)
        self.state_config({'worker': {'agent': 'codex'}})
        self.assertIn('the codex harness has none', self.check('app').stdout)

    def test_inline_rules_that_differ_from_main_fail_naming_the_project(self):
        self.install_rules()
        self.wire_gate()
        self.state_config(self.configured())
        later = factory_commit({'ao/worker-rules.md': factory_text(self.factory_ref(), 'ao/worker-rules.md') + '- A rule merged later.\n'})
        result = subprocess.run(
            [str(SCRIPT), '--check', 'app'], env={**self.env, 'SOFTWARE_FACTORY_REF': later}, capture_output=True, text=True, check=False
        )
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('app: lacks 1', result.stdout)
        self.assertIn('agentRules differs from software-factory', result.stdout)
        self.assertIn('bin/loop factory-setup --sync-rules app', result.stdout)

    def test_missing_inline_rules_fail(self):
        self.install_rules()
        self.wire_gate()
        self.state_config({'orchestratorRulesFile': 'ao/orchestrator-rules.md', 'agentRulesFile': 'ao/worker-rules.md'})
        result = self.check('app')
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('agentRules is not set', result.stdout)
        self.assertIn('orchestratorRules is not set', result.stdout)

    def test_a_copy_of_the_shared_rules_in_the_project_file_fails(self):
        self.install_old_copy()
        self.wire_gate()
        self.state_config(self.configured())
        result = self.check('app')
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("ao/worker-rules.md on origin/main still carries software-factory's shared rules", result.stdout)

    def test_setup_installs_no_actions_workflow(self):
        # Owner, 2026-11-13: the workflow must not depend on GitHub Actions; the local receipt is the ready gate.
        with_gate = factory_commit({'.github/workflows/ship-reviewed.yml': 'name: ship reviewed\n'})
        result = subprocess.run(
            [str(SCRIPT), '--dry-run', 'app'],
            env={**self.env, 'SOFTWARE_FACTORY_REF': with_gate},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotIn('.github/workflows', result.stdout)
        self.assertNotIn('ready gate not installed', result.stdout)

    def test_a_project_whose_repo_is_not_on_github_fails_because_factory_status_cannot_read_it(self):
        self.install_rules()
        self.wire_gate()
        self.state_config({'orchestratorRulesFile': 'ao/orchestrator-rules.md', 'agentRulesFile': 'ao/worker-rules.md'})
        state = json.loads((self.root / 'ao.json').read_text())
        state['projects']['app']['repo'] = 'https://gitlab.com/acme/app.git'
        (self.root / 'ao.json').write_text(json.dumps(state))
        result = self.check('app')
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('bin/loop factory-status cannot read its PRs', result.stdout)

    def test_a_caller_without_write_permissions_fails(self):
        self.install_rules()
        self.state_config(self.configured())
        workflows = self.repo / '.github' / 'workflows'
        workflows.mkdir(parents=True)
        (workflows / 'ship-reviewed-checks.yml').write_text(
            'jobs:\n  r:\n    uses: acme/software-factory/.github/workflows/ship-reviewed.yml@main\n'
        )
        self.commit('.github')
        result = self.check('app')
        self.assertIn('calls the ready gate without statuses: write, pull-requests: write', result.stdout)
        self.assertNotIn('app: lacks', result.stdout, 'a broken workflow is a warning, never a gap')

    def test_the_caller_it_installs_grants_the_permissions(self):
        fs = load_factory_setup()
        for grant in fs.CALLER_PERMISSIONS:
            self.assertIn(grant, fs.READY_GATE_CALLER)

    def test_setup_adds_the_rescue_hook_keeping_other_pre_remove_steps_and_check_then_passes_it(self):
        self.state_config({'preRemove': ['make clean']})
        self.setup()
        self.assertEqual(
            self.state()['projects']['app']['config']['preRemove'], ['make clean', '/factory/bin/machine session-archive --pre-remove']
        )
        self.assertNotIn('rescue hook', self.check('app').stdout)

    def test_hooks_installed_under_the_old_names_count_as_installed(self):
        self.install_rules()
        (self.repo / '.worktreeinclude').write_text('.env\n')
        self.commit('.worktreeinclude')
        old = {'postCreate': ['make deps', '/factory/bin/worktree-bootstrap .'], 'preRemove': ['/factory/bin/session-archive --pre-remove']}
        self.state_config(old)
        self.setup()
        config = self.state()['projects']['app']['config']
        self.assertEqual((config['postCreate'], config['preRemove']), (old['postCreate'], old['preRemove']))
        self.assertNotIn('rescue hook', self.check('app').stdout)

    def state_config(self, fields):
        state = self.state()
        state['projects']['app']['config'].update(fields)
        Path(self.env['FAKE_AO_STATE']).write_text(json.dumps(state))


if __name__ == '__main__':
    unittest.main()
