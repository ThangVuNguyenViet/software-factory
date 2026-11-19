"""The idea run's first step: the issue the owner filed, and whether it is a bug (labelled `bug`) or an idea."""

import json
import subprocess
import sys

state = json.load(sys.stdin)['state']
repo, number = state['repo'], state['number']
done = subprocess.run(
    ['gh', 'issue', 'view', str(number), '--repo', repo, '--json', 'title,body,url,labels,state'],
    check=False,
    capture_output=True,
    text=True,
)
if done.returncode != 0:
    sys.exit(f'issue: could not read {repo}#{number}: {done.stderr.strip()}')
issue = json.loads(done.stdout)
labels = [label['name'] for label in issue.get('labels') or []]
json.dump(
    {
        'issue': {'title': issue.get('title', ''), 'body': issue.get('body') or '', 'url': issue.get('url', ''), 'labels': labels},
        'kind': 'bug' if 'bug' in labels else 'idea',
    },
    sys.stdout,
)
