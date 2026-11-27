"""Every worker is Pi (person, 2026-11-26, sf#415): eight Claude Code workers were started on one day; the rule is Pi, never Claude
Code or Codex.

pane/pi_only.py is the one guard: a runpane call that starts a worker (`panes create`, `panels create`, `agents start`, `profiles
launch`, `loops create`) naming an agent other than pi (--agent, --harness, --agent-harness, --command, --tool-command, --from-json)
is refused with a clear error before Pane is asked. pane/workers.py launch, loop/scripts/harness.py (Pane.call) and the runpane shim
that pane/setup install puts on PATH for orchestrators all call it. Its lint fails a profile whose agent runs on another CLI and a
profile, prompt or brief that tells a worker to start on one. runpane is a fake that logs; no network, no Pane."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))
import harness
import pi_only
import proposals
import workers

SETUP = ROOT / 'pane' / 'setup'

FAKE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    with open(os.environ['FAKE_LOG'], 'a') as out:
        out.write(json.dumps(sys.argv[1:]) + '\\n')
    data = sys.stdin.read() if '-' in sys.argv[1:] else ''
    if data:
        with open(os.environ['FAKE_LOG'] + '.stdin', 'w') as out:
            out.write(data)
    if sys.argv[1:3] == ['profiles', 'launch']:
        print(json.dumps({'ok': True, 'run': {'id': 'run-1', 'paneId': 'pane-7', 'sessionId': 'sess-1'}}))
    elif sys.argv[1:3] == ['profiles', 'runs']:
        print(json.dumps({'runs': []}))
    else:
        print(json.dumps({'ok': True}))
""")


class Fake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'real' / 'runpane'
        self.bin.parent.mkdir()
        self.bin.write_text(FAKE)
        self.bin.chmod(0o755)
        self.log = self.root / 'log'
        env = mock.patch.dict(os.environ, {'FAKE_LOG': str(self.log), 'SF_APPROVALS_DIR': str(self.root / 'approvals')})
        env.start()
        self.addCleanup(env.stop)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []


class Guard(unittest.TestCase):
    """The acceptance: launch with --agent claude is refused; pi passes."""

    def refused(self, *args):
        found = pi_only.problem(list(args))
        self.assertTrue(found, f'{args} should be refused')
        self.assertIn('every worker is Pi', found)
        return found

    def test_every_start_command_naming_claude_or_codex_is_refused(self):
        self.refused('agents', 'start', '--repo', 'r', '--name', 'n', '--agent', 'claude', '--prompt', 'x', '--yes')
        self.refused('panes', 'create', '--repo', 'r', '--name', 'n', '--agent=codex')
        self.refused('panels', 'create', '--pane', 'p', '--agent', 'cursor', '--yes')
        self.refused('profiles', 'launch', 'sf-ticket', '--prompt', 'x', '--harness', 'claude/opus', '--yes')
        self.refused('profiles', 'launch', 'sf-ticket', '--prompt', 'x', '--agent-harness', 'implementer=codex', '--yes')
        self.refused('profiles', 'launch', 'sf-ticket', '--prompt', 'x', '--command', 'claude=claude --dangerously-skip-permissions')
        self.refused('loops', 'create', '--repo', 'r', '--name', 'n', '--cron', '0 * * * *', '--agent', 'claude', '--yes')
        self.refused('panes', 'create', '--repo', 'r', '--name', 'n', '--tool-command', 'claude --model opus')
        self.refused('panes', 'create', '--repo', 'r', '--name', 'n', '--tool-command', 'env FOO=1 /usr/local/bin/codex exec')

    def test_the_error_names_the_agent_and_the_way_to_start_pi(self):
        said = self.refused('agents', 'start', '--pane', 'p', '--agent', 'claude', '--prompt', 'x', '--yes')
        self.assertIn('claude', said)
        self.assertIn('--agent pi', said)
        self.assertIn('sf#415', said)

    def test_pi_and_calls_that_start_no_worker_pass(self):
        for args in (
            ['agents', 'start', '--pane', 'p', '--agent', 'pi', '--prompt', 'x', '--yes'],
            ['panes', 'create', '--repo', 'r', '--name', 'n', '--agent=pi'],
            ['profiles', 'launch', 'sf-ticket', '--prompt', 'run with --agent claude in the text', '--yes'],
            ['profiles', 'launch', 'sf-ticket', '--prompt', 'x', '--harness', 'pi/claude-opus-5-5', '--agent-harness', 'qa-lead=pi'],
            ['loops', 'create', '--repo', 'r', '--name', 'n', '--cron', '0 * * * *', '--tool-command', 'pi -p "go"'],
            ['panels', 'create', '--pane', 'p', '--tool-command', 'bash', '--yes'],
            ['ask', '--agent', 'claude', '--prompt', 'one read-only question'],
            ['profiles', 'runs'],
            ['agents', 'send', '--pane', 'p', '--text', '--agent claude', '--yes'],
        ):
            self.assertEqual(pi_only.problem(args), '', args)

    def test_a_from_json_request_is_read_for_its_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            request = Path(tmp) / 'r.json'
            request.write_text(json.dumps({'repo': 'r', 'name': 'n', 'agent': 'claude'}))
            self.refused('panes', 'create', '--from-json', str(request))
            request.write_text(json.dumps({'repo': 'r', 'name': 'n', 'agent': 'pi'}))
            self.assertEqual(pi_only.problem(['panes', 'create', '--from-json', str(request)]), '')
        self.assertTrue(pi_only.problem(['panes', 'create', '--from-json', '-'], stdin='{"agent": "codex"}'))

    def test_require_raises_not_pi(self):
        with self.assertRaises(pi_only.NotPi):
            pi_only.require(['agents', 'start', '--agent', 'claude'])
        pi_only.require(['agents', 'start', '--agent', 'pi'])


class WorkersLaunch(Fake):
    def approval(self, stream='o/r#1'):
        return {'approval': proposals.from_answer(stream, stream, 'yes', 'test', 'now', 'you', 'test')['id'], 'workstream': stream}

    def test_a_launch_on_claude_is_refused_before_pane_is_asked(self):
        with self.assertRaises(pi_only.NotPi) as refused:
            workers.launch(str(self.bin), 'sf-ticket', 'do it', extra=['--harness', 'claude'], **self.approval())
        self.assertIn('claude', str(refused.exception))
        self.assertEqual(self.calls(), [], 'runpane was never called')

    def test_a_launch_on_pi_goes_through(self):
        result, done = workers.launch(str(self.bin), 'sf-ticket', 'do it', extra=['--harness', 'pi'], **self.approval())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(result['run']['id'], 'run-1')


class LoopHarness(Fake):
    def test_the_loop_adapter_refuses_a_non_pi_start(self):
        pane = harness.Pane(binary=str(self.bin), folder=self.root / 'loop')
        with self.assertRaises(pi_only.NotPi):
            pane.call('agents', 'start', '--repo', 'r', '--name', 'n', '--agent', 'codex', '--prompt', 'x', '--yes')
        self.assertEqual(self.calls(), [])
        self.assertEqual(pane.call('profiles', 'runs', '--json').returncode, 0)


class Shim(Fake):
    """Orchestrators call runpane themselves: pane/setup install puts a runpane on PATH that refuses a non-Pi start."""

    def install(self):
        shims = self.root / 'shim'
        env = {**os.environ, 'PANE_DIR': str(self.root / 'pane'), 'SF_SHIM_DIR': str(shims), 'SF_RUNPANE': str(self.bin),
               'SF_PANE_PROFILES': str(self.root / 'no-profiles')}  # fmt: skip
        (self.root / 'no-profiles').mkdir()
        done = subprocess.run([sys.executable, str(SETUP), 'install'], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        shim = shims / 'runpane'
        self.assertTrue(os.access(shim, os.X_OK), done.stdout)
        self.assertIn(str(shim), done.stdout)
        return shim

    def run_shim(self, shim, *args, stdin=None):
        env = {**os.environ, 'PANE_RUNPANE_BIN': str(self.bin), 'PATH': f'{shim.parent}:{os.environ["PATH"]}'}
        return subprocess.run([str(shim), *args], env=env, input=stdin, capture_output=True, text=True, check=False)

    def test_the_shim_refuses_claude_and_never_reaches_pane(self):
        shim = self.install()
        done = self.run_shim(shim, 'agents', 'start', '--pane', 'p', '--agent', 'claude', '--prompt', 'x', '--yes')
        self.assertEqual(done.returncode, 2)
        self.assertIn('every worker is Pi', done.stderr)
        self.assertEqual(self.calls(), [])

    def test_the_shim_passes_pi_and_other_calls_to_the_real_runpane(self):
        shim = self.install()
        done = self.run_shim(shim, 'agents', 'start', '--pane', 'p', '--agent', 'pi', '--prompt', 'x', '--yes', '--json')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {'ok': True})
        done = self.run_shim(shim, 'profiles', 'runs', '--json')
        self.assertEqual(json.loads(done.stdout), {'runs': []})
        self.assertEqual([c[:2] for c in self.calls()], [['agents', 'start'], ['profiles', 'runs']])

    def test_the_shim_reads_a_from_json_request_on_stdin_and_still_hands_it_on(self):
        shim = self.install()
        refused = self.run_shim(shim, 'panes', 'create', '--from-json', '-', stdin='{"agent": "claude"}')
        self.assertEqual(refused.returncode, 2)
        passed = self.run_shim(shim, 'panes', 'create', '--from-json', '-', stdin='{"agent": "pi"}')
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(Path(str(self.log) + '.stdin').read_text(), '{"agent": "pi"}')

    def test_the_shim_skips_itself_when_pane_names_it_as_the_runpane(self):
        shim = self.install()
        env = {**os.environ, 'PANE_RUNPANE_BIN': str(shim), 'PATH': f'{shim.parent}:{self.bin.parent}:{os.environ["PATH"]}'}
        done = subprocess.run([str(shim), 'profiles', 'runs'], env=env, capture_output=True, text=True, check=False, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls(), [['profiles', 'runs']])


PI_PROFILE = textwrap.dedent("""\
    format: pane-profile/1
    name: demo
    extends: greenfield@^1.0
    agents:
      planner: null
      implementer:
        runs: pi/claude-sonnet-5-5
      reviewer: { runs: pi, effort: high }
    flow:
      start: build
      build: { agent: implementer, outcomes: { done: end } }
      check: { agent: reviewer, outcomes: { done: end } }
""")


class Lint(unittest.TestCase):
    """The acceptance: the lint catches a profile with harness claude."""

    def test_a_profile_whose_agents_all_run_pi_passes(self):
        self.assertEqual(pi_only.profile_problems(PI_PROFILE), [])

    def test_an_agent_on_claude_fails(self):
        found = pi_only.profile_problems(PI_PROFILE.replace('runs: pi/claude-sonnet-5-5', 'runs: claude/sonnet'))
        self.assertEqual(len(found), 1, found)
        self.assertIn('implementer', found[0])
        self.assertIn('claude', found[0])

    def test_a_harness_key_naming_claude_fails(self):
        found = pi_only.profile_problems(PI_PROFILE.replace('name: demo\n', 'name: demo\nharness: claude\n'))
        self.assertTrue(any('harness' in f for f in found), found)

    def test_an_agent_with_no_runs_or_one_only_the_base_profile_declares_fails(self):
        found = pi_only.profile_problems(PI_PROFILE.replace('  reviewer: { runs: pi, effort: high }\n', '  reviewer: { effort: high }\n'))
        self.assertTrue(any('reviewer' in f for f in found), found)
        inherited = PI_PROFILE + '  qa: { agent: qa-lead, outcomes: { done: end } }\n'
        self.assertTrue(any('qa-lead' in f for f in pi_only.profile_problems(inherited)))

    def test_a_brief_or_prompt_telling_a_worker_to_start_on_claude_or_codex_fails(self):
        for line in (
            'runpane profiles launch sf-ticket --prompt "x" --harness claude --yes',
            'Start it with `runpane agents start --pane p --agent codex --prompt "..." --yes`',
            'runpane profiles launch sf-ticket --agent-harness implementer=claude/opus --yes',
            'Use Claude Code as the worker harness.',
            '# Harness: the agents run on Claude by default',
        ):
            self.assertTrue(pi_only.text_problems(line), line)
        for line in (
            'runpane profiles launch <name> --prompt <text> --harness <cli[/model]> --yes',
            'runpane ask --agent claude --prompt "one question"',
            'runpane agents start --pane p --agent pi --prompt "x" --yes',
            'reads: [agents/claude-pr-reviewer]',
        ):
            self.assertEqual(pi_only.text_problems(line), [], line)

    def test_the_repository_passes_its_own_lint(self):
        done = subprocess.run([sys.executable, str(ROOT / 'pane' / 'pi_only.py'), 'lint'], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_lint_fails_a_checkout_with_a_claude_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            profiles = Path(tmp) / 'pane' / 'profiles'
            profiles.mkdir(parents=True)
            (profiles / 'demo.profile.yaml').write_text(PI_PROFILE.replace('runs: pi/claude-sonnet-5-5', 'runs: claude/opus'))
            done = subprocess.run([sys.executable, str(ROOT / 'pane' / 'pi_only.py'), 'lint', '--root', tmp],
                                  capture_output=True, text=True, check=False)  # fmt: skip
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('pane/profiles/demo.profile.yaml', done.stdout)
        self.assertIn('implementer', done.stdout)


if __name__ == '__main__':
    unittest.main()
