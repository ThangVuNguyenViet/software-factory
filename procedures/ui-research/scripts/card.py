#!/usr/bin/env python3
"""The research's decision card (pane/review_card.py, retro 2): the references page ends with "Are these changes good?", 3 answers, the
recommended one "Do what is recommended: build the screen from the references marked good". In a Pane Session the orchestrator posts
it (`runpane report --state blocked --choices`), else `runpane notify`. Plain code, no model.

stdin:  {"state": {"page": str, "shown": bool}}
stdout: {"decided": str}   build | again | stop

The card and its answer are kept in <page's folder>/final-card.json; `end` needs `decided`, so the procedure cannot end without it.
Exit 1 when the card reached nobody: ask the owner the same card in this conversation, with the same 3 answers.
"""

import os
import sys
from pathlib import Path

from common import finish, state

SF = Path(os.environ.get('SOFTWARE_FACTORY') or Path(__file__).resolve().parents[3])
sys.path.insert(0, str(SF / 'pane'))
import cards
import review_card


def research_card():
    return review_card.card(
        'review',
        ('build', 'build the screen from the references marked good'),
        [
            ('again', 'Research again with my note', 'Another product or job is walked before anything is built'),
            ('stop', 'Stop at the research', 'The research stays saved; nothing is built'),
        ],
        why='The UI references page is open beside the run and every reference has its verdict.',
        recommend_detail='The build starts from the good references and avoids what the bad ones do',
    )


def main():
    given = state()
    page = Path(given['page']).resolve()
    try:
        key, _ = review_card.post(research_card(), page.parent, page)
    except (cards.Unavailable, cards.Refused) as why:
        print(f'card: the card reached nobody: {why}', file=sys.stderr)
        return 1
    finish(decided=key or 'again')
    return 0


if __name__ == '__main__':
    sys.exit(main())
