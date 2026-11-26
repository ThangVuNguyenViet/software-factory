#!/usr/bin/env python3
"""Every worker is Pi (person, 2026-11-26, sf#415: eight Claude Code workers were started that day; every worker must be Pi, never
Claude Code or Codex). The one guard every software-factory start goes through, with no LLM in it:

    problem(args, stdin=None) -> str   why a runpane call is refused, '' when it may run. A call that starts a worker (`panes create`,
                                       `panels create`, `agents start`, `profiles launch`, `loops create`) is refused when it names
                                       an agent other than pi: --agent, --harness and --agent-harness (cli[/model]), --command
                                       (<cli>=<command>), --tool-command (its program), --from-json (the request's agent)
    require(args, stdin=None)          raises NotPi with that reason; pane/workers.py launch and loop/scripts/harness.py (Pane.call)
                                       call it before runpane
    profile_problems(text) -> [str]    a profile whose agent runs on another CLI (`runs:` not pi/...), declares no `runs:`, or is
                                       used by a step without being declared here (an `extends` base would pick its CLI), or a
                                       `harness:` key naming another CLI
    text_problems(text) -> [str]       a profile, prompt, brief or script that tells a worker to start on another CLI

    pi_only.py lint [--root <checkout>]   the lint over the checkout's files (a static ship.json step); exit 1 naming each line
    pi_only.py shim <runpane args>        the runpane orchestrators call: pane/setup install writes <PANE_DIR>/sf-bin/runpane, which
                                          runs this; a refused call exits 2 with the reason, anything else runs the real runpane
                                          ($SF_REAL_RUNPANE, else Pane's $PANE_RUNPANE_BIN, else the next runpane on PATH; never a
                                          shim). `runpane ask` is a one-shot read-only question, not a worker, and passes.
Parses on Python 3.9.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

PI = 'pi'
SHIM_MARK = 'software-factory pi-only runpane shim'
STARTS = {('panes', 'create'), ('panels', 'create'), ('agents', 'start'), ('profiles', 'launch'), ('loops', 'create')}
AGENT_PROGRAMS = {'claude', 'claude-code', 'codex', 'cursor', 'cursor-agent', 'opencode', 'gemini', 'aider', 'amp', 'droid'}
AGENT_FLAGS = ('--agent', '--harness', '--agent-harness', '--command', '--tool-command', '--from-json')
VALUE_FLAGS = {'--prompt', '--text', '--name', '--title', '--repo', '--session', '--pane', '--initial-input', '--cron', '--base',
               '--base-branch', '--branch', '--worktree-name', '--prompt-file', '--initial-input-file', '--pane-dir', '--todo',
               '--timeout', '--timeout-ms', '--attach', '--source'}  # fmt: skip
HOW = 'start it on Pi: --agent pi (a loop: --tool-command pi), --harness pi, or no --harness (the sf profiles run every agent on pi)'


class NotPi(ValueError):
    """A worker would start on an agent other than Pi."""


def cli_of(value):
    """The CLI of `cli[/model]`, lower case."""
    return str(value or '').strip().split('/', 1)[0].strip().lower()


def program_of(command):
    """The program a --tool-command runs, past `env` and VAR=value words."""
    try:
        words = shlex.split(command or '')
    except ValueError:
        words = (command or '').split()
    for word in words:
        if word == 'env' or re.match(r'^[A-Za-z_]\w*=', word) or word.startswith('-'):
            continue
        return Path(word).name.lower()
    return ''


def command_of(args):
    """(the two command words, the index after them), past leading global options."""
    i = 0
    while i < len(args) and args[i].startswith('-'):
        i += 2 if args[i] == '--pane-dir' else 1
    return tuple(args[i : i + 2]), i + 2


def options(args):
    """(flag, value) for each agent flag; values of other known flags are skipped, so a prompt never reads as a flag."""
    i = 0
    while i < len(args):
        word = args[i]
        flag, eq, value = word.partition('=')
        if flag in AGENT_FLAGS:
            if eq:
                yield flag, value
            elif i + 1 < len(args):
                yield flag, args[i + 1]
                i += 1
        elif not eq and word in VALUE_FLAGS:
            i += 1
        i += 1


def request_agents(text):
    """(field, cli) for each agent a --from-json request names."""
    try:
        request = json.loads(text or '')
    except ValueError:
        return []
    found = []
    for item in request if isinstance(request, list) else [request]:
        if not isinstance(item, dict):
            continue
        for key in ('agent', 'agentType', 'harness'):
            if isinstance(item.get(key), str):
                found.append((key, cli_of(item[key])))
        for key in ('toolCommand', 'tool_command'):
            if isinstance(item.get(key), str) and program_of(item[key]) in AGENT_PROGRAMS:
                found.append((key, program_of(item[key])))
        harnesses = item.get('agentHarness') or item.get('agent_harness')
        for agent, cli in harnesses.items() if isinstance(harnesses, dict) else []:
            found.append((f'agentHarness.{agent}', cli_of(cli)))
    return found


def refusal(command, flag, value, cli):
    return (f'refused: every worker is Pi (person, 2026-11-26, sf#415): `runpane {" ".join(command)}` would start {cli} '
            f'({flag} {value}); {HOW}')  # fmt: skip


def problem(args, stdin=None):
    """Why this runpane call is refused ('' when it may run). `stdin` is the request a `--from-json -` reads."""
    args = [str(a) for a in args]
    command, rest = command_of(args)
    if command not in STARTS:
        return ''
    for flag, value in options(args[rest:]):
        if flag in ('--agent', '--harness'):
            cli = cli_of(value)
        elif flag == '--agent-harness':
            cli = cli_of(value.partition('=')[2])
        elif flag == '--command':
            cli = cli_of(value.partition('=')[0])
        elif flag == '--tool-command':
            cli = program_of(value)
            if cli not in AGENT_PROGRAMS:
                continue
        else:
            if value == '-':
                text = stdin or ''
            else:
                try:
                    text = Path(value).read_text()
                except OSError:
                    continue
            for field, cli in request_agents(text):
                if cli != PI:
                    return refusal(command, f'--from-json {field}:', value, cli)
            continue
        if cli != PI:
            return refusal(command, flag, value, cli)
    return ''


def require(args, stdin=None):
    found = problem(args, stdin)
    if found:
        raise NotPi(found)


# The lint ------------------------------------------------------------------------------------------------------------------------

TOP = re.compile(r'^([A-Za-z_][\w-]*):\s*(.*?)\s*$')
AGENT_ENTRY = re.compile(r'^  ([A-Za-z_][\w-]*):\s*(.*?)\s*$')
RUNS = re.compile(r'(?:^|[{,\s])runs:\s*([^,}\s#]+)')
USES = re.compile(r'(?:^|[{,\s])agent:\s*([A-Za-z_][\w-]*)')
HARNESS_KEY = re.compile(r'^\s*harness:\s*([A-Za-z][\w./-]*)\s*$')


def profile_problems(text):
    """Every way this profile could start a worker on another CLI."""
    found, declared = [], {}
    lines = text.splitlines()
    section, current = None, None
    for line in lines:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        top = TOP.match(line)
        if top:
            section, current = top.group(1), None
            continue
        if section == 'agents':
            entry = AGENT_ENTRY.match(line)
            if entry:
                current = entry.group(1)
                value = entry.group(2).split(' #')[0].strip()
                declared[current] = None if value in ('null', '~') else RUNS.search(value).group(1) if RUNS.search(value) else ''
                continue
            if current and declared.get(current) == '':
                runs = RUNS.search(line)
                if runs:
                    declared[current] = runs.group(1)
    for agent, runs in declared.items():
        if runs is None:
            continue
        if not runs:
            found.append(f'agent {agent} declares no `runs:`, so its CLI is not pi by this file; give it `runs: pi/<model>` (sf#415)')
        elif cli_of(runs) != PI:
            found.append(f'agent {agent} runs on {cli_of(runs)} (`runs: {runs}`); every worker is Pi: `runs: pi/<model>` (sf#415)')
    for line in lines:
        if line.lstrip().startswith('#'):
            continue
        harness = HARNESS_KEY.match(line)
        if harness and cli_of(harness.group(1)) != PI:
            found.append(f'`harness: {harness.group(1)}` names {cli_of(harness.group(1))}; every worker is Pi (sf#415)')
        for used in USES.findall(line):
            if used not in declared:
                found.append(f'a step uses agent {used}, which this profile does not declare with `runs: pi/<model>` (sf#415)')
            elif declared[used] is None:
                found.append(f'a step uses agent {used}, which this profile sets to null (sf#415)')
    return list(dict.fromkeys(found))


CLI = r'([A-Za-z][\w.-]*)'
TEXT_RULES = (
    (re.compile(r'--harness[= ]' + CLI), 'starts a worker with --harness {0}'),
    (re.compile(r'--agent-harness[= ][\w-]+=' + CLI), 'starts a worker agent with --agent-harness ...={0}'),
    (re.compile(r'--command[= ]' + CLI + '='), 'starts a worker with --command {0}=...'),
    (
        re.compile(r'\b(?:panes create|panels create|agents start|loops create)\b[^\n]*?--agent[= ]' + CLI),
        'starts a worker with --agent {0}',
    ),
    (re.compile(r'^\s*runs:\s*' + CLI), 'runs an agent on {0}'),
    (re.compile(r'^\s*harness:\s*' + CLI + r'\s*$'), 'sets the harness to {0}'),
    (re.compile(r'\b(claude(?: code)?|codex|cursor|opencode)\s+(?:as|is)\s+the\s+worker', re.IGNORECASE), 'names {0} as the worker'),
    (re.compile(r'\bagents?\s+runs?\s+on\s+(claude|codex|cursor|opencode)\b', re.IGNORECASE), 'says the agents run on {0}'),
)


def text_problems(text):
    """`line N: ...` for each line that tells a worker to start on a CLI other than pi."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for pattern, said in TEXT_RULES:
            for match in pattern.finditer(line):
                if cli_of(match.group(1)) != PI:
                    found.append(f'line {number}: {said.format(match.group(1))}; every worker is Pi (sf#415): {line.strip()[:160]}')
    return found


SKIPPED = re.compile(r'^(?:tests/|docs/|plans/|research/|pane/testing/|node_modules/)|(?:^|/)test_[^/]*\.py$|\.test\.mjs$|(?:^|/)fixtures/')
TEXT_SUFFIXES = {'', '.py', '.md', '.yaml', '.yml', '.json', '.mjs', '.js', '.sh', '.txt', '.toml'}


def listed(root):
    done = subprocess.run(['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others', '--exclude-standard'],
                          capture_output=True, text=True, check=False)  # fmt: skip
    if done.returncode == 0:
        return sorted({p for p in done.stdout.split('\0') if p})
    return sorted(str(p.relative_to(root)) for p in Path(root).rglob('*') if p.is_file())


def lint(root):
    """`<path>: <problem>` for every file under root that would start a worker on another CLI."""
    root = Path(root)
    found = []
    for path in listed(root):
        if SKIPPED.search(path) or path == 'pane/pi_only.py' or Path(path).suffix not in TEXT_SUFFIXES:
            continue
        try:
            text = (root / path).read_text()
        except (OSError, UnicodeDecodeError):
            continue
        problems = text_problems(text)
        if path.endswith('.profile.yaml'):
            problems = profile_problems(text) + problems
        found += [f'{path}: {p}' for p in problems]
    return found


# The shim ------------------------------------------------------------------------------------------------------------------------


def is_shim(path):
    try:
        with open(path, 'rb') as file:
            return SHIM_MARK.encode() in file.read(4096)
    except OSError:
        return True


def real_runpane(env=None):
    env = os.environ if env is None else env
    candidates = [env.get('SF_REAL_RUNPANE'), env.get('PANE_RUNPANE_BIN')]
    candidates += [str(Path(d) / 'runpane') for d in (env.get('PATH') or '').split(os.pathsep) if d]
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK) and not is_shim(path):
            return path
    return None


def shim(args):
    stdin = None
    if '--from-json' in args and args[args.index('--from-json') + 1 : args.index('--from-json') + 2] == ['-']:
        stdin = sys.stdin.read()
    found = problem(args, stdin)
    if found:
        print(f'runpane: {found}', file=sys.stderr)
        return 2
    real = real_runpane()
    if not real:
        print('runpane: the Pi-only shim found no real runpane (set SF_REAL_RUNPANE or PANE_RUNPANE_BIN)', file=sys.stderr)
        return 127
    if stdin is None:
        os.execv(real, [real, *args])
    return subprocess.run([real, *args], input=stdin, text=True, check=False).returncode


def shim_script(python=None):
    """The runpane pane/setup install writes: it runs this file's shim with the call's arguments."""
    here = Path(__file__).resolve()
    return (f'#!/bin/sh\n# {SHIM_MARK} (sf#415), written by pane/setup install; every worker is Pi.\n'
            f'exec {shlex.quote(python or sys.executable)} {shlex.quote(str(here))} shim "$@"\n')  # fmt: skip


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['shim']:
        return shim(argv[1:])
    if argv[:1] == ['lint']:
        root = Path(argv[argv.index('--root') + 1]) if '--root' in argv else Path(__file__).resolve().parent.parent
        found = lint(root)
        for line in found:
            print(line)
        if not found:
            print('every worker is Pi: no profile, prompt or brief starts one on another CLI')
        return 1 if found else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
