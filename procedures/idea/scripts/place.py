"""Places an approved bug on its map the way wayfinder does (docs/agents/issue-tracker.md), so `start <n>` finds it: a bug already a
sub-issue keeps its map; any other becomes a sub-issue of the repository's open `wayfinder:map` titled Bugs, filed when there is none.
It is labelled `ready-for-agent` and `wayfinder:task` for the loop, and its body gets the research's `Research:` line once. Every write
is one the issue tracker's rules name; it posts no comment."""

import json
import subprocess
import sys

MAP_TITLE = 'Bugs'
MAP_BODY = (
    'The map of bugs the idea run placed (procedures/idea): each is a sub-issue, researched and approved by the owner before it is '
    'started with `start <n>`.\n'
)


def gh(*args, body=None):
    done = subprocess.run(['gh', *args], check=False, capture_output=True, text=True, input=body)
    if done.returncode != 0:
        sys.exit(f'place: gh {" ".join(args[:3])} failed: {done.stderr.strip()}')
    return done.stdout.strip()


state = json.load(sys.stdin)['state']
repo, number, issue = state['repo'], state['number'], state['issue']
found = json.loads(gh('api', f'repos/{repo}/issues/{number}') or '{}')
parent = found.get('parent_issue_url')
if parent:
    map_number = int(parent.rstrip('/').rsplit('/', 1)[-1])
else:
    maps = json.loads(gh('issue', 'list', '--repo', repo, '--label', 'wayfinder:map', '--state', 'open', '--json', 'number,title') or '[]')
    chosen = next((item['number'] for item in maps if item.get('title', '').strip().lower() == MAP_TITLE.lower()), None)
    if chosen is None:
        url = gh('issue', 'create', '--repo', repo, '--title', MAP_TITLE, '--label', 'wayfinder:map', '--body', MAP_BODY)
        chosen = int(url.rstrip('/').rsplit('/', 1)[-1])
    map_number = chosen
    gh('api', '--method', 'POST', f'repos/{repo}/issues/{map_number}/sub_issues', '-F', f'sub_issue_id={found["id"]}')
gh('issue', 'edit', str(number), '--repo', repo, '--add-label', 'ready-for-agent,wayfinder:task')
body = issue.get('body') or ''
if state['research_line'] not in body:
    gh('issue', 'edit', str(number), '--repo', repo, '--body-file', '-', body=body.rstrip() + '\n\n' + state['research_line'] + '\n')
json.dump({'placed': {'map': map_number, 'number': number, 'url': issue.get('url', '')}}, sys.stdout)
