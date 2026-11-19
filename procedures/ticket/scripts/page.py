"""The owner's review page, by script: pushes the branch, opens the ticket's PR when it has none (ready, never a draft), builds the page
(`ship review-page build --ship`: the merge command for this head at the top, the gate, the graphs, the before/after pairs, the code
review) and publishes it with `ship publish`, which links it with the merge command at the top of the PR."""

import html
import json
import re
import sys
from pathlib import Path

from common import answer, base, git, run, ship, state, ticket_key

given = state()
report, head = Path(given['report']), git('rev-parse', 'HEAD')
repo = ticket_key(given['ticket']).split('#')[0]
branch = git('branch', '--show-current')
(report / 'review.md').write_text(given['review'].strip() + '\n')
(report / 'graphs.mmd').write_text(given['graphs'].strip() + '\n')

run('git', 'push', '-q', '-u', 'origin', f'HEAD:refs/heads/{branch}')
listed = json.loads(run('gh', 'pr', 'list', '--repo', repo, '--head', branch, '--state', 'open', '--json', 'number').stdout or '[]')
if listed:
    pr = int(listed[0]['number'])
else:
    body = f'{given["summary"]}\n\nCloses {given["ticket"]["url"]}\n'
    made = run(
        'gh', 'pr', 'create', '--repo', repo, '--head', branch, '--base', base().split('/', 1)[-1],
        '--title', given['ticket'].get('title') or branch, '--body', body,
    ).stdout  # fmt: skip
    found = re.search(r'/pull/(\d+)', made)
    if not found:
        sys.exit(f'gh pr create printed no PR url: {made.strip()}')
    pr = int(found.group(1))

gate = json.loads((report / 'gate.json').read_text()) if (report / 'gate.json').exists() else {}
if gate.get('trainWaiting'):
    gate_line = f'Gate: waiting for the train, which gates {head[:9]} with every waiting PR and posts local/gate on it.'
else:
    gate_line = f'Gate: {"passed" if gate.get("ok") else "not passed"} on {head[:9]}.'
diagrams = [part.strip() for part in re.split(r'^---$', given['graphs'], flags=re.MULTILINE) if part.strip()]
figures = ''.join(
    f'<figure><figcaption>{html.escape(pair)}</figcaption><img src="pairs/{html.escape(pair)}-before.png" alt="{html.escape(pair)} before">'
    f'<img src="pairs/{html.escape(pair)}-after.png" alt="{html.escape(pair)} after"></figure>'
    for pair in given['pairs']
)
body_html = (
    f'<p>{html.escape(given["summary"])}</p><p>{html.escape(gate_line)}</p>'
    + ''.join(f'<pre class="mermaid">{html.escape(diagram)}</pre>' for diagram in diagrams)
    + figures
    + f'<details><summary>Code review (standards and spec)</summary><pre>{html.escape(given["review"])}</pre></details>'
)
(report / 'body.html').write_text(body_html)
page = report / 'page.html'
title = f'#{pr} {given["ticket"].get("title") or branch}'
ship('review-page', 'build', '--title', title, '--body', str(report / 'body.html'), '--pr', str(pr), '--commit', head, '--repo', repo,
     '--out', str(page), '--ship')  # fmt: skip
published = json.loads(ship('publish', '--pr', str(pr), '--commit', head, '--page', str(page), '--report', str(report)).stdout)
answer(pr=pr, page=str(page), merge_command=published.get('merge_command') or '')
