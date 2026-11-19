"""A project's one config (sf#257, spec sf#248): its ship.json, extended for driven runs, and the check that a misconfigured project
fails at start, not mid-run. `sdlc-check --gate start` checks it on the project's default branch for a repository sdlc.json marks
`"driven": true`; `durable-run ticket` checks the run's worktree before a run is queued.

  steps | gate     the gate: a non-empty list of {name, run} steps, or one command (bin/ship reads either)
  ui.globs         the files that count as UI, a list of glob strings; [] says no file is UI here
  gateMode         absent, or "train" (bin/ship: the full gate waits for `ship train`)
  agents           per-step overrides, {step: {"agents": [names], "model": "<model>"}}: which agents may run the step, in order, and
                   its model. A step is one with an `agent` block in a procedure under procedures/; the agent names are the keys of
                   libexec/durable-agents.json. The steps, their order, tool profiles and time caps stay software-factory's.

Every other key (ci, design, localCi, review, ...) belongs to the tools that read it and is not checked here.
"""

import json
import re
from pathlib import Path

GATE_MODES = ('train',)
OVERRIDES = ('agents', 'model')
# The procedure is the skill's fenced yaml block (libexec/durable-run load_procedure); its steps are read by indentation, with no yaml
# library, since sdlc-check runs on plain python3.
PROCEDURE = re.compile(r'```yaml\n(.*?)\n```', re.DOTALL)
STEP = re.compile(r'^  - name:\s*(\S+)\s*$')
AGENT_BLOCK = re.compile(r'^    agent:')


def agent_steps(root):
    """The step names of every procedure under root/procedures whose step has an `agent` block: the steps a project may tune."""
    found = set()
    for skill in sorted(Path(root).glob('procedures/*/SKILL.md')):
        block = PROCEDURE.search(skill.read_text())
        step = None
        for line in (block.group(1) if block else '').splitlines():
            named = STEP.match(line)
            if named:
                step = named.group(1)
            elif step and AGENT_BLOCK.match(line):
                found.add(step)
    return found


def agent_names(root):
    """The agents libexec/durable-agents.json knows, in its order."""
    config = json.loads((Path(root) / 'libexec' / 'durable-agents.json').read_text())
    return list(config['agents'])


def strings(value):
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def problems(config, root):
    """What the project config lacks or gets wrong, each in plain words; [] when a run may start. root is software-factory's tree (the
    main checkout, or a run's pin) whose procedures and agent config the overrides are checked against."""
    if not isinstance(config, dict):
        return ['ship.json is not a JSON object']
    out = []
    steps, gate = config.get('steps'), config.get('gate')
    gate_steps = isinstance(steps, list) and steps and all(isinstance(s, dict) and s.get('name') and s.get('run') for s in steps)
    if not gate_steps and not (isinstance(gate, str) and gate.strip()):
        out.append('ship.json names no gate: add "steps" ([{"name", "run"}]) or "gate" (one command)')
    ui = config.get('ui')
    if not isinstance(ui, dict) or 'globs' not in ui:
        out.append('ship.json has no ui.globs: list the files that count as UI ([] when none do)')
    elif not (ui['globs'] == [] or strings(ui['globs'])):
        out.append('ship.json ui.globs is not a list of glob strings')
    if 'gateMode' in config and config['gateMode'] not in GATE_MODES:
        out.append(f'ship.json gateMode is {json.dumps(config["gateMode"])}: leave it out, or use {" or ".join(GATE_MODES)}')
    overrides = config.get('agents')
    if overrides is None:
        return out
    if not isinstance(overrides, dict):
        return out + ['ship.json agents is not an object of {step: {"agents", "model"}}']
    known_steps, known_agents = agent_steps(root), agent_names(root)
    for step, override in overrides.items():
        if step not in known_steps:
            out.append(f'ship.json agents.{step} is not an agent step (software-factory sets the steps: {", ".join(sorted(known_steps))})')
            continue
        if not isinstance(override, dict):
            out.append(f'ship.json agents.{step} is not an object')
            continue
        for key in sorted(set(override) - set(OVERRIDES)):
            out.append(
                f"ship.json agents.{step}.{key}: a project sets only agents and model; the steps and their order stay software-factory's"
            )
        names = override.get('agents')
        if names is not None and not (strings(names) and names):
            out.append(f'ship.json agents.{step}.agents is not a list of agent names')
        for name in names if strings(names) else []:
            if name not in known_agents:
                out.append(
                    f'ship.json agents.{step} names agent {name}, which libexec/durable-agents.json does not know ({", ".join(known_agents)})'
                )
        model = override.get('model')
        if model is not None and not (isinstance(model, str) and model.strip()):
            out.append(f'ship.json agents.{step}.model is not a model name')
    return out


def overrides(config):
    """{step: {agents, model}} the project set, only those keys: what a run merges over each step's own agent block."""
    return {
        step: {key: value for key, value in override.items() if key in OVERRIDES}
        for step, override in ((config or {}).get('agents') or {}).items()
        if isinstance(override, dict)
    }
