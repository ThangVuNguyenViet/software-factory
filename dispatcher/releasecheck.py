"""The stuck-release check (sf#948; carehub docs/carehub-auto-deploy-design.md, Q7 B, owner 7 Dec 2026): every CareHub merge to main
is looked at 30 minutes and 3 hours after it lands; one that has not reached staging becomes one line on the owner's waiting list,
`CareHub release <sha> stuck: <state>`.

CareHub releases from the owner's Mac, never on GitHub Actions or a runner (owner, 9 Dec 2026; carehub ADR-0024): the Mac's
`release-from-mac.sh` writes a commit status `CareHub release` on the commit it releases (pending when it starts, success when staging
passed or when nothing CareHub builds from changed, failure with the reason). So this reads commit statuses, not workflow runs.

A merge has reached staging when it, or a later commit of main, has a success: the Mac always releases main's newest commit, so a merge
that landed while another release ran is released with the next one. Every merge on main is read, whoever merged it (the dispatcher's
Merge, an ad hoc worker's `ship/merge.mjs`, GitHub's button): the 5 Dec stop happened on merges the dispatcher did not make.

  - at 30 minutes: stuck when no release started for it (no status on it or a later commit, and none running on an earlier one: the
    Mac's LaunchAgent is not loaded, or the Mac sleeps), or when the newest release that would carry it failed;
  - at 3 hours: stuck unless it reached staging (a release that runs that long has hung).

The line goes when it reached staging. One line per repo: the newest stuck merge, with how many earlier ones wait with it. Plain code
in the dispatcher's tick, reading GitHub at most every READ_EVERY seconds; no loop of its own.
"""

import calendar
import json
import time
from pathlib import Path
from typing import Callable, Optional

REPOS = ('Braise-Lab/carehub',)
CONTEXT = 'CareHub release'
FIRST_LOOK = 30 * 60
SECOND_LOOK = 3 * 3600
LOOK_BACK = 3 * 86400          # merges older than this are not read; a newer success clears them anyway
READ_EVERY = 5 * 60
NEWEST = 30                    # commits whose statuses are read per look: the newest stuck merge is what the line names


def _ts(text: str) -> float:
    return float(calendar.timegm(time.strptime(text, '%Y-%m-%dT%H:%M:%SZ')))


def check_release(sha: str, age: float, newer: list) -> Optional[str]:
    """None when the merge `sha` reached staging, else why it is stuck. `newer` lists main's commits from the newest down to the
    commit just older than `sha`, each {sha, state}: state is the newest `CareHub release` status on that commit (success, pending,
    failure, error) or None. The list must include `sha` itself."""
    at = next(i for i, c in enumerate(newer) if c['sha'] == sha)
    carried = newer[:at + 1]              # it and every later commit: a release of any of them carries it
    if any(c['state'] == 'success' for c in carried):
        return None
    if age < FIRST_LOOK:
        return None
    latest = next((c for c in carried if c['state']), None)
    if latest and latest['state'] in ('failure', 'error'):
        return f'release of {latest["sha"][:12]} failed' + (f': {latest["description"]}' if latest.get('description') else '')
    if age >= SECOND_LOOK:
        if latest:
            return f'release of {latest["sha"][:12]} still not past staging after {int(age // 3600)} h'
        return f'no release started in {int(age // 3600)} h (is the Mac awake and its release LaunchAgent loaded?)'
    if latest:
        return None                                   # running: looked at again at 3 hours
    if any(c['state'] == 'pending' for c in newer[at + 1:]):
        return None                                   # an earlier release still runs; the Mac takes this one after it
    return 'no release started (is the Mac awake and its release LaunchAgent loaded?)'


def _gh_json(gh: Callable, *args):
    return json.loads(gh('api', *args) or 'null')


def read(repo: str, gh: Callable, now: float) -> list:
    """Main's commits of the last LOOK_BACK, newest first: {sha, merge, at, state, description}."""
    since = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now - LOOK_BACK))
    rows = (_gh_json(gh, f'repos/{repo}/commits?sha=main&since={since}&per_page={NEWEST}') or [])[:NEWEST]
    out = []
    for row in rows:
        statuses = _gh_json(gh, f'repos/{repo}/commits/{row["sha"]}/statuses?per_page=100') or []
        mine = [s for s in statuses if s.get('context') == CONTEXT]      # newest first, as GitHub lists them
        out.append({'sha': row['sha'], 'merge': len(row.get('parents') or []) > 1,
                    'at': _ts(row['commit']['committer']['date']),
                    'state': mine[0]['state'] if mine else None, 'description': mine[0].get('description') if mine else None})
        if mine and mine[0]['state'] == 'success':
            break                                     # every older merge is carried by this one: no more statuses to read
    return out


def stuck(repo: str, commits: list, now: float) -> Optional[dict]:
    """The waiting-list line for `repo`, or None."""
    found = []
    for c in commits:
        if not c['merge']:
            continue
        why = check_release(c['sha'], now - c['at'], commits)
        if why:
            found.append((c, why))
    if not found:
        return None
    c, why = found[0]
    sha = c['sha'][:12]
    more = len(found) - 1
    return {'key': f'release:{repo}', 'task': None, 'url': f'https://github.com/{repo}/commit/{c["sha"]}',
            'title': f'CareHub release {sha} stuck: {why}',
            'what': (f'{more} earlier merge{"" if more == 1 else "s"} wait{"s" if more == 1 else ""} with it. ' if more else '')
                    + 'Releases run on the Mac (tenants/carehub/deploy/release/release-from-mac.sh, LaunchAgent '
                      'asia.ecomeasy.carehub.release, logs in ~/tmp/carehub-release/runs); `release-from-mac.sh --again` tries the '
                      'newest commit once more. The line goes when a release of it or a later merge passes staging'}


def lines(state: Path, gh: Callable, now: Optional[float] = None, repos=REPOS) -> list:
    """This tick's lines; GitHub is read at most every READ_EVERY seconds, the lines kept in between (state/release-check.json).
    A read that fails keeps the last lines: a GitHub outage never adds or clears one."""
    now = time.time() if now is None else now
    path = Path(state) / 'release-check.json'
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        kept = {}
    if now - kept.get('at', 0) < READ_EVERY:
        return kept.get('lines', [])
    out = []
    for repo in repos:
        try:
            line = stuck(repo, read(repo, gh, now), now)
        except Exception:                             # noqa: BLE001 -- gh down or a changed answer: keep what was there
            line = next((l for l in kept.get('lines', []) if l['key'] == f'release:{repo}'), None)
        if line:
            out.append(line)
    Path(state).mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'at': now, 'lines': out}, indent=1) + '\n')
    return out
