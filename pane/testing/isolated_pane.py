"""An isolated Pane for tests (sf#286): Pane's headless daemon with its own PANE_DIR and HOME in a
throwaway folder, our profiles installed, and fake agents, so a profile run goes step by step with
no app, no window and none of the owner's Pane data, Sessions or approvals.

    with IsolatedPane() as pane:
        pane.install_profile(PROFILES / 'sf-ticket.profile.yaml')
        repo = pane.fixture_repo('fixture')
        run = pane.launch('sf-ticket', 'ticket 1', repo, script={'build': ['pushed']})
        run = pane.wait(run['id'], lambda r: r['state'] == 'asking')
        pane.answer(run, 'Merge')

Agent steps run `fake-agent` (`--harness fake --command fake=<path>`), which reports the outcomes
the test scripts for each step; `runpane ask` finds the fake `claude` in fakebin first on PATH.
Cards are answered with `runpane autopilot answer` as Autopilot's panel, which the isolated config turns on.
"""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SF_ROOT = HERE.parent.parent
PROFILES = SF_ROOT / 'pane' / 'profiles'
FAKE_AGENT = HERE / 'fake-agent'
FAKEBIN = HERE / 'fakebin'
PANE_APP = Path(os.environ.get('SF_PANE_APP', '/Applications/Pane.app/Contents/MacOS/Pane'))
READY_LINE = 'Headless host ready'
# Pane treats a caller whose panel id starts `__autopilot_panel_` as Autopilot (shared/autopilot).
AUTOPILOT_PANEL = '__autopilot_panel_sf-pane-test'


class PaneError(RuntimeError):
    pass


def pane_installed():
    return PANE_APP.is_file() and os.access(PANE_APP, os.X_OK)


class IsolatedPane:
    def __init__(self, env=None, ask_seconds=1):
        # A short root: Pane's sockets live under PANE_DIR, and a unix socket path has ~104 bytes.
        base = os.environ.get('PANE_SCRATCH_DIR') or None
        if base and len(base) > 40:
            base = None
        self.root = Path(tempfile.mkdtemp(prefix='sfp-', dir=base)).resolve()
        self.pane_dir = self.root / 'p'
        self.home = self.root / 'h'
        self.trace = self.root / 'trace'
        self.agent_log = self.root / 'agents'
        self.script_file = self.root / 'agent-script.json'
        self.ask_log = self.root / 'asks.jsonl'
        self.log_file = self.root / 'daemon.log'
        self.extra_env = dict(env or {})
        self.ask_seconds = ask_seconds
        self.process = None
        for folder in (self.pane_dir, self.home, self.trace, self.agent_log):
            folder.mkdir(parents=True)
        self.script_file.write_text('{}')
        config = {'profilesEnabled': True, 'autopilotEnabled': True}
        (self.pane_dir / 'config.json').write_text(json.dumps(config))

    # The daemon -----------------------------------------------------------------------------

    def env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith('PANE_')}
        env.update(
            {
                'PANE_DIR': str(self.pane_dir),
                'HOME': str(self.home),
                'PATH': f'{FAKEBIN}:{env.get("PATH", "/usr/bin:/bin")}',
                'SOFTWARE_FACTORY': str(SF_ROOT),
                'SF_PANE_TRACE': str(self.trace),
                'SF_FAKE_AGENT_LOG': str(self.agent_log),
                'SF_FAKE_AGENT_SCRIPT': str(self.script_file),
                'SF_FAKE_ASK_LOG': str(self.ask_log),
                'SF_FAKE_ASK_SECONDS': str(self.ask_seconds),
                'SF_PANE_PATH_PREFIX': str(FAKEBIN),
                'GIT_AUTHOR_NAME': 'sf-pane test',
                'GIT_AUTHOR_EMAIL': 'sf-pane@example.invalid',
                'GIT_COMMITTER_NAME': 'sf-pane test',
                'GIT_COMMITTER_EMAIL': 'sf-pane@example.invalid',
            }
        )
        env.update(self.extra_env)
        return env

    def start(self, timeout=90):
        if self.process and self.process.poll() is None:
            return
        offset = self.log_file.stat().st_size if self.log_file.exists() else 0
        log = open(self.log_file, 'a')  # noqa: SIM115 - the daemon writes to it until stop()
        self.process = subprocess.Popen(
            [str(PANE_APP), '--daemon-headless', '--pane-dir', str(self.pane_dir)],
            env=self.env(),
            cwd=self.root,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        log.close()
        self._until(lambda: READY_LINE in self.log_file.read_text(errors='replace')[offset:], timeout, 'the daemon to be ready')
        self._until(self._greenfield_ready, timeout, "greenfield's Agent Farm files")
        self.version = self.pane_version()

    @staticmethod
    def pane_version():
        """The Pane build the tests run on (Pane prints it for --version)."""
        done = subprocess.run([str(PANE_APP), '--version'], capture_output=True, text=True, timeout=60, check=False)
        return done.stdout.strip()

    def _greenfield_ready(self):
        listed = self.runpane('profiles', 'list', check=False)
        return any(p['name'] == 'greenfield' and p['valid'] for p in listed.get('profiles', []))

    def stop(self):
        """Stops the daemon and every tab it started (its process group)."""
        if not self.process or self.process.poll() is not None:
            return
        try:
            os.killpg(self.process.pid, signal.SIGTERM)
            self.process.wait(timeout=20)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.process.wait(timeout=10)

    def close(self):
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.close()

    # runpane --------------------------------------------------------------------------------

    def runpane_bin(self):
        return str(self.pane_dir / 'bin' / 'runpane')

    def runpane(self, *args, check=True, json_out=True, timeout=120, env=None):
        command = [self.runpane_bin(), *args] + (['--json'] if json_out else [])
        run_env = {**self.env(), **(env or {})}
        done = subprocess.run(command, env=run_env, capture_output=True, text=True, timeout=timeout, cwd=self.root)
        if not json_out:
            if check and done.returncode != 0:
                raise PaneError(f'{" ".join(args)} exited {done.returncode}: {done.stderr or done.stdout}')
            return done
        try:
            result = json.loads(done.stdout) if done.stdout.strip() else {}
        except json.JSONDecodeError as error:
            raise PaneError(f'{" ".join(args)} printed no JSON: {done.stdout!r} {done.stderr!r}') from error
        if check and (done.returncode != 0 or result.get('ok') is False):
            raise PaneError(f'{" ".join(args)} failed ({done.returncode}): {json.dumps(result)} {done.stderr}')
        return result

    # Profiles, repos and runs ---------------------------------------------------------------

    def install_profile(self, source, name=None):
        target = self.pane_dir / 'profiles' / (name or Path(source).name)
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(source, target)
        return target

    def profile(self, name):
        listed = self.runpane('profiles', 'list')
        return next(p for p in listed['profiles'] if p['name'] == name)

    def fixture_repo(self, name, files=None, branches=()):
        """A git repository with one commit on main and a bare `origin` holding main and `branches`, added to the isolated Pane."""
        path = self.root / name
        path.mkdir()
        for relative, text in (files or {'README.md': f'# {name}\n'}).items():
            (path / relative).write_text(text)
        origin = self.root / f'{name}-origin.git'
        for args in (['init', '-q', '-b', 'main'], ['add', '-A'], ['commit', '-q', '-m', 'init']):
            subprocess.run(['git', *args], cwd=path, env=self.env(), check=True)
        subprocess.run(['git', 'init', '-q', '--bare', str(origin)], check=True)
        subprocess.run(['git', 'remote', 'add', 'origin', str(origin)], cwd=path, check=True)
        for branch in ('main', *branches):
            subprocess.run(['git', 'push', '-q', 'origin', f'main:refs/heads/{branch}'], cwd=path, check=True)
        subprocess.run(['git', 'fetch', '-q', 'origin'], cwd=path, check=True)
        self.runpane('repos', 'add', '--path', str(path), '--name', name, '--yes')
        return name

    def script(self, outcomes):
        """What the fake agent reports at each visit of each step: {"<step>": ["<outcome>", ...]}."""
        self.script_file.write_text(json.dumps(outcomes))

    def launch(self, profile, prompt, repo, session=None, script=None):
        if script is not None:
            self.script(script)
        args = ['profiles', 'launch', profile, '--prompt', prompt, '--repo', repo]
        if session:
            args += ['--session', session]
        args += ['--harness', 'fake', '--command', f'fake={FAKE_AGENT}', '--yes']
        return self.runpane(*args)['run']

    def runs(self):
        return self.runpane('profiles', 'runs')['runs']

    def run(self, run_id):
        return next(r for r in self.runs() if r['id'] == run_id)

    def wait(self, run_id, until, timeout=90, what='the run'):
        found = {}

        def check():
            found['run'] = self.run(run_id)
            return until(found['run'])

        self._until(check, timeout, what, lambda: json.dumps(found.get('run'), indent=1))
        return found['run']

    def waiting_on(self, run_id, step, timeout=90):
        """Waits until the run is at `step`'s card, and returns the run."""
        return self.wait(
            run_id,
            lambda r: r['step'] == step and r['wait'].get('kind') == 'card' and r['wait'].get('approvalId'),
            timeout,
            f'the card at {step}',
        )

    def answer(self, run, choice=None, text=None):
        """Answers the run's card as the owner would in Approvals. runpane has no command for the person's
        answer, so the test speaks as Autopilot's panel (`autopilot answer` takes only Autopilot), which the
        isolated config turns on; the run records the answer `by: you`, as a click does."""
        card = run['wait']['approvalId']
        args = ['autopilot', 'answer', card]
        args += ['--choice', choice] if choice is not None else ['--text', text]
        return self.runpane(*args, '--because', 'isolated-Pane test', env={'PANE_PANEL_ID': AUTOPILOT_PANEL})

    def session_dir(self, run):
        return self.pane_dir / 'sessions' / run['sessionId']

    def steps(self, run):
        return [(entry['step'], entry.get('took')) for entry in run['history']]

    def briefs(self):
        return {p.name: p.read_text() for p in sorted(self.agent_log.glob('*.brief.txt'))}

    @staticmethod
    def _until(check, timeout, what, detail=lambda: ''):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if check():
                return
            time.sleep(0.5)
        raise PaneError(f'Timed out after {timeout}s waiting for {what}. {detail()}')
