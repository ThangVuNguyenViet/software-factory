"""Every worker is Pi (owner, 2026-11-26, sf#415): 8 Claude Code workers were started in one day and the rule is that a worker is never
Claude Code or Codex. One guard every launch door calls before it asks runpane:

    require(args)   raises NotPi when a `profiles launch`, `panes create`, `panels create` or `agents start` names an agent or harness
                    other than pi (--agent, --harness, --agent-harness <agent>=<cli>, each as `--x v` or `--x=v`), else returns.

`runpane ask` is a one-shot reviewer, not a worker, and passes. Doors: pane/workers.launch, loop/scripts/harness.Pane.call and the PATH
shim pane/shim/runpane (installed by pane/setup install) that an orchestrator's own runpane calls go through. Parses on Python 3.9.
"""

LAUNCHES = {('profiles', 'launch'), ('panes', 'create'), ('panels', 'create'), ('agents', 'start')}
FLAGS = ('--agent', '--harness', '--agent-harness')


class NotPi(Exception):
    pass


def chosen(args):
    """Every (flag, cli) the arguments name; an --agent-harness value `agent=cli/model` counts as its cli."""
    found = []
    args = list(args)
    for i, arg in enumerate(args):
        flag, eq, value = arg.partition('=')
        if flag not in FLAGS:
            continue
        if not eq:
            value = args[i + 1] if i + 1 < len(args) else ''
        if flag == '--agent-harness' and '=' in value:
            value = value.split('=', 1)[1]
        found.append((flag, value))
    return found


def require(args):
    args = list(args)
    if tuple(args[:2]) not in LAUNCHES:
        return
    for flag, value in chosen(args):
        cli = value.split('/', 1)[0].strip().lower()
        if cli != 'pi':
            raise NotPi(f'refused: every worker is Pi, and {flag} {value} is not (owner, 2026-11-26, sf#415); launch with --agent pi')
