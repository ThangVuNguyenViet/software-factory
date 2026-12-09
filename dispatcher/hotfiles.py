"""Hot files (ADR 0035; owner, 7 Dec 2026: "GOD stacks newer PRs on older ones when 3+ open PRs touch the same file, his judgement
recorded with a reason"). Code gives the facts: the files three or more open task PRs of a repo change. Whether the newer PRs stack on
an older one is GOD's judgement, asked once per group with the same cheap model and one-call shape as the intake's routing check (audit
A4), and kept with its reason and the facts it saw in <state>/stacks.jsonl. Code keeps only the hard rules: only a newer PR stacks, on
an older one of the same group, and never one the owner may already be looking at on its review page."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Optional

MIN_PRS = 3
STACKABLE = ('build', 'verify')     # a newer PR still being built or verified; at the merge gate its page is the owner's
HOT = 'hot-stack-'                  # artifact on the newer task: hot-stack-<older id> -> the reason


def _pr(task) -> str:
    return str(task.artifacts.get('pr') or '').rsplit('/', 1)[-1]


def groups(tasks, files: dict) -> list:
    """The hot groups: per repo, the open task PRs (`files`: repo -> {open PR number: its files}) that three or more of them change,
    one group per set of PRs (the files they share listed together), each listing its tasks oldest PR first."""
    out = []
    for repo, prs in sorted((files or {}).items()):
        if not prs:
            continue
        mine = {_pr(t): t for t in tasks if t.repo == repo and _pr(t) in prs and not t.stopped and t.step != 'done'}
        by_file = {}
        for pr, t in mine.items():
            for f in prs[pr]:
                by_file.setdefault(f, set()).add(pr)
        sets = {}
        for f, members in sorted(by_file.items()):
            if len(members) >= MIN_PRS:
                sets.setdefault(tuple(sorted(members, key=int)), []).append(f)
        for members, shared in sets.items():
            ids = [mine[pr].id for pr in members]
            out.append({'repo': repo, 'files': shared, 'tasks': ids, 'key': f'{repo}:' + ','.join('#' + i.split('#')[1] for i in ids)})
    return out


def log_path(state: Path) -> Path:
    return Path(state) / 'stacks.jsonl'


def load(state: Path) -> list:
    try:
        return [json.loads(x) for x in log_path(state).read_text().splitlines() if x.strip()]
    except (OSError, ValueError):
        return []


GUIDANCE = ('Three or more open PRs change the same file. Stacking a newer PR on an older one makes its implementor merge the older '
            'branch into its own now and merge after it, so their overlap is solved once in the build, not at the merge. Stack when they '
            'change the same lines or the same shared structure (an import list, a usage block, a migration chain, a lockfile); leave them '
            'apart when they change independent parts of the file. Only a newer PR (a higher PR number) stacks, on an older one, and only '
            'while it is at build or verify.')


def prompt(group: dict, tasks) -> str:
    by_id = {t.id: t for t in tasks}
    listed = '\n'.join(f'- #{by_id[i].number} {by_id[i].title} (PR #{_pr(by_id[i])}, at {by_id[i].step})' for i in group['tasks'] if i in by_id)
    return (f'These open PRs change the same file: {", ".join(group["files"][:10])}.\n{GUIDANCE}\nAnswer {{"stack": [{{"task": <issue number of '
            f'the newer>, "on": <issue number of the older>}}], "why": "<one short sentence>"}}, an empty list when none should stack.\n\n'
            f'Repo: {group["repo"]}\n{listed}')


def judge(state: Path, group: dict, tasks, ask: Callable[[str], Optional[dict]], now: Optional[float] = None) -> Optional[dict]:
    """GOD's judgement on one hot group, asked once per group (None when it was judged before or the model gave no answer) and kept in stacks.jsonl with its reason
    and facts. Pairs the rules refuse are kept under `refused`, never linked."""
    if any(r.get('key') == group['key'] for r in load(state)):
        return None
    by_id = {t.id: t for t in tasks}
    got = ask(prompt(group, tasks))
    if not got:         # no answer (a timeout, no model) is no judgement: the next full tick asks again (critic, PR #785)
        return None
    order = {i: n for n, i in enumerate(group['tasks'])}
    stack, refused = [], []
    pairs = got.get('stack') if isinstance(got, dict) and isinstance(got.get('stack'), list) else []
    got = got if isinstance(got, dict) else {}
    for pair in pairs:
        newer = f'{group["repo"]}#{str((pair or {}).get("task", "")).lstrip("#")}'
        older = f'{group["repo"]}#{str((pair or {}).get("on", "")).lstrip("#")}'
        if newer not in order or older not in order:
            why = 'not one of the PRs that share the file'
        elif order[newer] <= order[older]:
            why = 'only a newer PR stacks on an older one'
        elif by_id[newer].step not in STACKABLE:
            why = f'{newer} is at {by_id[newer].step}, past verify'
        else:
            stack.append({'task': newer, 'on': older})
            continue
        refused.append({'task': newer, 'on': older, 'why': why})
    row = {'key': group['key'], 'repo': group['repo'], 'files': group['files'], 'tasks': group['tasks'], 'stack': stack, 'refused': refused,
           'why': str(got.get('why') or 'no answer')[:300], 'at': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(now)),
           'facts': [{'task': i, 'title': by_id[i].title, 'step': by_id[i].step, 'pr': _pr(by_id[i])} for i in group['tasks'] if i in by_id]}
    log_path(state).parent.mkdir(parents=True, exist_ok=True)
    with log_path(state).open('a') as f:
        f.write(json.dumps(row) + '\n')
    return row
