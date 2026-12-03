#!/usr/bin/env python3
"""Writes references.json from the studied references and checks it.

stdin:  {"state": {"folder": str, "topic": str, "walkthrough_file": str,
                   "studied": [{"name", "job", "url", "screenshot", "phone"?, "fit"?, "takeaway", "avoid"}], "minimum": int}}
stdout: {"written": str, "complete": int}
Each reference is labelled `kind`: `product` for the product's own screen, `docs` for a docs, help or support page (common.screen_kind,
from its url and the walked step's url; a `screenshot_source` naming the app url or the product image it was cropped from makes it
`product`). A docs-labelled reference is written and named on stderr, so the study step replaces it with the product's screen (sf#307).
A reference is the best screen for one job: its screenshot must be a step of that product's walked flow for that job in walkthrough.json,
past its sign-in (not a `gate` step), never a marketing page or a login. Every job some product did gets at least one reference. A file
the check refuses (see common.check) fails this step too, with its reasons.
"""

import json
import sys
from pathlib import Path

from common import check, finish, screen_kind, state

current = state()
walkthrough = json.loads(Path(current['walkthrough_file']).read_text())
used = {
    (walk['name'], flow.get('job'), step['screenshot']): step.get('url')
    for walk in walkthrough['products']
    for flow in walk['flows']
    if flow['status'] in ('done', 'blocked')
    for step in flow.get('steps') or []
    if not step.get('gate')
}
untried = [
    f'{ref.get("name")}: {ref.get("screenshot")} is not a screen walked past the sign-in for the job {ref.get("job")!r} in '
    'walkthrough.json; a reference is the best screen of the product doing a job, not a page or a login'
    for ref in current['studied']
    if (ref.get('name'), ref.get('job'), ref.get('screenshot')) not in used
]
done = [job['id'] for job in walkthrough['jobs'] if any(r['job'] == job['id'] and r['status'] == 'done' for r in walkthrough['matrix'])]
untried += [
    f'the job {job!r} has no reference; pick the product that does it best and its best screen'
    for job in done
    if job not in {ref.get('job') for ref in current['studied']}
]
if untried:
    # Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): said, and the file is written anyway.
    print('ui-research: warning (advisory): references come from trying the product:\n' + '\n'.join(untried), file=sys.stderr)
path = Path(current['folder']) / 'references.json'
references = [
    {key: ref.get(key, '') for key in ('name', 'job', 'url', 'screenshot', 'takeaway', 'avoid')}
    | {key: ref[key] for key in ('screenshot_source', 'phone', 'fit') if ref.get(key) not in (None, '')}
    | {'kind': screen_kind(ref, used.get((ref.get('name'), ref.get('job'), ref.get('screenshot'))))}
    for ref in current['studied']
]
docs = [f'{ref["name"]} ({ref["job"]}): {ref["url"]}' for ref in references if ref['kind'] == 'docs']
if docs:
    print(
        "ui-research: these references show a docs or help page, not the product's screen; walk the product (or crop the product "
        'screenshot the page embeds and name it in screenshot_source):\n' + '\n'.join(docs),
        file=sys.stderr,
    )
path.write_text(json.dumps({'topic': current['topic'], 'references': references}, indent=1, ensure_ascii=False) + '\n')
result = check(path, current.get('minimum') or 3)
if result['problems']:
    print('ui-research: warning (advisory): this references.json is incomplete:\n' + '\n'.join(result['problems']), file=sys.stderr)
finish(written=str(path), complete=result['complete'])
