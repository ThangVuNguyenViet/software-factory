#!/usr/bin/env python3
"""Opens the topic's research folder: the project's ui.research folder, or the AO session folder in an AO session (common.py).

stdin:  {"state": {"topic": str, "screen": str}}
stdout: {"folder": str, "references_file": str}
"""

from common import finish, research_root, slug, state

current = state()
folder = research_root() / slug(current['topic'])
(folder / 'shots').mkdir(parents=True, exist_ok=True)
(folder / 'brief.md').write_text(f'# {current["topic"]}\n\n{current["screen"].strip()}\n')
finish(folder=str(folder), references_file=str(folder / 'references.json'))
