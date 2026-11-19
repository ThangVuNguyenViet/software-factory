"""Checks the research step's folder in code before the owner sees it: research.md, crawl.json, walkthrough.json and references.json
(procedures/ui-research), at least one reference, and every reference's screenshot on disk. Writes the references with absolute
screenshot paths and the ticket's `Research:` line. A folder that falls short fails the step with every reason, and the run waits for a
retry."""

import json
import sys
from pathlib import Path

folder = Path(json.load(sys.stdin)['state']['folder']).expanduser()
problems = []
if not folder.is_dir():
    sys.exit(f'check: the research folder {folder} does not exist')
for name in ('research.md', 'crawl.json', 'walkthrough.json', 'references.json'):
    if not (folder / name).is_file():
        problems.append(f'{name} is missing from {folder}')
references = []
if (folder / 'references.json').is_file():
    try:
        listed = json.loads((folder / 'references.json').read_text()).get('references') or []
    except (ValueError, AttributeError):
        listed = []
        problems.append('references.json is not a JSON object with a references list')
    if not listed and not problems:
        problems.append('references.json lists no reference')
    for ref in listed:
        shot = ref.get('screenshot') or ''
        path = (folder / shot) if shot and not Path(shot).is_absolute() else Path(shot)
        if not shot or not path.is_file():
            problems.append(f'{ref.get("name", "a reference")}: its screenshot {shot or "(none)"} is not in {folder}')
            continue
        references.append({**{key: ref.get(key, '') for key in ('name', 'job', 'url', 'takeaway', 'avoid')}, 'screenshot': str(path)})
if problems:
    sys.exit('check: the research is not complete:\n' + '\n'.join(f'- {problem}' for problem in problems))
line = f'Research: {folder}/research.md (with {folder}/crawl.json and {folder}/walkthrough.json)'
json.dump({'references': references, 'research_line': line}, sys.stdout)
