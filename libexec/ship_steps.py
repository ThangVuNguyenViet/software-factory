"""The steps `bin/ship <verb>` runs, each a script in this folder (sf#184: one ship command instead of 16 in bin/).

Every step was its own bin/ command before; the old name is a thin alias in bin/ for one release: it prints its new form once on
stderr and runs the same script with the same arguments, so its output and exit code are unchanged. Runs on macOS's /usr/bin/python3
(3.9): launchd starts the Merge button through it.
"""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# `ship <verb>` -> its script in libexec/. The verb is the old bin/ name without its `ship-` prefix.
STEPS = {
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
    'gate-postgres': 'gate-postgres',
    'ratchet': 'ratchet',
    'ui-references': 'ui-references',
    'check-explainer': 'check-explainer',
    'train': 'ship-train',
}
# Steps added after the rename have no old name in bin/.
NEW_STEPS = {'gate-postgres', 'train'}
OLD_NAMES = {script: verb for verb, script in STEPS.items() if verb not in NEW_STEPS}


def command(verb):
    """The argv that runs `verb`'s script: a Python step under this interpreter (as `python3 bin/<old>` did), a shell step as itself."""
    script = HERE / STEPS[verb]
    with script.open() as handle:
        first = handle.readline()
    return [sys.executable, str(script)] if 'python' in first else [str(script)]


def run(verb, argv):
    """Replaces this process with `verb`'s script, so its output and exit code are the step's own."""
    cmd = command(verb) + list(argv)
    os.execv(cmd[0], cmd)


# Steps that run detached from the session that starts them, as `bin/ship` runs them (bin/shiprun.py); gate-run detaches itself.
DETACHED = {'merge', 'publish', 'local-ci', 'train'}


def alias(old, argv):
    """bin/<old>: says its new form once on stderr, then runs the step."""
    verb = OLD_NAMES[old]
    print(f'{old}: renamed to `ship {verb}` (sf#184); `bin/{old}` goes after one release.', file=sys.stderr, flush=True)
    if verb in DETACHED:
        sys.path.insert(0, str(HERE.parent / 'bin'))
        import shiprun

        shiprun.detach(f'ship {verb}')
    run(verb, argv)
