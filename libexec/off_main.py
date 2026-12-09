#!/usr/bin/env python3
"""Merged off main: a merged PR whose base was not the default branch and whose change never reached it (sf ticket, owner 9 Dec 2026).

ADR 0044's keep-open rule (bin/dispatch `merged_elsewhere`) only sees an open task whose PR the issue records. It misses a task closed
before 8 Dec 2026, a PR merged by hand that the task never recorded (sf#861 for #827), a base branch force-pushed after the merge
(carehub#1071: #1070's branch no longer holds it) and a stacked PR merged into its base after the base PR had already merged to main
(carehub#1074 into #1073's branch 15 seconds after #1073 merged; sf#861 into #856's branch 11 hours after). This reads it from the PR's
side, whatever its task's state. Each merged PR into another branch gets one verdict:

  on-main    its head is on the default branch, or a later merge of the base PR carried it there (a squash merge included);
  pending    the base branch's open PR holds it: it reaches main when that PR merges (ADR 0028 stacking, not a fault);
  relanded   another PR into the default branch names the same ticket or this PR after it merged (carehub#841, re-landed by #844);
  stranded   none of these: the change is on no road to main. `--flag` says so once on its ticket (else on the PR).

The verdict lives on GitHub only (ADR 0046, one store): a flag is a comment carrying MARK, so the next run finds it and says nothing.
Run by `bin/dispatch` housekeeping (`--flag --days 14`) and by hand for the whole history (`--days 0`)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from typing import Callable, Optional

MARK = '<!-- dispatch:off-main pr={pr} -->'
TICKET = re.compile(r'\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|ticket|refs?)\s+#(\d+)', re.I)
FIELDS = 'number,baseRefName,headRefName,headRefOid,mergeCommit,mergedAt,title,body,state'


def run_gh(*args: str) -> str:
    done = subprocess.run(['gh', *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f'gh {" ".join(args[:3])}: {done.stderr.strip()[:200]}')
    return done.stdout


class Repo:
    """One repository's merged and open PRs, read once, and GitHub's compare for 'is this commit in that ref'."""

    def __init__(self, name: str, gh: Callable[..., str] = run_gh):
        self.name, self.gh = name, gh
        self.default = gh('api', f'repos/{name}', '-q', '.default_branch').strip() or 'main'
        self.prs = json.loads(gh('pr', 'list', '-R', name, '--state', 'all', '--limit', '1000', '--json', FIELDS) or '[]')
        self.memo: dict = {}

    def contains(self, ref: str, sha: Optional[str]) -> bool:
        """`sha` is in `ref`: the ref is level with it or ahead. False when unreadable."""
        if not sha or not ref:
            return False
        if (ref, sha) not in self.memo:
            try:
                status = json.loads(self.gh('api', f'repos/{self.name}/compare/{ref}...{sha}') or '{}').get('status')
            except Exception:       # noqa: BLE001 - a deleted branch or a commit GitHub dropped: not contained
                status = None
            self.memo[(ref, sha)] = status in ('behind', 'identical')
        return self.memo[(ref, sha)]

    def files(self, number) -> set:
        if ('files', number) not in self.memo:
            got = json.loads(self.gh('pr', 'view', str(number), '-R', self.name, '--json', 'files') or '{}')
            self.memo[('files', number)] = {f['path'] for f in got.get('files') or []}
        return self.memo[('files', number)]

    def off_default(self, since: Optional[str]) -> list:
        return [p for p in self.prs if p.get('state') == 'MERGED' and p.get('baseRefName') != self.default
                and (not since or (p.get('mergedAt') or '') >= since)]


def tickets(pr: dict) -> list:
    return sorted({int(n) for n in TICKET.findall(f'{pr.get("title") or ""}\n{pr.get("body") or ""}')})


def merge_sha(pr: dict) -> Optional[str]:
    return (pr.get('mergeCommit') or {}).get('oid')


def verdict(repo: Repo, pr: dict, depth: int = 0) -> dict:
    """{'verdict', 'why', 'via'} for one merged PR (see the module docstring)."""
    n, base, at = pr['number'], pr.get('baseRefName'), pr.get('mergedAt') or ''
    if base == repo.default or repo.contains(repo.default, pr.get('headRefOid')):
        return {'verdict': 'on-main', 'why': f'its head is on {repo.default}'}
    holder = sorted((p for p in repo.prs if p.get('headRefName') == base and p['number'] != n),
                    key=lambda p: (p.get('state') != 'OPEN', p.get('mergedAt') or ''))
    carried = None
    for up in holder:
        sha = merge_sha(pr)
        if not repo.contains(up.get('headRefOid'), sha):
            continue
        if up.get('state') == 'OPEN':
            return {'verdict': 'pending', 'why': f'{base} (PR #{up["number"]}, open) holds it', 'via': up['number']}
        if up.get('state') == 'MERGED' and (up.get('mergedAt') or '') >= at:
            carried = up
            break
    if carried is not None and depth < 6:
        above = verdict(repo, carried, depth + 1)
        if above['verdict'] in ('on-main', 'pending'):
            return {**above, 'why': f'PR #{carried["number"]} carried it: {above["why"]}', 'via': carried['number']}
    early = [p for p in holder if p.get('state') == 'MERGED' and (p.get('mergedAt') or '') < at]
    why = (f'merged into {base} after PR #{early[0]["number"]} had already merged {base} ({early[0]["mergedAt"]} < {at})' if early
           else f'{base} no longer holds it (PR #{holder[0]["number"]}, {holder[0]["state"].lower()})' if holder
           else f'{base} has no PR to {repo.default}')
    names = set(tickets(pr)) | {n}
    again = sorted((p for p in repo.prs if p.get('state') == 'MERGED' and p.get('baseRefName') == repo.default
                    and (p.get('mergedAt') or '') > at and p['number'] != n
                    and (names & set(tickets(p)) or re.search(rf'#{n}\b', f'{p.get("title")}\n{p.get("body")}'))),
                   key=lambda p: p.get('mergedAt') or '')
    mine = repo.files(n)
    for p in again:     # naming the ticket is not enough (carehub#1077 names #787 and re-lands none of #1071): it must redo most files
        if mine and len(mine & repo.files(p['number'])) * 2 >= len(mine):
            return {'verdict': 'relanded', 'why': f'{why}; PR #{p["number"]} into {repo.default} names it and changes the same files',
                    'via': p['number']}
    return {'verdict': 'stranded', 'why': why}


def flag(repo: Repo, pr: dict, why: str) -> Optional[str]:
    """Say it once on the PR's first ticket (else the PR). Returns where it was said, or None when it already was."""
    target = (tickets(pr) or [None])[0]
    kind, num = ('issue', target) if target else ('pr', pr['number'])
    try:
        said = json.loads(repo.gh(kind, 'view', str(num), '-R', repo.name, '--json', 'comments') or '{}').get('comments', [])
    except Exception:       # noqa: BLE001 - the ticket is in another repo or gone: say it on the PR
        kind, num = 'pr', pr['number']
        said = json.loads(repo.gh('pr', 'view', str(num), '-R', repo.name, '--json', 'comments') or '{}').get('comments', [])
    mark = MARK.format(pr=pr['number'])
    if any(mark in (c.get('body') or '') for c in said):
        return None
    repo.gh(kind, 'comment', str(num), '-R', repo.name, '--body',
            f'{mark}\ndispatch: PR #{pr["number"]} ("{pr.get("title", "")[:80]}") merged into `{pr.get("baseRefName")}` at '
            f'{pr.get("mergedAt")}, and its change never reached `{repo.default}`: {why}. Its head `{(pr.get("headRefOid") or "")[:9]}` '
            f'is not on `{repo.default}`. Re-land it with a PR into `{repo.default}` (rebase its own commits on `{repo.default}`), or close '
            f'the ticket as not wanted.')
    return f'{kind} #{num}'


def check(names: list, since: Optional[str], do_flag: bool, gh: Callable[..., str] = run_gh) -> list:
    rows = []
    for name in names:
        try:
            repo = Repo(name, gh)
        except Exception as err:        # noqa: BLE001 - one unreadable repo is one line; the rest still run
            rows.append({'repo': name, 'verdict': 'unread', 'why': str(err)[:200]})
            continue
        for pr in repo.off_default(since):
            got = verdict(repo, pr)
            row = {'repo': name, 'pr': pr['number'], 'base': pr.get('baseRefName'), 'merged': pr.get('mergedAt'),
                   'tickets': tickets(pr), **got}
            if do_flag and got['verdict'] == 'stranded':
                row['flagged'] = flag(repo, pr, got['why'])
            rows.append(row)
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('repos', nargs='*', help='owner/repo (default: dispatcher.yaml repos)')
    ap.add_argument('--days', type=int, default=0, help='only PRs merged in the last N days (0: all)')
    ap.add_argument('--flag', action='store_true', help='say each stranded PR once on its ticket (else the PR)')
    ap.add_argument('--all', action='store_true', help='print every verdict, on-main too')
    args = ap.parse_args(argv)
    names = args.repos
    if not names:
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from dispatcher import steps
        names = list(steps.load_config().repos)
    since = ((dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=args.days)).strftime('%Y-%m-%dT%H:%M:%SZ') if args.days else None)
    rows = check(names, since, args.flag)
    for row in rows:
        if args.all or row['verdict'] != 'on-main':
            print(json.dumps(row))
    return 1 if any(r['verdict'] in ('stranded', 'unread') for r in rows) else 0


if __name__ == '__main__':
    sys.exit(main())
