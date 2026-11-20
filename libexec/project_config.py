"""A project's one config (sf#257, spec sf#248): its ship.json, extended for driven runs, and the check that a misconfigured project
fails at start, not mid-run. `sdlc-check --gate start` checks it on the project's default branch for a repository sdlc.json marks
`"driven": true`.

  steps | gate     the gate: a non-empty list of {name, run} steps, or one command (bin/ship reads either)
  ui.globs         the files that count as UI, a list of glob strings; [] says no file is UI here
  gateMode         absent, or "train" (bin/ship: the full gate waits for `ship train`)
  agents           per-agent overrides, {agent: {"harness": "<cli>"}}: the CLI that runs one of the sf-ticket profile's agents
                   (`runpane profiles launch sf-ticket --agent-harness <agent>=<cli>`). The agents are the ones the steps of
                   pane/profiles/sf-ticket.profile.yaml name; the steps, their order and their tools stay software-factory's.

Every other key (ci, design, localCi, review, ...) belongs to the tools that read it and is not checked here.
"""

import json
import re
from pathlib import Path

GATE_MODES = ('train',)
OVERRIDES = ('harness',)
PROFILE = Path('pane') / 'profiles' / 'sf-ticket.profile.yaml'
# A flow step names its agent as `{ agent: implementer, ...`; the profile is read as text, since sdlc-check runs on plain python3.
STEP_AGENT = re.compile(r'[{,]\s*agent:\s*([A-Za-z][\w-]*)')


def profile_agents(root):
    """The agents the steps of the sf-ticket profile under root run, in the order the profile names them."""
    found = []
    for name in STEP_AGENT.findall((Path(root) / PROFILE).read_text()):
        if name not in found:
            found.append(name)
    return found


def strings(value):
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def problems(config, root):
    """What the project config lacks or gets wrong, each in plain words; [] when a run may start. root is software-factory's tree whose
    sf-ticket profile the overrides are checked against."""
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
        return out + ['ship.json agents is not an object of {agent: {"harness"}}']
    known = profile_agents(root)
    for agent, override in overrides.items():
        if agent not in known:
            out.append(f'ship.json agents.{agent} is not an agent of the sf-ticket profile ({", ".join(known)})')
            continue
        if not isinstance(override, dict):
            out.append(f'ship.json agents.{agent} is not an object')
            continue
        for key in sorted(set(override) - set(OVERRIDES)):
            out.append(
                f"ship.json agents.{agent}.{key}: a project sets only the harness; the steps and their order stay software-factory's"
            )
        harness = override.get('harness')
        if harness is not None and not (isinstance(harness, str) and harness.strip()):
            out.append(f'ship.json agents.{agent}.harness is not a CLI name')
    return out


def overrides(config):
    """{agent: {harness}} the project set, only that key: what a launch passes as `--agent-harness <agent>=<cli>`."""
    return {
        agent: {key: value for key, value in override.items() if key in OVERRIDES}
        for agent, override in ((config or {}).get('agents') or {}).items()
        if isinstance(override, dict)
    }
