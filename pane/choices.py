"""The one shape of a question we put to the person (owner, 2026-11-26, fix 7): 3 to 5 suggested answers, each worded as what
happens, exactly one of them recommended. The recommended one carries the `recommended` tag (Pane shades it on the card; Pane tags a
profile ask's first choice itself), or, where a card has no tag field, its label ends " (recommended)". No label starts "Do what is recommended": the owner
asked for plain suggestions, not that phrase. No question is open-ended text the person can only read.

    problems(choices, title='') -> [str]      what breaks the rule; [] when it holds
    check(choices, title='') -> None          raises Invalid naming every problem
    check_questions(questions) -> None        each {title, choices} checked the same way
    check_card_args(args) -> None             the --choices / --questions of a `runpane notify` or `report` call
    is_recommended(choice) -> bool            tagged, or its label ends " (recommended)"
    recommend(change) -> label                the change as a suggestion: its first letter upper-cased, no trailing period
    finding_question(finding) -> question     a reviewer's finding {title, why?, change, smaller, keep} as such a question
    must_fix_question(item) -> question       a free-text Must-Fix item as such a question (when the reviewer wrote no findings.json)

A verdict of taste (a UI reference: good, bad or neutral) is not a question with a recommendation and is asked with
cards.ask(..., taste=True). Parses on Python 3.9.
"""

import json

LEAST, MOST = 3, 5  # owner, 2026-11-26: "probably 3-5. I dont want it to be limited" to exactly three
SUFFIX = ' (recommended)'  # how a choice with no tag says it is the recommended one (a profile ask)
BANNED = 'do what is recommended'  # owner, 2026-11-26: "no `Do what is recommended: …`"
LABEL_MAX = 80  # Pane shows a choice's label on one button; the detail carries the rest


class Invalid(ValueError):
    pass


def recommend(change):
    change = ' '.join(str(change).split()).rstrip('.')
    return change[:1].upper() + change[1:]


def is_recommended(choice):
    return isinstance(choice, dict) and (choice.get('recommended') is True or str(choice.get('label') or '').endswith(SUFFIX))


def problems(choices, title=''):
    where = f'"{title}": ' if title else ''
    if not isinstance(choices, list):
        return [f'{where}choices must be a list']
    found = []
    if not LEAST <= len(choices) <= MOST:
        found.append(f'{where}a question offers {LEAST} to {MOST} answers, not {len(choices)}')
    labels = []
    for c in choices:
        if not isinstance(c, dict) or not isinstance(c.get('label'), str) or not c['label'].strip():
            found.append(f'{where}every answer needs its own label')
            continue
        labels.append(c['label'])
    if len(set(labels)) != len(labels):
        found.append(f'{where}every answer needs its own label: {labels}')
    marked = [c for c in choices if is_recommended(c)]
    if len(marked) != 1:
        found.append(f'{where}exactly one answer is recommended (tagged recommended, or ending "{SUFFIX.strip()}"), not {len(marked)}')
    for label in labels:
        if label.lower().startswith(BANNED):
            found.append(f'{where}an answer is the suggestion itself, never "Do what is recommended": "{label}"')
    return found


def check(choices, title=''):
    found = problems(choices, title)
    if found:
        raise Invalid('; '.join(found))


def check_questions(questions):
    if not isinstance(questions, list) or not questions:
        raise Invalid('questions must be a non-empty list')
    found = []
    for q in questions:
        if not isinstance(q, dict) or not q.get('title'):
            found.append('every question needs a title')
            continue
        found += problems(q.get('choices'), q['title'])
    if found:
        raise Invalid('; '.join(found))


def check_card_args(args):
    """The question of a `runpane notify --ui options` or `report --state blocked` call, read from its arguments."""
    args = list(args)
    if '--questions' in args:
        check_questions(json.loads(args[args.index('--questions') + 1]))
    elif '--choices' in args:
        title = args[args.index('--title') + 1] if '--title' in args else args[args.index('--question') + 1] if '--question' in args else ''
        check(json.loads(args[args.index('--choices') + 1]), title)


def finding_question(finding, ident=''):
    """A reviewer's finding as a question: the change it recommends, a smaller change, or keeping it as it is at its cost."""
    for key in ('title', 'change', 'smaller', 'keep'):
        if not isinstance(finding.get(key), str) or not finding[key].strip():
            raise Invalid(f'finding {finding.get("title") or ident!r} needs {key}: the change, a smaller change and what keeping it costs')
    keep = finding['keep'].strip()
    question = {
        'id': ident or finding.get('id') or '',
        'title': finding['title'].strip(),
        'why': (finding.get('why') or '').strip(),
        'choices': [
            {'label': short(recommend(finding['change'])), 'detail': finding['change'].strip(), 'recommended': True},
            {'label': short('Smaller change: ' + finding['smaller'].strip()), 'detail': finding['smaller'].strip()},
            {'label': 'Keep it as it is', 'detail': keep if keep.lower().startswith('cost') else f'Cost: {keep}'},
        ],
    }
    check(question['choices'], question['title'])
    return question


def must_fix_question(item, ident=''):
    """A Must-Fix item the reviewer wrote as text only: send back with it, send back with only the part it names, or merge with it open."""
    item = ' '.join(str(item).split())
    question = {
        'id': ident,
        'title': item,
        'why': 'The reviewer marked this Must-Fix.',
        'choices': [
            {'label': short('Fix it: ' + item.rstrip('.')), 'detail': 'The builder fixes it before the PR merges', 'recommended': True},
            {
                'label': 'Smaller change: fix only the failing case',
                'detail': 'The builder fixes the case the item names and nothing around it',
            },
            {'label': 'Keep it as it is', 'detail': 'Cost: the PR merges with this Must-Fix open; file a ticket for it'},
        ],
    }
    check(question['choices'], item)
    return question


def short(label, limit=LABEL_MAX):
    label = ' '.join(label.split())
    return label if len(label) <= limit else label[: limit - 1].rstrip() + '…'
