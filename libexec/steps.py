"""The five commands in bin/ (sf#185: 57 bin/ files were too many) and the steps each runs, every step a script in this folder.

  ship     finish and merge a PR (sf#184; bin/ship has its own subcommands too)
  sdlc     the SDLC cycle: its check, page, AGENTS.md block, rule tables and the propose skill's helpers
  loop     the ticket loop's merge watch, the factory's status and setup, and a Pi step's token cost
  machine  this Mac: capacity, disk, worktrees and sessions
  harness  adapters per agent harness: AO patches, Pi skills, the agent's gh, the merge guard hook

Every step was its own bin/ command before; the old name is a thin alias in bin/ for one release: it prints its new form once on
stderr and runs the same script with the same arguments, so its output and exit code are unchanged. Runs on macOS's /usr/bin/python3
(3.9): launchd starts steps through it.
"""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# `<entry> <verb>` -> its script in libexec/. The verb is the old bin/ name, without the entry's own prefix (`ship-`, `sdlc-`).
ENTRIES = {
    'ship': {
        'merge': 'ship-merge',
        'publish': 'ship-publish',
        'pr-ready': 'pr-ready',
        'pr-rebase': 'pr-rebase',
        'report-review': 'report-review',
        'review-gate': 'review-gate',
        'review-page': 'review-page',
        'local-ci': 'local-ci',
        'ci-state': 'ci-state',
        'merge-button': 'merge-button',
        'gate-run': 'gate-run',
        'gate-census': 'gate-census',
        'gate-report': 'gate-report',
        'gate-postgres': 'gate-postgres',
        'ratchet': 'ratchet',
        'ui-references': 'ui-references',
        'ui-audit': 'ui-audit',
        'check-explainer': 'check-explainer',
        'train': 'ship-train',
        'preflight': 'ship-preflight',
        'handoff': 'ship-handoff',
    },
    'sdlc': {
        'check': 'sdlc-check',
        'page': 'sdlc-page',
        'sync': 'sdlc-sync',
        'rule-table': 'rule-table',
        'rule-inventory': 'rule-inventory',
        'find-prior-research': 'find-prior-research',
        'grill-log': 'grill-log',
        'file-tickets': 'file-tickets',
        'wayfinder-frontier': 'wayfinder-frontier',
        'skill-run': 'skill-run',
        'brief-ledger': 'brief-ledger',
        'reference-verdicts': 'reference-verdicts',
        'retro-check': 'retro-check',
    },
    'loop': {
        'merge-watch': 'merge-watch',
        'merge-events': 'merge-events',
        'factory-status': 'factory-status',
        'orchestrator-status': 'orchestrator-status',
        'factory-setup': 'factory-setup',
        'pi-cost': 'pi-cost',
    },
    'machine': {
        'capacity': 'capacity',
        'cleanup': 'cleanup',
        'disk-report': 'disk-report',
        'prune-worktrees': 'prune-worktrees',
        'worktree-sweep': 'worktree-sweep',
        'worktree-bootstrap': 'worktree-bootstrap',
        'reap-orphans': 'reap-orphans',
        'retire-idle': 'retire-idle',
        'session-archive': 'session-archive',
        'start-context': 'start-context',
    },
    'harness': {
        'ao-patch': 'ao-patch',
        'agent-skills': 'agent-skills',
        'gh-agent': 'gh-agent',
        'merge-guard': 'merge-guard',
    },
}
# Steps added after the rename have no old name in bin/.
NEW_STEPS = {
    'start-context',
    'gate-postgres',
    'train',
    'brief-ledger',
    'reference-verdicts',
    'preflight',
    'handoff',
    'pi-cost',
    'gate-report',
    'retro-check',
}
# Old bin/ name -> (entry, verb).
OLD_NAMES = {script: (entry, verb) for entry, verbs in ENTRIES.items() for verb, script in verbs.items() if verb not in NEW_STEPS}
# The ship steps sf#184 renamed; every other old name was renamed by sf#185. The alias's one line names the ticket.
RENAMED_IN_184 = set(ENTRIES['ship'].values()) - {'ui-audit'} - NEW_STEPS


def command(entry, verb):
    """The argv that runs `verb`'s script: a Python step under this interpreter (as `python3 bin/<old>` did), a shell step as itself."""
    script = HERE / ENTRIES[entry][verb]
    with script.open() as handle:
        first = handle.readline()
    return [sys.executable, str(script)] if 'python' in first else [str(script)]


def run(entry, verb, argv):
    """Replaces this process with `verb`'s script, so its output and exit code are the step's own."""
    cmd = command(entry, verb) + list(argv)
    os.execv(cmd[0], cmd)


# Steps that run detached from the session that starts them (libexec/shiprun.py, sf#231), whether started by their new or old name;
# gate-run detaches itself.
DETACHED = {'ship': {'merge', 'publish', 'local-ci', 'train'}}


def alias(old, argv):
    """bin/<old>: says its new form once on stderr, then runs the step."""
    entry, verb = OLD_NAMES[old]
    ticket = 'sf#184' if old in RENAMED_IN_184 else 'sf#185'
    print(f'{old}: renamed to `{entry} {verb}` ({ticket}); `bin/{old}` goes after one release.', file=sys.stderr, flush=True)
    if verb in DETACHED.get(entry, ()):
        import shiprun

        shiprun.detach(f'{entry} {verb}')
    run(entry, verb, argv)


def main(entry, doc, argv):
    """bin/<entry>: `--help` (or nothing) prints its one-screen help; `<verb> ARGS` runs the verb's step."""
    if not argv or argv[0] in ('-h', '--help', 'help'):
        print(doc.strip())
        sys.exit(0 if argv else 2)
    if argv[0] not in ENTRIES[entry]:
        sys.exit(f'{entry}: no step `{argv[0]}`; `{entry} --help` lists them.')
    run(entry, argv[0], argv[1:])
