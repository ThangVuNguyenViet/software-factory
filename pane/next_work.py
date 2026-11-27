"""A worker's recommended next work is a card, never a line in a report (owner, 2026-11-26): when a worker sees an improvement or a
next piece of work, it posts one Approvals card with 3 suggested answers, exactly one tagged recommended (pane/choices.py: never a
"Do what is recommended" label). It never writes a "Next steps" section, a follow-up list or a TODO in its summary.

    card(title, why, choices=None)        the card: "Next: <title>", refused unless its answers keep pane/choices.py
    propose_next(title, why, choices=None, ...)
                                          posts it once per title (a Session-wide ledger), through the orchestrator in a Pane
                                          Session and with notify elsewhere (review_card.ask_choices), and acts on the answer:
                                          ticket files a ticket labelled ready-for-agent, backlog one labelled needs-triage, drop
                                          files nothing. Returns {'key', 'posted', 'issue'}; a title already proposed is skipped
    template_problems(root)               every report or summary template with a next-steps section for the person
                                          (`pane/steps/next-work lint`, a static ship.json step)

The ledger is $SF_NEXT_WORK_LEDGER, else next-work.json in the Session folder ($PANE_SESSION_DIR), else in $PANE_DIR or ~/.pane. A
title is matched with its case, spacing and punctuation dropped. A card that reached nobody leaves no entry, so it can be posted
again. $SF_GH_BIN names gh (the tests use a fake). The module parses on Python 3.9.
"""

import fcntl
import json
import os
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path

import cards
import choices as pane_choices
import review_card

PREFIX = 'Next: '
TICKET, BACKLOG, DROP = 'ticket', 'backlog', 'drop'
DEFAULT = (
    (TICKET, 'File it as a ticket and start it now', 'A ticket labelled ready-for-agent: the ticket loop picks it up next.'),
    (BACKLOG, 'Add it to the backlog', 'A ticket labelled needs-triage: nothing starts it until you do.'),
    (DROP, 'Drop it', 'Nothing is filed, and the same idea is not proposed again.'),
)
LABELS = {TICKET: 'ready-for-agent', BACKLOG: 'needs-triage'}
LEDGER = 'next-work.json'


def card(title, why, choices=None):
    """choices: 3 to 5 of (key, label, detail), the first the recommended one, tagged as pane/choices.py asks. Default: ticket,
    backlog, drop."""
    choices = list(choices or DEFAULT)
    built = [{'key': k, 'label': pane_choices.recommend(label) if i == 0 else label, 'detail': d} for i, (k, label, d) in enumerate(choices)]
    if built:
        built[0]['recommended'] = True
    problem = review_card.answers_problem(built)
    if problem:
        raise review_card.BadCard(problem)
    if not str(title).strip():
        raise review_card.BadCard('a next-work card names the work in its title')
    return {'kind': 'next', 'title': cards.short(PREFIX + str(title).strip()), 'why': str(why).strip(), 'choices': built}


def same(title):
    """The dedupe key: the title with its case, spacing and punctuation dropped (and any "Next:" prefix)."""
    text = str(title).strip()
    text = text[len(PREFIX) :] if text.lower().startswith(PREFIX.lower()) else text
    return ' '.join(re.sub(r'[^\w\s]', ' ', text.lower()).split())


def ledger_path():
    given = os.environ.get('SF_NEXT_WORK_LEDGER')
    if given:
        return Path(given)
    folder = os.environ.get('PANE_SESSION_DIR') or os.environ.get('PANE_DIR') or Path.home() / '.pane'
    return Path(folder) / LEDGER


@contextmanager
def ledger():
    """The ledger, locked for the whole read and write, so two workers proposing the same idea at once post it once."""
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a+') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.seek(0)
        try:
            entries = json.loads(handle.read() or '{}')
        except ValueError:
            entries = {}
        yield entries
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps(entries, indent=1, sort_keys=True))


def gh_bin():
    return os.environ.get('SF_GH_BIN') or 'gh'


def file_ticket(repo, title, body, label):
    done = subprocess.run(
        [gh_bin(), 'issue', 'create', '--repo', repo, '--title', title, '--body', body, '--label', label],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise RuntimeError(f'gh issue create failed: {(done.stderr or done.stdout).strip()[-400:]}')
    return done.stdout.strip().splitlines()[-1] if done.stdout.strip() else ''


def propose_next(title, why, choices=None, *, repo=None, body='', folder=None, links=()):
    """Posts the next-work card once per title and acts on the answer. A duplicate returns posted False and asks nothing."""
    the_card = card(title, why, choices)
    key = same(title)
    with ledger() as entries:
        if key in entries:
            return {'key': entries[key].get('answer') or '', 'posted': False, 'issue': entries[key].get('issue') or ''}
        entries[key] = {'title': the_card['title'], 'state': 'asking', 'answer': ''}
    folder = Path(folder or os.environ.get('PANE_SCRATCH_DIR') or Path.cwd() / '.pane' / 'scratch')
    try:
        result, via = review_card.ask_choices(the_card, folder, links=links, status_name='next-work-status.json')
    except cards.Asked as asked:
        with ledger() as entries:  # a bare Pane's blocked report is the card: it went out, so it is never posted twice
            entries[key] = {'title': the_card['title'], 'state': 'asked', 'answer': '', 'via': 'report', 'issue': ''}
        return {'key': '', 'posted': True, 'issue': '', 'asked': str(asked)}
    except (cards.Unavailable, cards.Refused):
        with ledger() as entries:
            entries.pop(key, None)  # it reached nobody: the next call posts it again
        raise
    picked = review_card.answer_key(the_card, result)
    issue = ''
    if repo and picked in LABELS:
        text = (body or why).strip() + f'\n\nProposed on a next-work card; the person picked "{picked}".'
        issue = file_ticket(repo, str(title).strip(), text, LABELS[picked])
    with ledger() as entries:
        entries[key] = {'title': the_card['title'], 'state': 'answered', 'answer': picked, 'via': via, 'issue': issue,
                        'notes': cards.notes(result)}  # fmt: skip
    return {'key': picked, 'posted': True, 'issue': issue, 'result': result}


def once(key, the_card, folder, links=(), status_name='card-status.json'):
    """Posts any card (pane/choices.py rules) once per key, through the same ledger, lock and routes as propose_next (T-73: the
    over-budget alert reuses it, one card per run and step). Returns {'posted', 'key', 'asked'}; a key already in the ledger asks nothing."""
    with ledger() as entries:
        if key in entries:
            return {'key': entries[key].get('answer') or '', 'posted': False}
        entries[key] = {'title': the_card['title'], 'state': 'asking', 'answer': ''}
    try:
        result, via = review_card.ask_choices(the_card, folder, links=links, status_name=status_name)
    except cards.Asked as asked:
        with ledger() as entries:
            entries[key] = {'title': the_card['title'], 'state': 'asked', 'answer': '', 'via': 'report'}
        return {'key': '', 'posted': True, 'asked': str(asked)}
    except (cards.Unavailable, cards.Refused):
        with ledger() as entries:
            entries.pop(key, None)
        raise
    picked = review_card.answer_key(the_card, result)
    with ledger() as entries:
        entries[key] = {'title': the_card['title'], 'state': 'answered', 'answer': picked, 'via': via}
    return {'key': picked, 'posted': True, 'result': result}


# The template lint -----------------------------------------------------------------------------------------------------------

# A section for the person that lists next work: the work goes on a card instead.
PHRASES = r'next\s+steps?|next\s+actions?|recommended\s+next(?:\s+steps?)?|recommendations?|follow[\s-]?ups?|what\'?s\s+next|future\s+work|to-?dos?'
SECTION = [
    re.compile(rf'(?:^|[\'"`>]|\\n)\s*#{{1,6}}\s*(?:{PHRASES})\b', re.IGNORECASE),  # a Markdown heading, also inside a string
    re.compile(rf'<h[1-6][^>]*>\s*(?:{PHRASES})\b', re.IGNORECASE),  # an HTML heading
    re.compile(rf'^\s*(?:[-*]\s*)?\*\*(?:{PHRASES})\*\*', re.IGNORECASE),  # a bold label
    re.compile(rf'^\s*(?:{PHRASES})\s*:\s*$', re.IGNORECASE),  # a label line on its own
    re.compile(
        rf'\b(?:a|an|with|add|write|include|end with)\s+(?:a\s+)?["\'`]?(?:{PHRASES})["\'`]?\s+(?:section|heading|list)\b', re.IGNORECASE
    ),
]
# Report and summary templates, the prompts that ask for a summary, and the code that writes a report or page for the person.
TEMPLATES = (
    'procedures/*/assets/*.md', 'skills/*/assets/*.md', 'loop/assets/*.md', 'review/ui-review-brief.md', '.github/pull_request_template.md',
    'pane/profiles/*.yaml', 'pane/steps/*', 'pane/*.py', 'procedures/*/scripts/*.py', 'review/*.mjs', 'docs/agents/worker-contract.md',
)  # fmt: skip
SKIPPED = re.compile(r'(^|/)(test_[^/]*\.py|[^/]*\.test\.mjs|next_work\.py|next-work)$')


def template_problems(root):
    """Every template line that opens a next-steps section for the person, as "path:line: text"."""
    root = Path(root)
    found = []
    for pattern in TEMPLATES:
        for path in sorted(root.glob(pattern)):
            relative = path.relative_to(root).as_posix()
            if not path.is_file() or SKIPPED.search(relative) or '__pycache__' in relative:
                continue
            try:
                lines = path.read_text().split('\n')
            except (OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(lines, 1):
                if any(rule.search(line) for rule in SECTION):
                    found.append(f'{relative}:{number}: {line.strip()[:160]}')
    return found
