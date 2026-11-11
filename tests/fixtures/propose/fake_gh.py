#!/usr/bin/env python3
"""A stand-in for gh that answers from responses recorded from GitHub on 2026-11-11 (recorded/) and keeps what it was asked to create.

FAKE_GH_STATE names a JSON file: {"issues": {"owner/repo": [issue, ...]}, "sub_issues": {"owner/repo#n": [id, ...]},
"blocked_by": {"owner/repo#n": [id, ...]}, "calls": [argv, ...], "next": int}. Each issue is shaped like the recorded issue-15.json.
"""

import copy
import json
import os
import re
import sys
from pathlib import Path

RECORDED = Path(__file__).resolve().parent / 'recorded'
STATE = Path(os.environ['FAKE_GH_STATE'])


def recorded(name):
    return json.loads((RECORDED / name).read_text())


def flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def fields(argv):
    found = {}
    for index, item in enumerate(argv):
        if item in ('-F', '-f'):
            key, _, value = argv[index + 1].partition('=')
            found[key] = value
    return found


def find(state, issue_id):
    for repo, issues in state['issues'].items():
        for issue in issues:
            if issue['id'] == issue_id:
                return repo, issue
    raise SystemExit(f'fake gh: no issue with id {issue_id}')


def main(argv):
    state = json.loads(STATE.read_text())
    state['calls'].append(argv)
    out = answer(state, argv)
    STATE.write_text(json.dumps(state, indent=1))
    if out is not None:
        print(json.dumps(out))


def answer(state, argv):
    if argv[:2] == ['repo', 'view']:
        return {'nameWithOwner': 'ThangVuNguyenViet/software-factory'}
    if argv[:2] == ['issue', 'list'] and '--search' in argv:
        return recorded('closed-issues-explainer.json')
    if argv[:2] == ['issue', 'list']:
        return [{'number': i['number'], 'title': i['title'], 'url': i['html_url']} for i in state['issues'].get(flag(argv, '--repo'), [])]
    if argv[:2] == ['api', 'graphql']:
        return recorded('frontier-map-13.json')
    path = next(item for item in argv[1:] if item.startswith('repos/'))
    method = flag(argv, '--method') or 'GET'
    match = re.fullmatch(r'repos/([^/]+/[^/]+)/issues(?:/(\d+))?(?:/(sub_issues|dependencies/blocked_by))?(?:\?.*)?', path)
    repo, number, tail = match.group(1), match.group(2), match.group(3)
    issues = state['issues'].setdefault(repo, [])
    if number is None and method == 'POST':
        body = json.loads(sys.stdin.read())
        state['next'] += 1
        issue = copy.deepcopy(recorded('issue-15.json'))
        issue.update(
            id=9_000_000_000 + state['next'],
            number=state['next'],
            title=body['title'],
            body=body['body'],
            html_url=f'https://github.com/{repo}/issues/{state["next"]}',
            labels=[{'name': name} for name in body['labels']],
            state='open',
        )
        issues.append(issue)
        return issue
    issue = next(item for item in issues if item['number'] == int(number))
    key = f'{repo}#{number}'
    if tail is None:
        return issue
    store = state['sub_issues' if tail == 'sub_issues' else 'blocked_by'].setdefault(key, [])
    if method == 'POST':
        added = int(fields(argv)['sub_issue_id' if tail == 'sub_issues' else 'issue_id'])
        store.append(added)
        return find(state, added)[1]
    shape = recorded('sub-issues-13.json' if tail == 'sub_issues' else 'blocked-by-16.json')[0]
    return [{**shape, **find(state, issue_id)[1]} for issue_id in store]


if __name__ == '__main__':
    main(sys.argv[1:])
