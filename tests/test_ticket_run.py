"""The ticket run (sf#251), through its one seam: a real `durable-run ticket` run of procedures/ticket on a fixture repository, with fake
`gh`, `runpane`, `pi` and `claude` on a PATH that holds nothing else, asserting only what the owner sees: the run's result, the brief
the agent got, its argv, the outcome record and the status page."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DURABLE = ROOT / 'libexec' / 'durable-run'
UV = shutil.which('uv') or str(Path.home() / '.local/bin/uv')

GH = """\
#!{python}
import json, os, sys, time
from pathlib import Path
fixture = Path(os.environ['FAKE_DIR'])
with open(fixture / 'gh.log', 'a') as log:
    log.write(' '.join(sys.argv[1:]) + '\\n')
if sys.argv[1:3] == ['pr', 'list']:
    while (fixture / 'gh-hold').exists():
        time.sleep(0.1)
    print((fixture / 'prs.json').read_text())
elif sys.argv[1:3] == ['issue', 'view']:
    print(json.dumps({{'title': 'Make the widget', 'body': 'Build the widget, test first.', 'url': 'https://github.com/o/r/issues/7'}}))
else:
    sys.exit('fake gh: ' + ' '.join(sys.argv[1:]))
"""

# A fake runpane. `panes list` lists the owner's panes and the ones it adopted; `panes adopt` makes the ticket's Pane; `panels create`
# opens a tab: it keeps the brief it got, holds while tab-hold exists, and answers as `--wait` does, with the exit code in tab-exit (the
# report's state in report-state). pane-down makes every call fail as runpane does when the app is not running; pane-odd answers every
# call in a shape nothing reads.
RUNPANE = """\
#!{python}
import json, os, sys, time
from pathlib import Path
fixture = Path(os.environ['FAKE_DIR'])
args = sys.argv[1:]
with open(fixture / 'runpane.log', 'a') as log:
    log.write(json.dumps(args) + '\\n')
def opt(name):
    return args[args.index(name) + 1] if name in args else None
def load(name, default):
    path = fixture / name
    return json.loads(path.read_text()) if path.exists() else default
if (fixture / 'pane-down').exists():
    print(json.dumps({{'ok': False, 'error': {{'code': 'ENOENT', 'message': 'Could not connect to Pane daemon'}}}}))
    sys.exit(1)
if (fixture / 'pane-odd').exists():
    print(json.dumps({{'ok': True, 'data': 'three panes'}}))
    sys.exit(0)
if args[:2] == ['panes', 'list']:
    owner = [{{'id': 'p-1', 'name': 'nestle graph', 'branch': 'graph-124', 'worktreePath': '/elsewhere'}}]
    print(json.dumps({{'ok': True, 'panes': owner + load('adopted.json', [])}}))
elif args[:2] == ['repos', 'add']:
    (fixture / 'repo-added').write_text(opt('--path'))
    print(json.dumps({{'ok': True}}))
elif args[:2] == ['panes', 'adopt']:
    if not (fixture / 'repo-added').exists():
        print(json.dumps({{'ok': False, 'error': {{'code': 'REPO_NOT_FOUND', 'message': 'No saved repository ' + opt('--repo')}}}}))
        sys.exit(1)
    adopted = load('adopted.json', [])
    pane = {{'id': 'pane-' + str(len(adopted) + 7), 'name': opt('--name'), 'worktreePath': opt('--path')}}
    (fixture / 'adopted.json').write_text(json.dumps(adopted + [pane]))
    print(json.dumps({{'ok': True, 'pane': pane}}))
elif args[:2] == ['panels', 'list']:
    print(json.dumps({{'ok': True, 'panels': [tab for tab in load('tabs.json', []) if tab['pane'] == opt('--pane')]}}))
elif args[:2] == ['panels', 'create']:
    tabs = load('tabs.json', [])
    panel = 'panel-' + str(len(tabs) + 1)
    (fixture / 'tabs.json').write_text(json.dumps(tabs + [{{'id': panel, 'title': opt('--title'), 'pane': opt('--pane')}}]))
    brief = Path(opt('--initial-input-file')).read_text()
    (fixture / f'tab-brief-{{len(tabs)}}.txt').write_text(brief)
    while (fixture / 'tab-hold').exists():
        time.sleep(0.1)
    code = int((fixture / 'tab-exit').read_text()) if (fixture / 'tab-exit').exists() else 0
    state = (fixture / 'report-state').read_text() if (fixture / 'report-state').exists() else 'done'
    answer = {{'summary': 'widget built in a Pane tab', 'head': 'def5678'}}
    shown = {{
        0: {{'ok': True, 'outcome': 'report', 'panelId': panel, 'report': {{'state': state, 'summary': json.dumps(answer)}}}},
        3: {{'ok': False, 'outcome': 'missing', 'panelId': panel, 'message': 'the agent ended its turn without a report'}},
        4: {{'ok': False, 'outcome': 'blocked', 'panelId': panel, 'message': 'the agent waits on a prompt: Which colour?'}},
        5: {{'ok': False, 'outcome': 'exited', 'panelId': panel, 'message': 'the tab exited with 1'}},
        6: {{'ok': False, 'outcome': 'unknown', 'panelId': panel, 'message': 'the watch ended without an outcome'}},
        124: {{'ok': False, 'outcome': 'timeout', 'panelId': panel, 'message': 'no report within the timeout'}},
    }}.get(code, {{'ok': False, 'message': 'exit ' + str(code)}})
    print(json.dumps(shown))
    sys.exit(code)
else:
    sys.exit('fake runpane: ' + ' '.join(args))
"""

# A fake agent: it writes the brief and argv it got, waits while a hold file exists, and answers. `pi` answers as `pi -p --mode json`
# does (one JSON event per line, the reply in message_end), `claude` as `claude -p` does (plain text, the answer on its last line).
AGENT = """\
#!{python}
import json, os, sys, time
from pathlib import Path
fixture = Path(os.environ['FAKE_DIR'])
brief = sys.stdin.read()
name = Path(sys.argv[0]).name
count = len(list(fixture.glob('brief-*.txt')))
(fixture / f'brief-{{count}}.txt').write_text(brief)
with open(fixture / 'argv.jsonl', 'a') as log:
    log.write(json.dumps([name] + sys.argv[1:]) + '\\n')
while (fixture / 'hold').exists():
    time.sleep(0.1)
reply = 'Built it.\\n' + json.dumps({{'summary': 'widget built by ' + name, 'head': 'abc1234'}})
if name == 'pi':
    usage = {{'input': 1200, 'output': 300, 'cacheRead': 0, 'cacheWrite': 0, 'totalTokens': 1500, 'cost': {{'total': 0.0125}}}}
    message = {{'role': 'assistant', 'content': [{{'type': 'text', 'text': reply}}], 'model': 'fake-model', 'usage': usage}}
    print(json.dumps({{'type': 'session', 'id': 's-1'}}))
    print(json.dumps({{'type': 'message_end', 'message': message}}))
    print(json.dumps({{'type': 'agent_end', 'messages': [message]}}))
else:
    print(reply)
"""


def git(folder, *args):
    return subprocess.run(
        ['git', '-C', str(folder), '-c', 'user.email=t@t', '-c', 'user.name=t', *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@unittest.skipUnless(Path(UV).exists(), 'durable-run runs on uv')
class TicketRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.fake = self.tmp / 'fake'
        self.fake.mkdir()
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        # Only the fakes and the tools a run needs: the real gh, pi, claude and runpane must never be reached.
        for tool, source in (('git', shutil.which('git')), ('python3', sys.executable), ('uv', UV)):
            (self.bin / tool).symlink_to(source)
        for tool, text in (('gh', GH), ('runpane', RUNPANE), ('pi', AGENT), ('claude', AGENT)):
            self.tool(tool, text)

        # software-factory: the procedure and the agent config at commit A.
        self.sf = self.tmp / 'sf'
        (self.sf / 'procedures').mkdir(parents=True)
        (self.sf / 'libexec').mkdir()
        shutil.copytree(ROOT / 'procedures' / 'ticket', self.sf / 'procedures' / 'ticket')
        shutil.copy(ROOT / 'libexec' / 'durable-agents.json', self.sf / 'libexec' / 'durable-agents.json')
        git(self.sf, 'init', '-q')
        git(self.sf, 'add', '.')
        git(self.sf, 'commit', '-q', '-m', 'A')
        self.commit_a = git(self.sf, 'rev-parse', 'HEAD')

        # The project: its main checkout (dirty, on main) and worktrees, one of them nested inside the main checkout's folder.
        self.checkout = self.tmp / 'project'
        self.checkout.mkdir()
        git(self.checkout, 'init', '-q', '-b', 'main')
        (self.checkout / 'README.md').write_text('project\n')
        git(self.checkout, 'add', '.')
        git(self.checkout, 'commit', '-q', '-m', 'one')
        (self.checkout / 'wip.txt').write_text('owner WIP\n')
        self.work = self.tmp / 'project-ticket-7'
        git(self.checkout, 'worktree', 'add', '-q', '-b', 'ticket-7', str(self.work))
        (self.fake / 'prs.json').write_text(
            json.dumps(
                [
                    {
                        'number': 12,
                        'title': 'Nestle graph',
                        'headRefName': 'graph-124',
                        'body': 'Closes #3',
                        'closingIssuesReferences': [{'number': 3}],
                        'files': [{'path': 'src/graph.py'}],
                    },
                    {
                        'number': 13,
                        'title': 'The widget, first try',
                        'headRefName': 'ticket-7',
                        'body': 'Closes https://github.com/o/r/issues/7',
                        'closingIssuesReferences': [],
                        'files': [{'path': 'src/widget.py'}],
                    },
                ]
            )
        )

        self.env = {
            'PATH': str(self.bin),
            'HOME': os.environ['HOME'],
            'LANG': 'en_US.UTF-8',
            'DURABLE_DB': str(self.tmp / 'state' / 'runs.sqlite'),
            'DURABLE_WAIT': '60',
            'FAKE_DIR': str(self.fake),
            'SOFTWARE_FACTORY': str(self.sf),
        }
        self.workers = []

    def tearDown(self):
        for worker in self.workers:
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            worker.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def tool(self, name, text):
        path = self.bin / name
        path.write_text(text.format(python=sys.executable))
        path.chmod(0o755)

    def worker(self, env=None):
        worker = subprocess.Popen(
            [str(DURABLE), 'worker'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env or self.env, start_new_session=True
        )
        self.workers.append(worker)
        return worker

    def ticket(self, *extra, workdir=None, env=None):
        args = ['ticket', 'o/r#7', '--checkout', str(self.checkout), '--workdir', str(workdir or self.work), *extra]
        return subprocess.run([str(DURABLE), *args], check=False, capture_output=True, text=True, env=env or self.env, timeout=120)

    def briefs(self):
        return [path.read_text() for path in sorted(self.fake.glob('brief-*.txt'))]

    def argvs(self):
        path = self.fake / 'argv.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def tab_briefs(self):
        return [path.read_text() for path in sorted(self.fake.glob('tab-brief-*.txt'), key=lambda path: int(path.stem.rsplit('-', 1)[1]))]

    def pane_calls(self, *prefix):
        path = self.fake / 'runpane.log'
        calls = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [call for call in calls if call[: len(prefix)] == list(prefix)]

    def option(self, call, name):
        return call[call.index(name) + 1] if name in call else None

    def answer(self, run, data=None):
        args = ['answer', run]
        if data is not None:
            path = self.tmp / 'answer.json'
            path.write_text(json.dumps(data))
            args += ['--input', str(path)]
        return subprocess.run([str(DURABLE), *args], check=False, capture_output=True, text=True, env=self.env, timeout=120)

    def build_row(self, run):
        return next(row for row in self.outcome(run)['steps'] if row['step'] == 'build')

    def gh_calls(self, prefix):
        path = self.fake / 'gh.log'
        return [line for line in path.read_text().splitlines() if line.startswith(prefix)] if path.exists() else []

    def run_dir(self, run):
        return self.tmp / 'state' / 'runs' / run

    def outcome(self, run):
        return json.loads((self.run_dir(run) / 'outcome.json').read_text())

    def page(self, run):
        return (self.run_dir(run) / 'index.html').read_text()

    def wait_for(self, check, seconds=90):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if check():
                return
            time.sleep(0.2)
        self.fail('timed out')

    def test_with_pane_down_a_ticket_run_surveys_the_work_in_flight_and_briefs_one_headless_pi_agent(self):
        (self.fake / 'pane-down').touch()
        self.worker()
        done = self.ticket()
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        shown = json.loads(done.stdout)
        self.assertEqual(shown['status'], 'done')
        self.assertEqual(shown['result']['summary'], 'widget built by pi')
        run = shown['run_id']

        # Pi is the shipped default, run as `pi -p --mode json` with the build step's tool profile.
        [argv] = self.argvs()
        self.assertEqual(argv[:4], ['pi', '-p', '--mode', 'json'])
        self.assertIn('--tools', argv)
        self.assertIn('edit', argv[argv.index('--tools') + 1])

        # The brief carries the ticket and the whole survey: open PRs and their files, the main checkout's branch and dirty files,
        # the worktrees and the Pane panes.
        [brief] = self.briefs()
        for seen in ('Make the widget', '#12', 'graph-124', 'src/graph.py', 'wip.txt', 'main', str(self.work), 'Pane unreachable'):
            self.assertIn(seen, brief)

        outcome = self.outcome(run)
        self.assertEqual(outcome['outcome'], 'done')
        self.assertEqual(outcome['ticket'], 'o/r#7')
        self.assertEqual(outcome['sf_commit'], self.commit_a)
        steps = {row['step']: row for row in outcome['steps'] if row['state'] == 'finished'}
        self.assertEqual(list(steps), ['survey', 'build'])
        self.assertEqual(steps['build']['agent'], 'pi')
        self.assertEqual(steps['build']['tokens'], 1500)
        self.assertAlmostEqual(steps['build']['cost'], 0.0125)
        self.assertEqual(outcome['inflight']['prs'][0]['number'], 12)

        page = self.page(run)
        for seen in ('o/r#7', self.commit_a[:7], 'survey', 'build', 'pi', '1,500', 'graph-124', 'done'):
            self.assertIn(seen, page)

    def test_claude_is_the_fallback_when_pi_is_missing_and_DURABLE_AGENT_still_wins(self):
        (self.bin / 'pi').unlink()
        (self.fake / 'pane-down').touch()
        self.worker()
        done = self.ticket()
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        run = json.loads(done.stdout)['run_id']
        self.assertEqual(json.loads(done.stdout)['result']['summary'], 'widget built by claude')
        self.assertEqual(self.argvs()[0][:2], ['claude', '-p'])
        # Pane down never stops the survey: the brief says so.
        self.assertIn('Pane unreachable', self.briefs()[0])
        self.assertEqual(self.outcome(run)['steps'][-1]['agent'], 'claude')

        # DURABLE_AGENT, a JSON argv, overrides the config for every agent step.
        own = self.tmp / 'own-agent'
        own.write_text(AGENT.format(python=sys.executable))
        own.chmod(0o755)
        env = {**self.env, 'DURABLE_AGENT': json.dumps([str(own), '--flag'])}
        (self.fake / 'pane-down').unlink()
        (self.fake / 'pane-odd').touch()  # an answer the survey cannot read is a note, never a failed survey
        for worker in self.workers:
            os.killpg(worker.pid, signal.SIGKILL)
            worker.wait()
        self.workers = []
        self.worker(env=env)
        git(self.work, 'commit', '-q', '--allow-empty', '-m', 'next')
        again = self.ticket(env=env)
        self.assertEqual(again.returncode, 0, again.stderr + again.stdout)
        self.assertEqual(json.loads(again.stdout)['result']['summary'], 'widget built by own-agent')
        self.assertEqual(self.argvs()[-1], ['own-agent', '--flag'])
        self.assertIn('Pane answered in a shape the survey does not read', self.briefs()[-1])

    def test_a_pinned_run_resumes_after_its_worker_is_killed_and_a_newer_commit_changes_nothing(self):
        # The worker is killed in the survey, then again in the agent step (headless: Pane is down).
        (self.fake / 'pane-down').touch()
        (self.fake / 'gh-hold').touch()
        (self.fake / 'hold').touch()
        first = self.worker()
        started = self.ticket('--no-wait')
        self.assertEqual(started.returncode, 0, started.stderr)
        run = started.stdout.strip()
        self.wait_for(lambda: len(self.gh_calls('pr list')) == 1)
        os.killpg(first.pid, signal.SIGKILL)
        first.wait()

        # software-factory moves on: a new survey script and brief template at commit B. The run in flight keeps commit A.
        survey = self.sf / 'procedures' / 'ticket' / 'scripts' / 'survey.py'
        survey.write_text(survey.read_text().replace("'panes': pane['panes'],", "'panes': pane['panes'], 'from': 'commit B',"))
        (self.sf / 'procedures' / 'ticket' / 'assets' / 'build.md').write_text('NEW TEMPLATE\n')
        git(self.sf, 'commit', '-q', '-am', 'B')
        # A second start of the same ticket attaches to the run instead of starting another.
        again = self.ticket('--no-wait')
        self.assertEqual(again.stdout.strip(), run)

        (self.fake / 'gh-hold').unlink()
        second = self.worker()
        self.wait_for(lambda: len(self.briefs()) == 1)
        os.killpg(second.pid, signal.SIGKILL)
        second.wait()
        (self.fake / 'hold').unlink()
        self.worker()
        self.wait_for(lambda: (self.run_dir(run) / 'outcome.json').exists() and self.outcome(run)['outcome'] == 'done')

        briefs = self.briefs()
        self.assertEqual(len(briefs), 2)  # the cut-off agent step ran again
        self.assertEqual(len(self.gh_calls('pr list')), 2)  # the cut-off survey ran again, the finished one never
        for brief in briefs:
            self.assertNotIn('commit B', brief)
            self.assertNotIn('NEW TEMPLATE', brief)
        self.assertEqual(self.outcome(run)['sf_commit'], self.commit_a)

    def test_a_step_in_the_main_checkout_or_on_another_open_prs_branch_is_refused(self):
        self.worker()
        main = self.ticket(workdir=self.checkout)
        self.assertEqual(main.returncode, 1, main.stderr + main.stdout)
        shown = json.loads(main.stdout)
        self.assertEqual(shown['status'], 'refused')
        self.assertIn('main checkout', shown['error'])
        self.assertEqual(self.gh_calls('pr list'), [])
        self.assertEqual(self.outcome(shown['run_id'])['outcome'], 'refused')
        self.assertIn('refused', self.page(shown['run_id']))

        other = self.tmp / 'project-graph'
        git(self.checkout, 'worktree', 'add', '-q', '-b', 'graph-124', str(other))
        taken = self.ticket(workdir=other)
        self.assertEqual(taken.returncode, 1, taken.stderr + taken.stdout)
        self.assertIn('#12', json.loads(taken.stdout)['error'])
        self.assertEqual(self.briefs(), [])  # no agent ran

        # A worktree inside the main checkout's folder, on the branch of the ticket's own PR, is not the main checkout.
        nested = self.checkout / '.claude' / 'worktrees' / 'ticket-7b'
        git(self.checkout, 'worktree', 'add', '-q', str(nested), 'ticket-7', '--force')
        own = self.ticket(workdir=nested)
        self.assertEqual(own.returncode, 0, own.stderr + own.stdout)
        self.assertEqual(json.loads(own.stdout)['status'], 'done')

    def test_start_makes_one_pane_for_the_ticket_and_its_build_runs_as_a_watched_tab_in_it(self):
        self.worker()
        done = self.ticket()
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        shown = json.loads(done.stdout)
        self.assertEqual(shown['status'], 'done')
        self.assertEqual(shown['result'], {'summary': 'widget built in a Pane tab', 'head': 'def5678'})
        run = shown['run_id']

        # One Pane for the ticket: its own worktree adopted (the project registered with Pane first), never a new worktree.
        [added] = self.pane_calls('repos', 'add')
        self.assertEqual(self.option(added, '--path'), str(self.checkout))
        adopt = self.pane_calls('panes', 'adopt')[-1]
        self.assertEqual(json.loads((self.fake / 'adopted.json').read_text())[0]['id'], 'pane-7')
        self.assertEqual(self.option(adopt, '--path'), str(self.work))
        self.assertEqual(self.option(adopt, '--repo'), str(self.checkout))
        self.assertEqual(self.option(adopt, '--name'), 'o/r#7')
        # The build opens as a tab in it with Pi (no trust prompt) and the step's tool profile, and the driver waits on its report
        # with --wait and a timeout: an event, never a poll.
        [tab] = self.pane_calls('panels', 'create')
        self.assertEqual(self.option(tab, '--pane'), 'pane-7')
        self.assertIn('--wait', tab)
        self.assertEqual(self.option(tab, '--timeout'), '60m')
        self.assertEqual(self.option(tab, '--agent'), 'pi')
        command = self.option(tab, '--tool-command')
        self.assertTrue(command.startswith('pi --no-approve'), command)
        self.assertIn('edit', command)
        self.assertEqual(self.argvs(), [])  # no headless agent ran

        [brief] = self.tab_briefs()
        for seen in ('Make the widget', '#12', 'src/graph.py', 'wip.txt', 'nestle graph', 'runpane report --state done --summary-file'):
            self.assertIn(seen, brief)

        outcome = self.outcome(run)
        self.assertEqual(outcome['outcome'], 'done')
        self.assertEqual(outcome['pane'], 'pane-7')
        row = self.build_row(run)
        self.assertEqual((row['state'], row['via'], row['panel'], row['agent']), ('finished', 'pane', 'panel-1', 'pi'))
        page = self.page(run)
        for seen in ('pane-7', 'Pane tab', 'panel-1'):
            self.assertIn(seen, page)

        # The ticket's next run finds its Pane and opens another tab in it: still one Pane per ticket.
        git(self.work, 'commit', '-q', '--allow-empty', '-m', 'next')
        again = self.ticket()
        self.assertEqual(json.loads(again.stdout)['status'], 'done', again.stderr + again.stdout)
        self.assertEqual(len(json.loads((self.fake / 'adopted.json').read_text())), 1)
        self.assertEqual(len(self.pane_calls('panes', 'adopt')), 2)  # the first refused until the project was registered
        self.assertEqual([self.option(call, '--pane') for call in self.pane_calls('panels', 'create')], ['pane-7', 'pane-7'])

    def test_a_tabs_exit_code_maps_to_the_steps_result(self):
        self.worker()
        # exit -> (outcome, the build row's pane result, what the note says)
        cases = [
            (3, 'failed', 'failed', 'without a report'),
            (5, 'failed', 'failed', 'exited with 1'),
            (4, 'paused', 'owner', 'Which colour?'),
            (124, 'indeterminate', 'indeterminate', 'within the timeout'),
            (6, 'indeterminate', 'indeterminate', 'without an outcome'),
        ]
        for code, outcome, result, note in cases:
            with self.subTest(exit=code):
                (self.fake / 'tab-exit').write_text(str(code))
                git(self.work, 'commit', '-q', '--allow-empty', '-m', f'exit {code}')
                shown = self.ticket()
                self.assertEqual(shown.returncode, 0, shown.stderr + shown.stdout)
                self.assertIn(note, shown.stdout)
                self.assertIn(f'exit {code}', shown.stdout)
                self.assertIn('durable-run answer', shown.stdout)
                run = self.only_run()
                self.assertEqual(self.outcome(run)['outcome'], outcome)
                self.assertIn(note, self.outcome(run)['error'])
                row = self.build_row(run)
                self.assertEqual((row['pane'], row['exit'], row['panel']), (result, code, f'panel-{len(self.tab_briefs())}'))
                self.assertIn(outcome, self.page(run))

                # The owner answers: no input opens a fresh tab, which reports; the answer the tab gave ends the run.
                (self.fake / 'tab-exit').write_text('0')
                tabs = len(self.pane_calls('panels', 'create'))
                done = self.answer(run)
                self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
                self.assertEqual(json.loads(done.stdout)['result']['head'], 'def5678')
                self.assertEqual(len(self.pane_calls('panels', 'create')), tabs + 1)
                self.assertNotEqual(*[self.option(call, '--title') for call in self.pane_calls('panels', 'create')[-2:]])

        # A report of a failed or blocked state is not done, though the wait exits 0.
        (self.fake / 'report-state').write_text('blocked')
        git(self.work, 'commit', '-q', '--allow-empty', '-m', 'blocked report')
        shown = self.ticket()
        run = self.only_run()
        self.assertEqual(self.outcome(run)['outcome'], 'paused', shown.stdout)
        # The owner's own answer ends the step without another tab.
        tabs = len(self.pane_calls('panels', 'create'))
        done = self.answer(run, {'summary': 'owner finished it', 'head': 'fff0000'})
        self.assertEqual(json.loads(done.stdout)['result']['summary'], 'owner finished it', done.stderr + done.stdout)
        self.assertEqual(len(self.pane_calls('panels', 'create')), tabs)

    def only_run(self):
        """The run of the latest ticket start: the newest outcome record."""
        return max((self.tmp / 'state' / 'runs').iterdir(), key=lambda folder: (folder / 'outcome.json').stat().st_mtime).name

    def test_pane_down_runs_the_step_headless_with_the_same_brief(self):
        (self.fake / 'pane-down').touch()
        self.worker()
        done = self.ticket()
        self.assertEqual(json.loads(done.stdout)['result']['summary'], 'widget built by pi', done.stderr + done.stdout)
        run = json.loads(done.stdout)['run_id']
        self.assertEqual(self.pane_calls('panels', 'create'), [])
        row = self.build_row(run)
        self.assertEqual(row['via'], 'headless')
        self.assertIn('Pane unreachable', row['pane_note'])
        [headless] = self.briefs()

        (self.fake / 'pane-down').unlink()
        git(self.work, 'commit', '-q', '--allow-empty', '-m', 'next')
        self.ticket()
        [tab] = self.tab_briefs()
        # The same brief: the build template and the run handoff, in both.
        template = (ROOT / 'procedures' / 'ticket' / 'assets' / 'build.md').read_text().splitlines()[0]
        for brief in (headless, tab):
            self.assertIn(template, brief)
            self.assertIn('## Run handoff', brief)
            self.assertIn('Ticket o/r#7: Make the widget', brief)

    def test_a_restarted_worker_never_opens_a_second_tab_for_the_same_step(self):
        (self.fake / 'tab-hold').touch()
        first = self.worker()
        run = self.ticket('--no-wait').stdout.strip()
        self.wait_for(lambda: len(self.pane_calls('panels', 'create')) == 1)
        os.killpg(first.pid, signal.SIGKILL)
        first.wait()
        (self.fake / 'tab-hold').unlink()
        self.worker()
        # The tab the killed worker opened may still be working: the step pauses as indeterminate, naming it, instead of opening another.
        self.wait_for(lambda: (self.run_dir(run) / 'outcome.json').exists() and self.outcome(run)['outcome'] == 'indeterminate')
        self.assertEqual(len(self.pane_calls('panels', 'create')), 1)
        self.assertIn('panel-1', self.outcome(run)['error'])
        done = self.answer(run)
        self.assertEqual(json.loads(done.stdout)['status'], 'done', done.stderr + done.stdout)
        self.assertEqual(len(self.pane_calls('panels', 'create')), 2)


if __name__ == '__main__':
    unittest.main()
