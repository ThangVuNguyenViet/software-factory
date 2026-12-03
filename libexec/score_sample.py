"""Which merged PRs get a scoring worker (item 151): event-based, no timer, no model call, never refuses.

About 1 in 4 merged PRs (the PR number divisible by 4, so the choice is repeatable and needs no random draw), and always a PR whose owner answer was
Send back at any head (a review that sent work back). `instruction` is the one printed line `bin/ship merge` adds after a merge; the main session or GOD
then spawns the scorer worker (sdlc/roles/score.md). Nothing here starts a worker.
"""

import json
from pathlib import Path

EVERY = 4


def sent_back(repo, pr, ledger_root):
    """Whether any decision recorded for this PR (at any head) was Send back."""
    folder = Path(ledger_root) / 'decisions'
    slug = f'{repo.replace("/", "__")}#{pr}@'
    for file in folder.glob(f'{slug}*.json') if folder.is_dir() else []:
        try:
            if json.loads(file.read_text()).get('pick') == 'Send back':
                return True
        except (OSError, ValueError):
            continue
    return False


def reason(repo, pr, ledger_root):
    if sent_back(repo, pr, ledger_root):
        return 'the owner sent it back once'
    if int(pr) % EVERY == 0:
        return f'sampled, 1 in {EVERY}'
    return None


def instruction(repo, pr, head, ledger_root):
    """One line for the merge output, or '' when this PR is not sampled."""
    why = reason(repo, pr, ledger_root)
    if not why:
        return ''
    return (
        f'Score: {repo}#{pr} is picked for a scoring worker ({why}). The main session or GOD spawns it: sdlc/roles/score.md '
        f'(Sonnet, a grader that edits nothing; head {head[:9]}).'
    )
