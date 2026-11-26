"""The worker contract (docs/agents/worker-contract.md): the rules every worker follows (its own branch and one PR, the per-PR page,
the 3-answer card, how to ask, the person merging, never ending silently), kept in one doc. A brief states its task and ends with
one pointer line to that doc instead of repeating them.

    with_pointer(text) -> text   the brief with exactly one pointer line, at its end
    pointers(text) -> int        how many pointer lines a brief holds
    no_ops(text) -> [phrase]     the no-op phrases a brief or template still holds (a read-only ask or a reviewer's own step already
                                 changes nothing, so telling it so is noise)
"""

import re
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / 'docs' / 'agents' / 'worker-contract.md'
LEAD = 'Follow the worker contract:'
POINTER = f'{LEAD} {DOC}'

# An instruction to an agent that cannot change anything anyway: "change nothing" ending a clause. An answer label on the person's card
# ("Keep the report; change nothing now") is a choice, not an instruction, and stays.
NO_OPS = re.compile(
    r'read[- ]only,\s*change nothing|\bchanges? nothing(?=\s*[.;:,"\n]|$)|do not change anything|don\'t change anything|change nothing else',
    re.IGNORECASE,
)


def pointers(text):
    return sum(1 for line in (text or '').splitlines() if line.strip().startswith(LEAD))


def with_pointer(text):
    """The brief with any earlier pointer lines dropped and one pointer line last."""
    kept = [line for line in (text or '').rstrip().splitlines() if not line.strip().startswith(LEAD)]
    return '\n'.join(kept).rstrip() + '\n\n' + POINTER + '\n'


def no_ops(text):
    return [found.group(0) for found in NO_OPS.finditer(text or '')]
