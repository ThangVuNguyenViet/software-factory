"""The Pane to-do a ticket's or batch's run belongs to, and what the steps attach to it (sf#344).

software-factory keeps no list of its own for the owner: a review page is attached to the to-do, and the to-do's review is the Accept
card. A run is not linked to its to-do by Pane yet, so the to-do is found by the ticket (or batch) reference in its title or summary; a
run with no such to-do attaches nothing and the profile's own cards stay the way the owner is asked.
"""

import re


def find(runpane, *keys):
    """The ref (T-n) of the open to-do whose title or summary names one of `keys`, or None. `runpane` is the step's own caller:
    runpane(*args) -> (json, process)."""
    wanted = [key for key in keys if key]
    listed, done = runpane('todos', 'list')
    if done.returncode != 0:
        return None
    for todo in listed.get('todos') or []:
        if todo.get('state') in ('done', 'dropped', 'archived'):
            continue
        text = f'{todo.get("title") or ""}\n{todo.get("summary") or ""}'
        if any(names(text, key) for key in wanted):
            return todo.get('ref')
    return None


def attach(runpane, todo, target, label):
    """Attaches `target` (a file or url) to the to-do; True when Pane took it. Never raises: a missing attachment is not a failed run."""
    if not todo:
        return False
    _, done = runpane('todos', 'attach', todo, str(target), '--label', label)
    return done.returncode == 0


def names(text, key):
    """True when `text` names `key` as a whole reference: o/r#7 is not named by o/r#70, nor Batch: b-1 by Batch: b-12."""
    return re.search(r'(?<![\w/#-])' + re.escape(key) + r'(?![\w-])', text) is not None
