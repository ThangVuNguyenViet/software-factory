"""The steps `bin/ship <verb>` runs (sf#184), from the five commands' one table in steps.py (sf#185). bin/ship, its old names in bin/
and the tests read them here."""

import steps

HERE = steps.HERE
STEPS = steps.ENTRIES['ship']
NEW_STEPS = steps.NEW_STEPS
OLD_NAMES = {script: verb for verb, script in STEPS.items() if verb not in NEW_STEPS}
alias = steps.alias


def command(verb):
    return steps.command('ship', verb)


def run(verb, argv):
    steps.run('ship', verb, argv)


# Steps that run detached from the session that starts them, as `bin/ship` runs them (libexec/shiprun.py); gate-run detaches itself.
DETACHED = steps.DETACHED['ship']
