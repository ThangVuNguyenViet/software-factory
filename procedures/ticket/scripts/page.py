"""The owner's review page, by script: pushes the branch, opens the ticket's PR when it has none (ready, never a draft), builds the page
(`ship review-page build --ship`: the merge command for this head at the top, the gate, the graphs, the before/after pairs, the code
review) and records it with `ship publish`, which links it with the merge command at the top of the PR (Pane opens the page beside the run)."""

import html
import json
import re
import sys
from pathlib import Path

from common import PIN, answer, base, git, run, ship, state, ticket_key

sys.path.insert(0, str(PIN / 'pane'))
import review_graphs

given = state()
report, head = Path(given['report']), git('rev-parse', 'HEAD')
repo = ticket_key(given['ticket']).split('#')[0]
branch = git('branch', '--show-current')
(report / 'review.md').write_text(given['review'].strip() + '\n')
(report / 'graphs.json').write_text(given['graphs'].strip() + '\n')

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
chosen = review_graphs.parse(given['graphs'])
if (report / 'design-graphs.json').is_file():  # the design diff's layers as archify architectures (design/design-diff.mjs)
    chosen['graphs'] += review_graphs.parse((report / 'design-graphs.json').read_text())['graphs']
drawn = review_graphs.draw(chosen, report)  # archify's finalized page per chart, and the /statechart check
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


def graphs_html(drawn):
    """Each graph as archify drew it, in a frame (an <iframe> is a picture to the page check); archify's reason when it is installed but
    could not draw one; the Mermaid source with its reason only when archify is not installed; then the state check's chart and report."""
    out = []
    for graph in drawn['graphs']:
        title = f'<h3>{html.escape(graph["title"])}</h3>'
        if graph['animated']:
            out.append(f'<figure class="archify">{title}<iframe title="{html.escape(graph["title"])}" srcdoc="{html.escape(graph["animated"])}" '
                       f'style="width:100%;height:560px;border:0"></iframe></figure>')  # fmt: skip
        elif graph.get('not_drawn'):  # archify is installed but could not draw it: its own reason, never Mermaid
            out.append(f'{title}<p>{html.escape(graph["not_drawn"])}</p>')
        else:
            out.append(f'{title}<p>{html.escape(graph["fallback"])}</p><pre class="mermaid">{html.escape(graph["source"])}</pre>')
    check = drawn.get('statechart')
    if check:
        out.append('<h3>State check</h3>')
        if check.get('animated'):
            out.append(f'<figure class="archify"><iframe title="State check" srcdoc="{html.escape(check["animated"])}" '
                       f'style="width:100%;height:560px;border:0"></iframe></figure>')  # fmt: skip
        elif check.get('not_drawn'):
            out.append(f'<p>{html.escape(check["not_drawn"])}</p>')
        out.append(f'<pre>{html.escape(check.get("report") or check.get("reason") or "")}</pre>')
    return ''.join(out)


def build(graphs):
    """The page, pictures first (a ship page allows 60 words before its first picture), or the builder's refusal."""
    (report / 'body.html').write_text(facts + graphs + figures + summary + review)
    return ship('review-page', 'build', '--title', title, '--body', str(report / 'body.html'), '--pr', str(pr), '--commit', head,
                '--repo', repo, '--out', str(page), '--ship', check=False)  # fmt: skip


done = build(graphs_html(drawn))
if done.returncode != 0:
    sys.exit(f'review-page build refused the page:\n{(done.stdout + done.stderr).strip()[-3000:]}')
published = json.loads(
    ship('publish', '--pr', str(pr), '--commit', head, '--page', str(page), '--report', str(report)).stdout
)  # records the file:// link in the PR; sf-step opens the page in Pane
answer(pr=pr, page=str(page), merge_command=published.get('merge_command') or '')
