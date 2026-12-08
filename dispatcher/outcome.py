"""Outcome check after merge (owner, 5 Dec 2026). Plain code, no model. One day and seven days after a merge the dispatcher checks:
CI on main at the merge commit, the deploy's health URL where dispatcher.yaml names one (`health: {<owner/repo>: <url>}`), a revert of the
merge, and a later PR that says "fix" and names the task or its merge commit (sf#918: never a shared file). It records `outcome: good|bad (<why>)` on the issue.
A bad outcome is friction: it starts a retro (ADR 0025), which files the cause with `dispatch file-change`. Kept in <state>/outcomes.json."""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

DAY = 24 * 3600
CHECKS = (('1d', DAY), ('7d', 7 * DAY))


def _file(state) -> Path:
    return Path(state) / 'outcomes.json'


def load(state) -> Dict[str, dict]:
    try:
        return json.loads(_file(state).read_text())
    except (OSError, ValueError):
        return {}


def save(state, data: Dict[str, dict]) -> None:
    _file(state).write_text(json.dumps(data, indent=1, sort_keys=True))


def note_merge(state, task_id: str, repo: str, pr: str, files: List[str], kind: str, sent_back: bool, now: Optional[float] = None) -> None:
    """At merge: what the later checks need. The merge commit is read at the first check (the merge has just been asked for)."""
    data = load(state)
    data[task_id] = {'repo': repo, 'pr': str(pr), 'files': list(files)[:200], 'kind': kind, 'sent_back': sent_back,
                     'merged_at': now or time.time(), 'checks': {}, 'outcome': None}
    save(state, data)


def _gh(*args) -> str:
    done = subprocess.run(['gh', *args], capture_output=True, text=True, check=False, timeout=60)
    if done.returncode:
        raise RuntimeError((done.stderr or done.stdout).strip()[:200])
    return done.stdout


def merge_commit(repo: str, pr: str, gh=_gh) -> str:
    return json.loads(gh('pr', 'view', pr, '-R', repo, '--json', 'mergeCommit')).get('mergeCommit', {}).get('oid', '') or ''


def ci_failed(repo: str, sha: str, gh=_gh) -> Optional[str]:
    runs = json.loads(gh('api', f'repos/{repo}/commits/{sha}/check-runs', '--jq', '[.check_runs[] | {name, conclusion}]') or '[]')
    bad = [r['name'] for r in runs if r.get('conclusion') in ('failure', 'timed_out', 'cancelled')]
    return f'CI failed on main at {sha[:9]}: {", ".join(bad[:3])}' if bad else None


def reverted(repo: str, sha: str, since: float, gh=_gh) -> Optional[str]:
    after = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(since))
    msgs = json.loads(gh('api', f'repos/{repo}/commits?sha=main&since={after}&per_page=100', '--jq', '[.[] | .commit.message]') or '[]')
    return f'the merge {sha[:9]} was reverted' if any(sha in m or (sha[:7] in m and 'revert' in m.lower()) for m in msgs) else None


def _epoch(iso: str) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(iso).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def later_fix(repo: str, task_number: int, pr: str, files: List[str], since: float, gh=_gh, sha: str = '') -> Optional[str]:
    """A later merged PR that says "fix" and names this task (#n) or its merge commit, merged after this task's PR. Sharing a file is no
    reference (sf#918: PR #891 shared bin/dispatch with #857 and was taken as its fix, a retro on a clean task); `files` stays for the
    caller's record only."""
    day = time.strftime('%Y-%m-%d', time.gmtime(since))
    prs = json.loads(gh('pr', 'list', '-R', repo, '--state', 'merged', '--search', f'fix in:title merged:>={day}', '--limit', '30',
                        '--json', 'number,title,body,mergedAt') or '[]')
    names = re.compile(rf'#{task_number}\b' + (rf'|\b{re.escape(sha[:7])}' if len(sha) >= 7 else ''))
    for p in prs:
        if str(p.get('number')) == str(pr):
            continue
        merged = _epoch(p.get('mergedAt') or '')
        if merged is None or merged <= since:
            continue
        if names.search(f'{p.get("title", "")}\n{p.get("body") or ""}'):
            return f'PR #{p["number"]} fixed it later ("{p.get("title", "")[:60]}")'
    return None


def health(url: str, opener=urllib.request.urlopen) -> Optional[str]:
    try:
        with opener(url, timeout=15) as got:
            return None if 200 <= got.status < 400 else f'deploy health {url} answered {got.status}'
    except Exception as err:      # noqa: BLE001 - any failure to answer is a bad health check
        return f'deploy health {url} did not answer ({str(err)[:80]})'


def judge(task_id: str, row: dict, health_url: Optional[str], gh=_gh, opener=urllib.request.urlopen) -> List[str]:
    """Why the outcome is bad, empty when it is good."""
    repo, number = task_id.split('#')[0], int(task_id.split('#')[1])
    sha = row.get('merge_commit') or merge_commit(repo, row['pr'], gh)
    row['merge_commit'] = sha
    why = []
    for check in ((lambda: ci_failed(repo, sha, gh)) if sha else None, (lambda: reverted(repo, sha, row['merged_at'], gh)) if sha else None,
                  lambda: later_fix(repo, number, row['pr'], row.get('files') or [], row['merged_at'], gh, sha or ''),
                  (lambda: health(health_url, opener)) if health_url else None):
        if check is None:
            continue
        try:
            found = check()
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
            found = None        # a check that cannot run says nothing; the 7-day check runs it again
        if found:
            why.append(found)
    return why


def due(row: dict, now: float) -> Optional[str]:
    for name, after in CHECKS:
        if name not in row.get('checks', {}) and now - row['merged_at'] >= after:
            return name
    return None


def run(state, health_urls: Dict[str, str], record: Callable[[str, str], None], on_bad: Callable[[str, dict, List[str]], None],
        now: Optional[float] = None, gh=_gh, opener=urllib.request.urlopen) -> List[tuple]:
    """Every housekeeping round: each merge whose 1-day or 7-day check is due is checked once. `record(task_id, text)` writes the issue
    comment; `on_bad` starts the retro. A bad outcome stays bad."""
    now = now or time.time()
    data, done = load(state), []
    for task_id, row in data.items():
        name = due(row, now)
        if not name:
            continue
        why = judge(task_id, row, health_urls.get(row['repo']), gh, opener)
        row['checks'][name] = {'at': now, 'bad': why}
        was_bad = (row.get('outcome') or '').startswith('bad')
        row['outcome'] = f'bad ({"; ".join(why)})' if why else (row.get('outcome') if was_bad else 'good')
        record(task_id, f'outcome: {row["outcome"]} (the {name} check after the merge)')
        if why and not was_bad:
            on_bad(task_id, row, why)
        done.append((task_id, name, row['outcome']))
    save(state, data)
    return done


def per_repo(state) -> Dict[str, Dict[str, int]]:
    """`dispatch stats`: outcomes per repo."""
    out: Dict[str, Dict[str, int]] = {}
    for row in load(state).values():
        key = 'pending' if not row.get('outcome') else row['outcome'].split(' ', 1)[0]
        out.setdefault(row['repo'], {}).setdefault(key, 0)
        out[row['repo']][key] += 1
    return out
