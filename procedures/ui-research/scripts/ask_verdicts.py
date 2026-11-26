#!/usr/bin/env python3
"""Asks the owner to judge each UI reference on Pane Approvals cards (sf#346; owner rule D-3: review artifacts live in Pane, never in a
claude.ai artifact). Plain code, no model.

  ask_verdicts.py --references FILE --out DIR [--page FILE]

One card per 4 references (pane/cards.py: ⌈N/4⌉ cards of 2 to 4). Each question is one reference with Good, Bad and Neutral and no
recommendation, because the verdict is the owner's taste. The card's note box holds the notes: a line `2: the totals are hidden` goes to
the 2nd reference of that card, any other line to every reference of the card. --links carries each reference's URL and the page.

The answers are written as the `verdicts` folder `bin/sdlc reference-verdicts --verdicts` already reads: one <id>.json per reference,
{"verdict": "good"|"bad"|"neutral", "note": str}, with <id> from common.reference_id. A reference that already has a file is not asked
again, so a rerun after a stop asks only what is left. Exit 0 when every reference is judged, 1 when Approvals is unavailable or a
card was refused (the file of each card answered before is kept; the message says what is left), 2 on bad input.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

from common import docs_page, reference_id

SF = Path(os.environ.get('SOFTWARE_FACTORY') or Path(__file__).resolve().parents[3])
sys.path.insert(0, str(SF / 'pane'))
import cards

CHOICES = [
    {'label': 'Good', 'detail': 'build from this'},
    {'label': 'Bad', 'detail': 'avoid what it does'},
    {'label': 'Neutral', 'detail': 'ignore it'},
]
LINE_FOR = re.compile(r'^\s*(\d+)\s*:\s*(.+)$')


def question(ref):
    kind = 'docs page, not a product screen' if docs_page(ref.get('url')) else 'product screen'
    name = ref.get('name') or ref.get('url')
    return {'title': cards.short(f'{name}: {ref.get("takeaway") or kind}', 120), 'choices': CHOICES}


def card_args(references, page, k, total):
    head = f'UI references, card {k}/{total}' if total > 1 else 'UI references'
    args = ['--ui', 'options', '--title', cards.short(f'{head}: good, bad or neutral for {len(references)} references')]
    args += [
        '--context',
        'Pick one for each reference, as seen on the page beside this run. A line starting 2: in the note goes to the 2nd reference only.',
    ]
    shown = [question(ref) for ref in references]
    if len(references) == 1:
        args += ['--choices', json.dumps(shown[0]['choices'])]
    else:
        args += ['--questions', json.dumps(shown)]
    links = ([{'label': 'References page', 'path': str(page)}] if page else []) + [
        {'label': str(ref.get('name') or ref['url'])[:40], 'url': ref['url']} for ref in references if ref.get('url')
    ]
    args += ['--links', json.dumps(links[:6])]
    return args


def notes_for(result, count):
    """The card's note split by reference: a `N:` line goes to the Nth question only, the rest to all of them."""
    shared, own = [], {}
    for line in '\n'.join(cards.notes(result)).splitlines():
        found = LINE_FOR.match(line)
        if found and 1 <= int(found.group(1)) <= count:
            own.setdefault(int(found.group(1)), []).append(found.group(2).strip())
        elif line.strip():
            shared.append(line.strip())
    return [' '.join(shared + own.get(n, [])) for n in range(1, count + 1)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--references', required=True)
    parser.add_argument('--out', required=True, help='the verdicts folder: <out>/verdicts/<id>.json')
    parser.add_argument('--page')
    args = parser.parse_args(argv)
    try:
        data = json.loads(Path(args.references).read_text())
        references = data['references'] if isinstance(data, dict) else data
        if not references or not all(ref.get('url') for ref in references):
            raise ValueError('references.json has no references, or one has no url')
    except (OSError, ValueError, KeyError) as bad:
        print(f'ask_verdicts: {bad}', file=sys.stderr)
        return 2
    folder = Path(args.out) / 'verdicts'
    folder.mkdir(parents=True, exist_ok=True)
    left = [ref for ref in references if not (folder / f'{reference_id(ref)}.json').is_file()]
    groups = cards.split(left)
    for k, group in enumerate(groups, 1):
        try:
            result = cards.ask(card_args(group, args.page, k, len(groups)), taste=True)
        except (cards.Unavailable, cards.Refused) as stopped:
            undone = [ref.get('name') or ref['url'] for g in groups[k - 1 :] for ref in g]
            print(f'ask_verdicts: {stopped}; not judged yet: {", ".join(undone)}', file=sys.stderr)
            return 1
        for ref, label, note in zip(group, cards.picks(result, len(group)), notes_for(result, len(group))):
            verdict = label.strip().lower()
            if verdict not in ('good', 'bad', 'neutral'):
                continue
            (folder / f'{reference_id(ref)}.json').write_text(json.dumps({'verdict': verdict, 'note': note}, ensure_ascii=False))
    pending = [ref.get('name') or ref['url'] for ref in references if not (folder / f'{reference_id(ref)}.json').is_file()]
    if pending:
        print(f'ask_verdicts: no pick for {", ".join(pending)}', file=sys.stderr)
        return 1
    print(f'{len(references)} references judged; verdicts in {folder}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
