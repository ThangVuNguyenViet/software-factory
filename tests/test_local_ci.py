"""bin/ship local-ci: the checks GitHub Actions used to run, run on this Mac against a real git origin, with a fake gh that records the
commit statuses it is asked to post."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
LOCAL_CI = ROOT / 'libexec' / 'local-ci'
GIT_ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}


def load():
    loader = importlib.machinery.SourceFileLoader('local_ci', str(LOCAL_CI))
    spec = importlib.util.spec_from_loader('local_ci', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


local_ci = load()


class Describe(unittest.TestCase):
    def test_a_pass_names_its_steps_and_a_failure_names_where(self):
        steps = [{'step': 'lint', 'exitCode': 0}, {'step': 'tests', 'exitCode': 2}, {'step': 'after', 'skipped': True}]
        self.assertEqual(local_ci.describe({'ok': True, 'steps': steps[:1]}), 'Ship gate passed on the Mac: lint')
        self.assertEqual(local_ci.describe({'ok': False, 'steps': steps}), 'Ship gate failed on the Mac at tests')
        self.assertTrue(local_ci.describe({'ok': True, 'staticOnly': True, 'steps': []}).startswith('Static checks passed'))

    def test_a_long_list_fits_githubs_140_characters(self):
        steps = [{'step': f'step number {n}', 'exitCode': 0} for n in range(30)]
        self.assertLessEqual(len(local_ci.describe({'ok': True, 'steps': steps})), 140)


class NoActions(unittest.TestCase):
    def test_a_workflow_warns(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(local_ci.main(['no-actions', '--root', folder]), 0)
            (root / '.github' / 'workflows').mkdir(parents=True)
            (root / '.github' / 'workflows' / 'ci.yml').write_text('on: push\n')
            self.assertEqual(local_ci.main(['no-actions', '--root', folder]), 0)  # advisory since 2026-12-03 (owner)

    def test_this_repository_has_none(self):
        # sync-main.yml is the one workflow, and it runs on this Mac's own runner (owner, 2026-12-03), never on GitHub's.
        found = local_ci.workflows_in(ROOT)
        self.assertEqual(found, ['.github/workflows/sync-main.yml'])
        self.assertIn('self-hosted', (ROOT / found[0]).read_text())


class OnAPullRequest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.root, self.origin, self.checkout = root, root / 'origin.git', root / 'checkout'
        self.statuses, self.pull = root / 'statuses.jsonl', root / 'pull.json'
        gh = root / 'bin' / 'gh'
        gh.parent.mkdir()
        # Answers the PR read from pull.json and records every status POST as one JSON line.
        gh.write_text(
            '#!/usr/bin/env python3\n'
            'import json, sys\n'
            'args = sys.argv[1:]\n'
            f'if "POST" in args:\n'
            '    fields = dict(a.split("=", 1) for a in args if "=" in a)\n'
            f'    open({str(self.statuses)!r}, "a").write(json.dumps({{"path": args[3], **fields}}) + "\\n")\n'
            '    sys.exit(0)\n'
            f'print(open({str(self.pull)!r}).read())\n'
        )
        gh.chmod(0o755)
        self.env = {
            **os.environ,
            **GIT_ENV,
            'LOCAL_CI_GH': str(gh),
            'LOCAL_CI_DIR': str(root / 'state'),
            'LOCAL_CI_CHECKOUTS': json.dumps({'o/r': str(self.checkout)}),
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'PANE_SESSION_ID': '',
            'SHIP_LEDGER_DIR': str(root / 'ledger'),
        }
        self.git(root, 'init', '-q', '--bare', str(self.origin))
        self.git(root, 'clone', '-q', str(self.origin), str(self.checkout))
        self.git(self.checkout, 'switch', '-qc', 'main')
        (self.checkout / 'scripts').mkdir()
        (self.checkout / 'scripts' / 'mark.sh').write_text('echo main > "$1"\n')
        self.ship_json({'steps': [{'name': 'lint', 'run': 'true', 'static': True}, {'name': 'tests', 'run': 'true'}]})
        self.git(self.checkout, 'add', '.')
        self.git(self.checkout, 'commit', '-qm', 'base')
        self.git(self.checkout, 'push', '-q', 'origin', 'main')

    def git(self, cwd, *args):
        return subprocess.run(['git', *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def ship_json(self, config):
        (self.checkout / 'ship.json').write_text(json.dumps(config))

    def open_pr(self, lint='true', draft=False, mark='echo pr > "$1"\n'):
        """Pushes a PR head as refs/pull/7/head with the given static step, and has gh describe it."""
        self.git(self.checkout, 'switch', '-qc', 'work', 'main')
        self.ship_json({'steps': [{'name': 'lint', 'run': lint, 'static': True}, {'name': 'tests', 'run': 'true'}]})
        (self.checkout / 'scripts' / 'mark.sh').write_text(mark)
        (self.checkout / 'b.py').write_text('b = 2\n')
        self.git(self.checkout, 'add', '.')
        self.git(self.checkout, 'commit', '-qm', 'work')
        head = self.git(self.checkout, 'rev-parse', 'HEAD')
        self.git(self.checkout, 'push', '-q', 'origin', 'HEAD:refs/pull/7/head')
        self.git(self.checkout, 'switch', '-q', 'main')
        self.pull.write_text(
            json.dumps(
                {'state': 'open', 'draft': draft, 'head': {'sha': head}, 'base': {'ref': 'main', 'repo': {'default_branch': 'main'}}}
            )
        )
        return head

    def local_ci(self, *args):
        return subprocess.run(
            [sys.executable, str(LOCAL_CI), *args], cwd=self.root, env=self.env, text=True, capture_output=True, check=False
        )

    def posted(self):
        return [json.loads(line) for line in self.statuses.read_text().splitlines()] if self.statuses.exists() else []

    def test_a_push_gets_its_static_checks_posted_and_recorded_and_the_worktree_is_gone(self):
        head = self.open_pr()
        done = self.local_ci('run', '--repo', 'o/r', '--pr', '7')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual([(p['state'], p['context']) for p in self.posted()], [('pending', 'local/static'), ('success', 'local/static')])
        self.assertEqual(self.posted()[-1]['path'], f'repos/o/r/statuses/{head}')
        status = self.local_ci('status', '--repo', 'o/r', '--sha', head, '--context', 'local/static')
        self.assertEqual(status.returncode, 0)
        self.assertEqual(json.loads(status.stdout)['state'], 'success')
        self.assertEqual(len(self.git(self.checkout, 'worktree', 'list').splitlines()), 1)
        again = self.local_ci('run', '--repo', 'o/r', '--pr', '7')
        self.assertEqual(json.loads(again.stdout)['result'], 'skipped')
        self.assertEqual(len(self.posted()), 2)

    def test_a_failing_check_is_a_failure_on_the_pr(self):
        head = self.open_pr(lint='exit 4')
        done = self.local_ci('run', '--repo', 'o/r', '--pr', '7')
        self.assertEqual(done.returncode, 1)
        self.assertEqual(self.posted()[-1]['state'], 'failure')
        self.assertIn('at lint', self.posted()[-1]['description'])
        self.assertEqual(self.local_ci('status', '--repo', 'o/r', '--sha', head, '--context', 'local/static').returncode, 1)

    def test_the_full_gate_is_local_gate(self):
        head = self.open_pr()
        self.local_ci('run', '--repo', 'o/r', '--pr', '7', '--full')
        self.assertEqual(self.posted()[-1]['context'], 'local/gate')
        self.assertEqual(self.local_ci('status', '--repo', 'o/r', '--sha', head).returncode, 0)

    def test_post_records_a_ship_runs_own_gate(self):
        report = self.root / 'report'
        report.mkdir()
        (report / 'gate.json').write_text(json.dumps({'ok': True, 'commit': 'd' * 40, 'steps': [{'step': 'tests', 'exitCode': 0}]}))
        done = self.local_ci('post', '--report', str(report), '--repo', 'o/r')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.posted(),
            [
                {
                    'path': f'repos/o/r/statuses/{"d" * 40}',
                    'state': 'success',
                    'context': 'local/gate',
                    'description': 'Ship gate passed on the Mac: tests',
                }
            ],
        )
        self.assertEqual(self.local_ci('status', '--repo', 'o/r', '--sha', 'e' * 40).returncode, 3)


class TrainCandidates(unittest.TestCase):
    def test_takes_waiting_unrun_and_unrunnable_heads_and_leaves_the_rest_with_why(self):
        pulls = [{'pr': n, 'title': '', 'draft': n == 6, 'head': f'{n}' * 40, 'branch': f'b{n}'} for n in range(1, 10)]
        statuses = {
            '1' * 40: None,
            '2' * 40: {'state': 'pending', 'description': local_ci.TRAIN_WAITING + ' (ship train), on the Mac'},
            '3' * 40: {'state': 'error', 'description': 'Could not check out this commit on the Mac'},
            '4' * 40: {'state': 'success', 'description': 'Ship gate passed on the Mac: tests'},
            '5' * 40: {'state': 'failure', 'description': 'Ship gate failed on the Mac at tests'},
            '7' * 40: {'state': 'pending', 'description': 'Ship gate running on the Mac'},
            '8' * 40: None,
            '9' * 40: {'state': 'pending', 'description': local_ci.TRAIN_RUNNING + ' at ccccccccc with #9'},
        }
        take, leave = local_ci.train_candidates('o/r', pulls, status_of=statuses.get)
        self.assertEqual([p['pr'] for p in take], [1, 2, 3, 8, 9], 'a stopped train leaves its heads to the next one')
        self.assertEqual({p['pr']: p['why'].split(' ')[0] for p in leave}, {4: 'local/gate', 5: 'its', 6: 'draft', 7: 'a'})
        take, _ = local_ci.train_candidates('o/r', pulls, only={1, 2}, exclude={2}, status_of=statuses.get)
        self.assertEqual([p['pr'] for p in take], [1])

    def test_a_failed_step_names_a_pr_only_when_its_paths_say_so(self):
        config = {'steps': [{'name': 'web', 'run': 'x', 'paths': ['apps/web/']}, {'name': 'tests', 'run': 'y'}]}
        changes = {3: ['apps/web/a.ts'], 8: ['docs/b.md']}
        self.assertEqual(local_ci.suspects('web', config, changes), [3])
        self.assertEqual(local_ci.suspects('tests', config, changes), [])

    def test_the_status_names_the_train_commit_and_fits(self):
        text = local_ci.train_description({'commit': 'a' * 40, 'main': 'b' * 40, 'base': 'main', 'prs': list(range(100, 160))})
        self.assertTrue(text.startswith(f'Train gate passed on the Mac at {"a" * 9} (main {"b" * 9} + #100 #101'))
        self.assertLessEqual(len(text), 140)


class Train(unittest.TestCase):
    """`local-ci train` against a real git origin with PR heads under refs/pull/N/head and a fake gh."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.root, self.origin, self.checkout = root, root / 'origin.git', root / 'checkout'
        self.statuses, self.answers = root / 'statuses.jsonl', root / 'answers.json'
        gh = root / 'bin' / 'gh'
        gh.parent.mkdir()
        # Answers GET paths from answers.json (a commit with no entry has no statuses) and records every status POST.
        gh.write_text(
            '#!/usr/bin/env python3\n'
            'import json, sys\n'
            'args = sys.argv[1:]\n'
            'if "POST" in args:\n'
            '    fields = dict(a.split("=", 1) for a in args if "=" in a)\n'
            f'    open({str(self.statuses)!r}, "a").write(json.dumps({{"path": args[3], **fields}}) + "\\n")\n'
            '    sys.exit(0)\n'
            f'answers = json.load(open({str(self.answers)!r}))\n'
            'path = args[1]\n'
            'print(json.dumps(answers.get(path, {"statuses": []} if path.endswith("/status") else None)))\n'
        )
        gh.chmod(0o755)
        self.env = {
            **os.environ,
            **GIT_ENV,
            'LOCAL_CI_GH': str(gh),
            'LOCAL_CI_DIR': str(root / 'state'),
            'LOCAL_CI_CHECKOUTS': json.dumps({'o/r': str(self.checkout)}),
            'SHIP_GATE_LOCK': str(root / 'gate.lock'),
            'PANE_SESSION_ID': '',
            'SHIP_LEDGER_DIR': str(root / 'ledger'),
            'SHIP_GATE_CACHE': 'off',
            'LOCAL_CI_SESSION': '',
            'GATE_RUNS': str(root / 'gate-runs.txt'),
        }
        self.env.pop('SHIP_GATE_NOW', None)
        self.git(root, 'init', '-q', '--bare', str(self.origin))
        self.git(root, 'clone', '-q', str(self.origin), str(self.checkout))
        self.git(self.checkout, 'switch', '-qc', 'main')
        self.write(
            'ship.json',
            json.dumps(
                {
                    'gateMode': 'train',
                    'steps': [
                        {'name': 'lint', 'run': 'true', 'static': True},
                        {'name': 'web', 'run': 'test ! -e web/broken', 'paths': ['web/']},
                        {'name': 'tests', 'run': 'echo "$(git rev-parse HEAD)" >> "$GATE_RUNS"'},
                    ],
                }
            ),
        )
        self.write('shared.txt', 'main\n')
        self.git(self.checkout, 'add', '.')
        self.git(self.checkout, 'commit', '-qm', 'base')
        self.git(self.checkout, 'push', '-q', 'origin', 'main')
        self.pulls = []

    def git(self, cwd, *args):
        return subprocess.run(['git', *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, name, text):
        path = self.checkout / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def pr(self, number, files, draft=False, status=None):
        """Pushes a branch off main changing `files` as refs/pull/<number>/head and lists it in the fake GitHub."""
        self.git(self.checkout, 'switch', '-qc', f'pr{number}', 'main')
        for name, text in files.items():
            self.write(name, text)
        self.git(self.checkout, 'add', '.')
        self.git(self.checkout, 'commit', '-qm', f'pr {number}')
        head = self.git(self.checkout, 'rev-parse', 'HEAD')
        self.git(self.checkout, 'push', '-q', 'origin', f'HEAD:refs/pull/{number}/head')
        self.git(self.checkout, 'switch', '-q', 'main')
        self.pulls.append({'number': number, 'title': f'PR {number}', 'draft': draft, 'head': {'sha': head, 'ref': f'pr{number}'}})
        self.answer(status=(head, status))
        return head

    def answer(self, status=(None, None), moved=None):
        answers = json.loads(self.answers.read_text()) if self.answers.exists() else {}
        answers['repos/o/r'] = {'default_branch': 'main'}
        answers['repos/o/r/pulls?state=open&base=main&per_page=100&page=1'] = self.pulls
        for pull in self.pulls:
            head = (moved or {}).get(pull['number'], pull['head']['sha'])
            answers[f'repos/o/r/pulls/{pull["number"]}'] = {
                'state': 'open',
                'draft': pull['draft'],
                'head': {'sha': head},
                'base': {'ref': 'main', 'repo': {'default_branch': 'main'}},
            }
        sha, state = status
        if sha and state:
            answers[f'repos/o/r/commits/{sha}/status'] = {'statuses': [{'context': 'local/gate', **state}]}
        self.answers.write_text(json.dumps(answers))

    def train(self, *args):
        done = subprocess.run(
            [sys.executable, str(LOCAL_CI), 'train', '--repo', 'o/r', '--json', *args],
            cwd=self.root,
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )
        return done.returncode, json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else done.stderr

    def posted(self):
        return [json.loads(line) for line in self.statuses.read_text().splitlines()] if self.statuses.exists() else []

    def final(self, head):
        return [p for p in self.posted() if p['path'].endswith(head)][-1]

    def test_one_gate_passes_every_mergeable_pr_and_names_the_train_commit(self):
        a = self.pr(3, {'shared.txt': 'three\n', 'a.txt': 'a\n'})
        conflict = self.pr(5, {'shared.txt': 'five\n'})
        c = self.pr(8, {'web/c.txt': 'c\n'})
        done = self.pr(9, {'d.txt': 'd\n'}, status={'state': 'success', 'description': 'Ship gate passed on the Mac: tests'})
        draft = self.pr(10, {'e.txt': 'e\n'}, draft=True)
        code, result = self.train()
        self.assertEqual((code, result['result']), (0, 'success'), result)
        self.assertEqual([p['pr'] for p in result['prs']], [3, 8])
        self.assertEqual([(p['pr'], p['files']) for p in result['conflicts']], [(5, ['shared.txt'])])
        self.assertEqual({p['pr'] for p in result['left']}, {9, 10})
        self.assertEqual(result['passed'], [3, 8])
        for head in (a, c):
            last = self.final(head)
            self.assertEqual((last['state'], last['context']), ('success', 'local/gate'))
            self.assertIn(result['commit'][:9], last['description'])
            status = subprocess.run(
                [sys.executable, str(LOCAL_CI), 'status', '--repo', 'o/r', '--sha', head],
                env=self.env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(status.returncode, 0, 'merge scripts trust the Mac record, so the train writes one per head')
            self.assertEqual(json.loads(status.stdout)['gate']['train']['commit'], result['commit'])
        self.assertFalse([p for p in self.posted() if p['path'].endswith((conflict, done, draft))])
        self.assertEqual(len(self.git(self.checkout, 'worktree', 'list').splitlines()), 1)
        self.assertEqual(self.git(self.checkout, 'for-each-ref', 'refs/train'), '')
        gate = json.loads(Path(result['report'], 'gate.json').read_text())
        self.assertEqual((gate['ok'], gate['commit']), (True, result['commit']), 'the train gate runs now, not waiting for itself')

    def gate_runs(self):
        runs = self.root / 'gate-runs.txt'
        return runs.read_text().split() if runs.exists() else []

    def progress(self):
        folder = self.root / 'state' / 'trains' / 'o__r'
        lines = [line.split(' ', 1)[1] for line in (folder / 'progress.txt').read_text().splitlines()]
        return lines, json.loads((folder / 'progress.json').read_text())

    def test_stacked_prs_that_do_not_conflict_run_the_suite_once_on_the_stacked_head(self):
        self.pr(3, {'a.txt': 'a\n'})
        self.pr(4, {'b.txt': 'b\n'})
        self.pr(8, {'c.txt': 'c\n'})
        code, result = self.train()
        self.assertEqual((code, result['result'], result['passed']), (0, 'success', [3, 4, 8]), result)
        self.assertEqual(self.gate_runs(), [result['commit']], 'one suite run, on the train commit')

    def test_every_stage_is_a_line_in_the_status_file_with_the_current_pr(self):
        self.pr(3, {'shared.txt': 'three\n'})
        self.pr(5, {'shared.txt': 'five\n'})
        self.pr(8, {'c.txt': 'c\n'})
        code, result = self.train()
        self.assertEqual((code, result['result']), (0, 'success'), result)
        lines, status = self.progress()
        commit = result['commit'][:9]
        self.assertEqual(lines[:3], ['rebasing #3', 'rebasing #5', 'stopped #5: conflicts at shared.txt'])
        self.assertEqual(lines[3], 'rebasing #8')
        self.assertIn('testing train 3/3 tests (#3 #8)', lines)
        self.assertEqual(lines[-2:], [f'passed #3 at {commit}', f'passed #8 at {commit}'])
        self.assertEqual((status['stage'], status['pr'], status['repo']), ('passed', 8, 'o/r'))

    def test_a_failed_train_bisects_names_the_pr_that_broke_it_and_passes_the_ones_before(self):
        a = self.pr(3, {'a.txt': 'a\n'})
        b = self.pr(4, {'b.txt': 'b\n'})
        c = self.pr(8, {'web/broken': 'x\n'})
        code, result = self.train('--pr', '3', '--pr', '4', '--pr', '8')
        self.assertEqual((code, result['result'], result['failed'], result['suspects']), (1, 'failure', 'web', [8]), result)
        self.assertEqual((result['bisect']['culprit'], result['passed']), (8, [3, 4]))
        for head in (a, b):
            last = self.final(head)
            self.assertEqual(last['state'], 'success', last)
            self.assertIn(result['bisect']['passedAt'][:9], last['description'])
        last = self.final(c)
        self.assertEqual(last['state'], 'failure', last)
        self.assertIn('web', last['description'])
        lines, status = self.progress()
        self.assertIn('testing train 2/3 web (#3 #4 #8)', lines)
        self.assertIn('testing #4 3/3 tests (bisect: #3 #4)', lines)
        self.assertEqual((status['stage'], status['pr']), ('stopped', 8))
        self.assertTrue(lines[-1].startswith('stopped #8: '), lines)
        # The stacked run stops at web before tests; the bisect runs the prefixes #3, then #3 #4, which pass, so #8 broke it.
        self.assertEqual(len(self.gate_runs()), 2, self.gate_runs())

    def test_a_lone_pr_that_fails_has_nothing_to_bisect_and_waits_again(self):
        a = self.pr(3, {'a.txt': 'a\n'})
        c = self.pr(8, {'web/broken': 'x\n'})
        code, result = self.train('--pr', '8')
        self.assertEqual((code, result['result'], result['failed'], result['suspects']), (1, 'failure', 'web', [8]))
        self.assertNotIn('bisect', result)
        last = self.final(c)
        self.assertEqual(last['state'], 'pending')
        self.assertTrue(last['description'].startswith(local_ci.TRAIN_WAITING), last)
        self.assertIn('#8', last['description'])
        self.assertFalse([p for p in self.posted() if p['path'].endswith(a)])
        self.assertFalse([p for p in self.posted() if p['state'] in ('success', 'failure')])
        # The next train takes it again: it waits, it did not fail.
        self.answer(status=(c, {'state': 'pending', 'description': last['description']}))
        code, again = self.train('--dry-run')
        self.assertEqual([p['pr'] for p in again['would']], [3, 8])

    def test_a_head_that_moved_during_the_train_gets_nothing(self):
        a = self.pr(3, {'a.txt': 'a\n'})
        b = self.pr(4, {'b.txt': 'b\n'})
        self.answer(moved={4: 'f' * 40})
        code, result = self.train()
        self.assertEqual((code, result['passed'], [p['pr'] for p in result['moved']]), (0, [3], [4]))
        self.assertEqual(self.final(a)['state'], 'success')
        self.assertEqual(self.final(b)['state'], 'pending')

    def test_a_dry_run_posts_nothing(self):
        self.pr(3, {'a.txt': 'a\n'})
        code, result = self.train('--dry-run')
        self.assertEqual((code, result['result'], [p['pr'] for p in result['would']]), (0, 'dry-run', [3]))
        self.assertEqual(self.posted(), [])


class GateWaitsForTheTrain(unittest.TestCase):
    """ship.json "gateMode": "train": `ship gate` records the head as waiting, and local-ci post shows it pending."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'repo'
        self.env = {
            **os.environ,
            **GIT_ENV,
            'SHIP_GATE_CACHE': 'off',
            'SHIP_GATE_LOCK': str(self.root / 'gate.lock'),
            'PANE_SESSION_ID': '',
            'LOCAL_CI_DIR': str(self.root / 'state'),
            'SHIP_REPO': 'o/r',
        }
        self.env.pop('SHIP_GATE_NOW', None)
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', '-b', 'main'], cwd=self.repo, env=self.env, check=True)
        (self.repo / 'ship.json').write_text(json.dumps({'gateMode': 'train', 'steps': [{'name': 'tests', 'run': 'touch ran'}]}))
        (self.repo / 'a.py').write_text('a = 1\n')
        subprocess.run(['git', 'add', '.'], cwd=self.repo, env=self.env, check=True)
        subprocess.run(['git', 'commit', '-qm', 'base'], cwd=self.repo, env=self.env, check=True)
        (self.repo / 'a.py').write_text('a = 2\n')
        subprocess.run(['git', 'commit', '-qam', 'change'], cwd=self.repo, env=self.env, check=True)
        self.head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=self.repo, text=True, capture_output=True, check=True).stdout.strip()

    def gate(self, *args):
        report = self.root / 'report'
        done = subprocess.run(
            [sys.executable, str(ROOT / 'bin' / 'ship'), 'gate', '--report', str(report), '--base', 'HEAD~1', *args],
            cwd=self.repo,
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )
        return done, json.loads((report / 'gate.json').read_text())

    def test_gate_mode_train_is_ignored_and_the_full_gate_runs_now(self):
        # Advisory since 2026-12-03 (owner): no gate waits for the train, so gateMode "train" no longer holds a head back.
        done, gate = self.gate()
        self.assertEqual((done.returncode, gate['ok'], gate['commit']), (0, True, self.head), done.stderr)
        self.assertNotIn('trainWaiting', gate)
        self.assertTrue((self.repo / 'ran').exists())

    def test_a_head_the_train_passed_passes_without_running_and_post_keeps_the_pass(self):
        train = {'commit': 'c' * 40, 'main': 'm' * 40, 'base': 'main', 'prs': [3]}
        with mock.patch.dict(os.environ, self.env):
            local_ci.write_record('o/r', {'ok': True, 'commit': self.head, 'steps': [], 'train': train}, True)
        done, gate = self.gate()
        self.assertEqual((done.returncode, gate['ok'], gate['train']['commit']), (0, True, 'c' * 40), done.stderr)
        self.assertFalse((self.repo / 'ran').exists())
        # A project without gateMode reuses the train pass too, so a page rebuilt after the train does not gate again.
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': 'tests', 'run': 'touch ran'}]}))
        done, gate = self.gate()
        self.assertEqual((done.returncode, gate.get('train', {}).get('commit')), (0, 'c' * 40), done.stderr)
        self.assertFalse((self.repo / 'ran').exists())
        report = self.root / 'waiting'
        report.mkdir()
        (report / 'gate.json').write_text(json.dumps({'ok': False, 'trainWaiting': True, 'commit': self.head, 'steps': []}))
        with mock.patch.dict(os.environ, {**self.env, 'LOCAL_CI_GH': '/bin/false'}):
            kept = local_ci.post(str(report), 'o/r')
        self.assertEqual(kept['state'], 'success')


class TheTrainStartsItself(unittest.TestCase):
    """Nothing has to remember `ship train` (sf#262): posting a head that waits for the train starts one in the background, and a train
    that finishes takes the heads that started waiting while it ran, so PRs that wait together share one gate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.report = Path(self.tmp.name) / 'report'
        self.report.mkdir()
        self.env = {'LOCAL_CI_DIR': str(Path(self.tmp.name) / 'state'), 'LOCAL_CI_GH': '/usr/bin/true'}

    def post(self, gate, **env):
        (self.report / 'gate.json').write_text(json.dumps({'commit': 'a' * 40, 'steps': [], **gate}))
        with mock.patch.dict(os.environ, {**self.env, **env}), mock.patch.object(local_ci, 'post_status', return_value=True), \
                mock.patch.object(local_ci.subprocess, 'Popen') as popen:  # fmt: skip
            local_ci.post(str(self.report), 'o/r')
        return popen

    def test_a_waiting_head_starts_a_train_detached_and_a_pass_or_a_failure_does_not(self):
        popen = self.post({'ok': False, 'trainWaiting': True})
        popen.assert_called_once()
        command, options = popen.call_args
        self.assertEqual(command[0][-4:], [str(LOCAL_CI), 'train', '--repo', 'o/r'])
        self.assertTrue(options['start_new_session'])
        self.assertEqual(self.post({'ok': True}).call_count, 0)
        self.assertEqual(self.post({'ok': False, 'steps': [{'step': 'tests', 'exitCode': 1}]}).call_count, 0)
        self.assertEqual(self.post({'ok': False, 'trainWaiting': True}, LOCAL_CI_AUTO_TRAIN='0').call_count, 0)

    def test_a_train_takes_the_heads_that_began_waiting_while_it_ran_and_never_retries_the_same_heads(self):
        pull = lambda n, head: {'pr': n, 'head': head, 'title': f'PR {n}', 'draft': False, 'branch': f'b{n}'}
        first = {
            'repo': 'o/r',
            'result': 'failure',
            'failed': 'tests',
            'prs': [pull(1, 'h1')],
            'conflicts': [{**pull(2, 'h2'), 'files': ['x']}],
            'left': [],
        }
        second = {'repo': 'o/r', 'result': 'success', 'prs': [pull(3, 'h3')], 'conflicts': [], 'left': [], 'passed': [3]}
        waiting = [[pull(1, 'h1'), pull(2, 'h2'), pull(3, 'h3')], [pull(1, 'h1'), pull(2, 'h2')]]
        with mock.patch.dict(os.environ, self.env), mock.patch.object(local_ci, 'run_train', side_effect=[first, second]) as runs, \
                mock.patch.object(local_ci, 'waiting_pulls', side_effect=lambda *a: (waiting.pop(0), [], 'main')):  # fmt: skip
            result = local_ci.train('o/r')
        self.assertEqual(runs.call_count, 2)
        # The second train leaves out the PRs the first tried at the same heads: only the new head is gated again.
        self.assertEqual(sorted(runs.call_args_list[1].args[2]), [1, 2])
        self.assertEqual((result['result'], [r['result'] for r in result['earlier']]), ('success', ['failure']))
        self.assertIn('earlier train', local_ci.train_text(result))
        # Asked for named PRs, it runs once.
        with mock.patch.dict(os.environ, self.env), mock.patch.object(local_ci, 'run_train', return_value=first) as runs:
            local_ci.train('o/r', only=[1])
        self.assertEqual(runs.call_count, 1)


if __name__ == '__main__':
    unittest.main()
