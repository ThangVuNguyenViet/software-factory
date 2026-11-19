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

RUNPANE = """\
#!{python}
import json, os, sys
from pathlib import Path
fixture = Path(os.environ['FAKE_DIR'])
if (fixture / 'pane-odd').exists():
    print(json.dumps({{'ok': True, 'data': 'three panes'}}))
    sys.exit(0)
if (fixture / 'pane-down').exists():
    print(json.dumps({{'ok': False, 'error': {{'code': 'ENOENT', 'message': 'Could not connect to Pane daemon'}}}}))
    sys.exit(1)
print(json.dumps({{'ok': True, 'panes': [{{'id': 'p-1', 'name': 'nestle graph', 'branch': 'graph-124'}}]}}))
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
        # The project's one config (sf#257): the gate and the UI globs, no agent overrides.
        (self.checkout / 'ship.json').write_text(json.dumps({'gate': 'true', 'ui': {'globs': ['src/**']}}))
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

    def test_a_ticket_run_surveys_the_work_in_flight_and_briefs_one_headless_pi_agent(self):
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
        for seen in ('Make the widget', '#12', 'graph-124', 'src/graph.py', 'wip.txt', 'main', str(self.work), 'nestle graph'):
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
        # The worker is killed in the survey, then again in the agent step.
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

    def test_the_projects_config_picks_the_agent_and_model_of_a_step_and_keeps_its_tools(self):
        (self.work / 'ship.json').write_text(
            json.dumps({'gate': 'true', 'ui': {'globs': []}, 'agents': {'build': {'agents': ['claude'], 'model': 'model-7'}}})
        )
        self.worker()
        done = self.ticket()
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertEqual(json.loads(done.stdout)['result']['summary'], 'widget built by claude')
        [argv] = self.argvs()
        self.assertEqual(argv[:2], ['claude', '-p'])
        self.assertEqual(argv[argv.index('--model') + 1], 'model-7')
        self.assertIn('Write', argv[argv.index('--allowedTools') + 1], 'the build step keeps its own tool profile')
        run = json.loads(done.stdout)['run_id']
        self.assertEqual(self.outcome(run)['steps'][-1]['model'], 'model-7')

    def test_a_misconfigured_project_fails_at_start_and_no_run_begins(self):
        (self.work / 'ship.json').write_text(json.dumps({'gate': 'true', 'agents': {'build': {'agents': ['codex'], 'tools': 'build'}}}))
        self.worker()
        done = self.ticket()
        self.assertEqual(done.returncode, 1, done.stderr + done.stdout)
        for said in ('ship.json has no ui.globs', 'agents.build names agent codex', 'agents.build.tools'):
            self.assertIn(said, done.stderr)
        self.assertEqual(done.stdout, '')
        self.assertEqual(self.gh_calls('pr list'), [])
        self.assertEqual(self.briefs(), [])
        self.assertFalse((self.tmp / 'state' / 'runs').exists())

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


if __name__ == '__main__':
    unittest.main()
