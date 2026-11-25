"""The owner's review page, by script: pushes the branch, opens the ticket's PR when it has none (ready, never a draft), builds the page
(`ship review-page build --ship`: the merge command for this head at the top, the gate, the graphs, the before/after pairs, the code
review) and records it with `ship publish`, which links it with the merge command at the top of the PR (Pane opens the page beside the run)."""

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
    # local/gate pending on the open PR's head, which starts the train for it (local-ci post, sf#262).
    ship('local-ci', 'post', '--report', str(report), '--repo', repo, check=False)
    gate_line = f'Gate: waiting for the train, which gates {head[:9]} with every waiting PR and posts local/gate on it.'
elif gate.get('ok') and gate.get('carriedFrom'):
    gate_line = f'Gate: static steps passed on {head[:9]}; the rest carried from {gate["carriedFrom"][:9]}, since only main moved under this change.'
else:
    gate_line = f'Gate: {"passed" if gate.get("ok") else "not passed"} on {head[:9]}.'
diagrams = [part.strip() for part in re.split(r'^---$', given['graphs'], flags=re.MULTILINE) if part.strip()]
figures = ''.join(
    f'<figure><figcaption>{html.escape(pair)}</figcaption><img src="pairs/{html.escape(pair)}-before.png" alt="{html.escape(pair)} before">'
    f'<img src="pairs/{html.escape(pair)}-after.png" alt="{html.escape(pair)} after"></figure>'
    for pair in given['pairs']
)
review = f'<details><summary>Code review (standards and spec)</summary><pre>{html.escape(given["review"])}</pre></details>'
facts = f'<section data-ship-facts><p>{html.escape(gate_line)}</p></section>'
summary = f'<p>{html.escape(given["summary"])}</p>'
page = report / 'page.html'
title = f'#{pr} {given["ticket"].get("title") or branch}'


def build(graphs_html):
    """The page, pictures first (a ship page allows 60 words before its first picture), or the builder's refusal."""
    (report / 'body.html').write_text(facts + graphs_html + figures + summary + review)
    return ship('review-page', 'build', '--title', title, '--body', str(report / 'body.html'), '--pr', str(pr), '--commit', head,
                '--repo', repo, '--out', str(page), '--ship', check=False)  # fmt: skip


done = build(''.join(f'<pre class="mermaid">{html.escape(diagram)}</pre>' for diagram in diagrams))
if done.returncode != 0 and diagrams:
    # A reviewer's Mermaid that does not parse must not stop the round: show its source as code, say so, and build again.
    note = '<p>The graphs did not parse as Mermaid, so their source is shown as written.</p>'
    done = build(note + ''.join(f'<pre><code>{html.escape(diagram)}</code></pre>' for diagram in diagrams))
if done.returncode != 0:
    sys.exit(f'review-page build refused the page:\n{(done.stdout + done.stderr).strip()[-3000:]}')
published = json.loads(
    ship('publish', '--pr', str(pr), '--commit', head, '--page', str(page), '--report', str(report)).stdout
)  # records the file:// link in the PR; sf-step opens the page in Pane
answer(pr=pr, page=str(page), merge_command=published.get('merge_command') or '')
