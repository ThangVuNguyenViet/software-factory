"""What happens on the Mac after the owner presses Merge, by code, so no agent turn follows a merge.

For the merged PR's branch it finds the worktree in that repository's checkout on this Mac, records the merge beside the branch's ship
review (merged.json: the commit that merged, the commit the review showed), keeps a copy of that review folder in the main checkout, and
removes the worktree and its branch when nothing would be lost: no uncommitted change, nothing unpushed, no open PR from the branch, no
.env inside, and no process working in it. Otherwise it keeps the worktree and says why. A worktree a harness made (harness.managed_by)
is the harness's: its session's end removes it, so it is never removed here. LOOP_DRY=1 records nothing and removes nothing.

Then it settles the merge (owner, 2026-11-12: the Merge click is the verdict). It finds the commit the review page showed: the ship
report's request.json, else the newest PR commit GitHub marks `ship/reviewed` success. Then:
  seen     the merged head is that commit: close the issues the PR closes, and close out the PR's worker through the harness in use
           (harness.py close_out: a session that is idle and owns no other PR ends, any other is told the PR merged; a harness that
           runs no session here records the message).
  unseen   another commit than the page's merged: one plain note naming both commits. Nothing is reverted or proposed for revert
           (owner, 2026-11-12, every project).
  unknown  no review page is on record: one plain note. Nothing is reverted.
A merge whose code review had not finished gets one more plain line, and nothing else. No path in this file reverts anything.
A software-factory merge also runs `bin/loop factory-setup --sync-rules`, which writes software-factory's rules on its origin/main into
every set-up project's inline harness rules and leaves a project that already matches untouched, so no project needs a rules PR.
Each merge is handled once (loop/scripts/ledger.py, keyed repo, PR and merged head), whether the owner's local merge button
or GitHub's merge event sees it first; the other path only acknowledges it.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import ghcache
import harness
import ledger

from loop import CLOSES, ROOT

# The runner runs the loop with macOS's /usr/bin/python3 (3.9), which has no datetime.UTC.
UTC = timezone.utc  # noqa: UP017

REVIEWED = 'ship/reviewed'
# How many of a PR's newest commits are searched for the one the review page marked.
REVIEW_SEARCH = 5  # the ledger is the record now; this fallback only covers pages made before it
SIGNED = '\n\n---\n_Posted by the ticket loop (software-factory loop/)_'


def run(*command, cwd=None):
    return subprocess.run(command, text=True, capture_output=True, cwd=cwd)


def rest_get(repo, path):
    """One REST answer through ghcache (shared, ETag, quota floor), or None when GitHub cannot be read. No GraphQL."""
    try:
        items = ghcache.get_all(repo, path, max_pages=1)[0]
    except (ghcache.RateLimited, RuntimeError, ValueError):
        return None
    # A list path (pulls?…) stays a list; a single object (pulls/7, issues/9) comes back as a list of one.
    return items if '?' in path else (items[0] if items else None)


def pull_rest(repo, pr):
    """The merged PR in the shape the merge reaction reads: headRefName, headRefOid, baseRefName, mergeCommit, closingIssuesReferences
    (the issues its body closes with a GitHub keyword, "Closes #n"). None when GitHub cannot be read."""
    pull = rest_get(repo, f'repos/{repo}/pulls/{pr}')
    if not isinstance(pull, dict):
        return None
    numbers = dict.fromkeys(int(n) for n in CLOSES.findall(pull.get('body') or ''))
    return {
        'headRefName': pull['head']['ref'],
        'headRefOid': pull['head']['sha'],
        'baseRefName': pull['base']['ref'],
        'mergeCommit': {'oid': pull['merge_commit_sha']} if pull.get('merged_at') else None,
        'closingIssuesReferences': [{'number': n} for n in numbers],
    }


def repo_slug(checkout):
    url = run('git', '-C', str(checkout), 'remote', 'get-url', 'origin').stdout.strip()
    return re.sub(r'\.git$', '', re.sub(r'^(git@github\.com:|https://github\.com/)', '', url))


def checkout_for(repo, root=ROOT):
    """The main checkout of `repo` on this Mac: this one, or a sibling of it named after the repository. A worktree counts as its main checkout."""
    common = run('git', '-C', str(root), 'rev-parse', '--path-format=absolute', '--git-common-dir').stdout.strip()
    main = Path(common).parent if common else root
    for candidate in (main, main.parent / repo.split('/')[-1]):
        if (candidate / '.git').exists() and repo_slug(candidate).lower() == repo.lower():
            return candidate
    return None


def find_worktree(listing, branch):
    """The worktree path whose branch is `branch` in `git worktree list --porcelain` output, skipping the main checkout."""
    for block in listing.split('\n\n')[1:]:
        path = re.search(r'^worktree (.+)$', block, re.MULTILINE)
        name = re.search(r'^branch refs/heads/(.+)$', block, re.MULTILINE)
        if path and name and name.group(1) == branch and 'prunable' not in block:
            return path.group(1)
    return None


def report_folder(path, branch):
    """The ship review folder prepare.py makes for `branch` (plans/reports/ship-<slug>)."""
    return Path(path) / 'plans/reports' / f'ship-{re.sub(r"[^a-zA-Z0-9]+", "-", branch).strip("-")}'


def reasons_to_keep(dirty, unpushed, open_prs, has_env, in_use, managed=None):
    """Why a merged branch's worktree must stay; empty means removing it loses nothing. `managed` is why a harness owns it."""
    reasons = [managed] if managed else []
    if dirty:
        reasons.append('it has uncommitted changes')
    if unpushed:
        reasons.append('it has commits on no remote')
    if open_prs:
        reasons.append(f'its branch still has open PR {", ".join(str(n) for n in open_prs)}')
    if has_env:
        reasons.append('it holds a .env file')
    if in_use:
        reasons.append('a process is working in it')
    return reasons


def in_use(path):
    listed = run('lsof', '-a', '-d', 'cwd', '-F', 'n').stdout.splitlines()
    return any(line[1:] == path or line[1:].startswith(path + '/') for line in listed if line.startswith('n'))


def record(folder, pull, keep_in):
    """Writes merged.json into the review folder and copies the folder to `keep_in`. Returns what the owner should hear."""
    request = folder / 'request.json'
    if not request.exists():
        return {'reviewed': None}
    reviewed = json.loads(request.read_text())['commit']
    head = pull['headRefOid']
    (folder / 'merged.json').write_text(
        json.dumps(
            {
                'commit': head,
                'merge': pull['mergeCommit']['oid'],
                'reviewed': reviewed,
                'at': datetime.now(UTC).isoformat(timespec='seconds'),
            }
        )
        + '\n'
    )
    kept = keep_in / folder.name
    if kept.resolve() != folder.resolve():
        shutil.copytree(folder, kept, dirs_exist_ok=True)
    return {'reviewed': reviewed, 'merged_head': head, 'matches': head == reviewed, 'kept_at': str(kept)}


def ship_report_request(path):
    """request.json of bin/ship's report for the worktree at `path` (`ship request-approval` writes where it is to `<git dir>/ship-report`)."""
    pointer = run('git', '-C', str(path), 'rev-parse', '--git-path', 'ship-report').stdout.strip()
    if not pointer:
        return None
    pointer = Path(pointer) if Path(pointer).is_absolute() else Path(path) / pointer
    try:
        return json.loads((Path(pointer.read_text().strip()) / 'request.json').read_text())
    except (OSError, ValueError):
        return None


def reviewed_on_github(repo, pr):
    """The newest commit of the PR that GitHub marks `ship/reviewed` success (scripts/ship/pr-review.mjs), or None."""
    listed = run('gh', 'api', f'repos/{repo}/pulls/{pr}/commits?per_page=100', '--jq', '[.[].sha]')
    try:
        commits = json.loads(listed.stdout) if listed.returncode == 0 else []
    except ValueError:
        commits = []
    for sha in reversed(commits[-REVIEW_SEARCH:]):
        states = run(
            'gh', 'api', f'repos/{repo}/commits/{sha}/statuses', '--jq', f'[.[] | select(.context == "{REVIEWED}")][0].state // ""'
        )
        if states.stdout.strip() == 'success':
            return sha
    return None


def verdict(merged_head, reviewed):
    """seen when the merged head is the reviewed commit, unseen when another commit merged, unknown when no review is on record."""
    if not reviewed:
        return 'unknown'
    return 'seen' if merged_head == reviewed else 'unseen'


def settle_seen(repo, pr, pull):
    """Closes the issues the PR closes (GitHub skips a PR into another base) and closes out the PR's worker through the harness."""
    done = {'closed': [], 'sessions': []}
    for issue in pull.get('closingIssuesReferences') or []:
        number = issue.get('number')
        shown = rest_get(repo, f'repos/{repo}/issues/{number}')
        if isinstance(shown, dict) and shown.get('state') == 'open':
            closed = run(
                'gh',
                'issue',
                'close',
                str(number),
                '--repo',
                repo,
                '--reason',
                'completed',
                '--comment',
                f'Closed by the ticket loop: PR #{pr} merged at the commit its review page showed.' + SIGNED,
            )
            if closed.returncode == 0:
                done['closed'].append(number)
    message = (
        f'PR #{pr} merged at the commit your review page showed ({pull["headRefOid"][:9]}). Its issue is closed. '
        'Report done and stop; do not push to this branch again.'
    )
    done.update(harness.current().close_out(repo, pr, pull['headRefName'], message))
    return done


def recorded_review(repo, pr, head):
    """The code review state bin/ship review-gate last recorded for `head`: 'waived' when the owner opted out, 'none' when nothing was
    recorded. Anything but up_to_date and waived is unfinished."""
    path = ledger.root() / 'reviewed' / f'{ledger.slug(repo, pr)}.review.json'
    try:
        seen = json.loads(path.read_text()).get(head) or {}
    except (OSError, ValueError):
        seen = {}
    return 'waived' if seen.get('waived') else seen.get('review', 'none')


def review_line(review):
    """The loud line for a merge whose head had no finished code review (owner, 2026-11-12). None when the review finished."""
    if review in (None, 'up_to_date', 'waived'):
        return None
    return f'Merged without a finished code review (state: {review}).'


def settle(repo, pr, pull, reviewed, checkout, dry=False, source='github', review=None):
    """Acts on the verdict once per merge (ledger.claim on repo, pr and merged head). A second path only acknowledges."""
    head = pull['headRefOid']
    merge_commit = (pull.get('mergeCommit') or {}).get('oid')
    seen = verdict(head, reviewed)
    outcome = {'verdict': seen, 'reviewed': reviewed, 'merged_head': head}
    if dry:
        return {**outcome, 'dry': True}
    if not ledger.claim(repo, pr, head, source, reviewed=reviewed, mergeCommit=merge_commit):
        earlier = ledger.claimed(repo, pr, head) or {}
        return {**outcome, 'already': True, 'by': earlier.get('source'), **(earlier.get('outcome') or {})}
    if review is None:
        review = recorded_review(repo, pr, head)
    outcome = settle_claimed(repo, pr, head, reviewed, merge_commit, review=review, pull=pull)
    ledger.finish(repo, pr, head, outcome)
    return outcome


def sync_shared_rules(repo, root=ROOT):
    """After a software-factory merge: bring every factory project's inline rules up to software-factory's main. None for other repos."""
    if repo_slug(root).lower() != (repo or '').lower():
        return None
    done = run(sys.executable, str(root / 'bin' / 'loop'), 'factory-setup', '--sync-rules', cwd=root)
    lines = (done.stdout + done.stderr).strip().splitlines()
    # The SDLC (sf#162): bring the main checkout's sdlc/WORKFLOW.md, which every repository's AGENTS.md points at, up to this merge,
    # and say which repository's block is missing or edited. Harness-agnostic, like the rules above.
    sdlc = run(sys.executable, str(root / 'bin' / 'sdlc'), 'sync', 'pull', cwd=root)
    lines += ['SDLC: ' + line for line in (sdlc.stdout + sdlc.stderr).strip().splitlines()]
    return {'ok': done.returncode == 0 and sdlc.returncode == 0, 'lines': lines[-40:]}


def settle_claimed(repo, pr, head, reviewed, merge_commit, review=None, rebased=None, pull=None):
    """The merge reaction, run only by the path that claimed the merge. A head the merge button rebased onto current main counts as
    the reviewed commit: the click named `rebased['from']`, the gate passed on `rebased['to']`."""
    if pull is None:
        pull = pull_rest(repo, pr) or {'headRefName': None, 'headRefOid': head}
        pull['mergeCommit'] = pull.get('mergeCommit') or {'oid': merge_commit}
    page_sha = reviewed
    if rebased and rebased.get('from') == reviewed and rebased.get('to') == head:
        page_sha = head
    seen = verdict(head, page_sha)
    outcome = {'verdict': seen, 'reviewed': reviewed, 'merged_head': head, **({'rebased': rebased} if rebased else {})}
    line = review_line(review)
    if review is not None:
        outcome['review'] = review
    if line:
        outcome['review_warning'] = line
    if seen == 'seen':
        outcome.update(settle_seen(repo, pr, pull))
    else:
        outcome['note'] = evidence_note(seen, reviewed, head)
    rules = sync_shared_rules(repo)
    if rules is not None:
        outcome['rules_synced'] = rules
    return outcome


def evidence_note(seen, reviewed, head):
    """The one plain note for a merge without matching review evidence. Never a revert, never a revert proposal."""
    if seen == 'unseen':
        return f'The review page showed `{reviewed}`; the merged head is `{head}`.'
    return f'No review page is on record for this PR; the merged head is `{head}`.'


def after_merge(repo, pr):
    """Records and cleans up after the merge, then settles it (see the module's docstring)."""
    dry = bool(os.environ.get('LOOP_DRY'))
    outcome, pull, reviewed, checkout = cleanup(repo, pr, dry)
    if pull is None:
        return outcome
    reviewed = reviewed or ledger.reviewed(repo, pr) or reviewed_on_github(repo, pr)
    outcome['settled'] = settle(repo, pr, pull, reviewed, checkout, dry)
    return outcome


def cleanup(repo, pr, dry):
    """(outcome, the merged PR, the reviewed commit on record here, the repository's checkout)."""
    pull = pull_rest(repo, pr)
    if pull is None:
        return {'error': f'GitHub could not be read for PR {pr} (REST, through ghcache)'}, None, None, None
    if not pull['mergeCommit']:
        return {'error': f'PR {pr} is not merged'}, None, None, None
    branch = pull['headRefName']
    checkout = checkout_for(repo)
    if not checkout:
        return {'branch': branch, 'worktree': None, 'note': f'no checkout of {repo} on this Mac'}, pull, None, None
    path = find_worktree(run('git', '-C', str(checkout), 'worktree', 'list', '--porcelain').stdout, branch)
    if not path:
        return {'branch': branch, 'worktree': None}, pull, None, checkout
    outcome = {'branch': branch, 'worktree': path}
    folder = report_folder(path, branch)
    if folder.exists() and not dry:
        outcome['record'] = record(folder, pull, checkout / 'plans/reports')
    reviewed = (outcome.get('record') or {}).get('reviewed') or (ship_report_request(path) or {}).get('commit')
    owner = repo.split('/')[0]
    opened = rest_get(repo, f'repos/{repo}/pulls?state=open&head={owner}:{branch}&per_page=100')
    keep = reasons_to_keep(
        dirty=bool(run('git', '-C', path, 'status', '--porcelain').stdout.strip()),
        unpushed=bool(run('git', '-C', path, 'log', '--oneline', 'HEAD', '--not', '--remotes').stdout.strip()),
        open_prs=[p['number'] for p in opened] if isinstance(opened, list) else ['(could not ask GitHub)'],
        has_env=any(Path(path).glob('.env*')),
        in_use=in_use(path),
        managed=harness.managed_by(path),
    )
    if keep:
        outcome['kept'] = keep
    elif dry:
        outcome['would_remove'] = True
    else:
        removed = run('git', '-C', str(checkout), 'worktree', 'remove', path)
        outcome['removed'] = removed.returncode == 0 or removed.stderr.strip()[-300:]
        if removed.returncode == 0:
            # Its commits are on the remote (nothing unpushed), so the local branch name is all that goes.
            run('git', '-C', str(checkout), 'branch', '-D', branch)
    return outcome, pull, reviewed, checkout


def merge_lines(outcome):
    """The after-merge notes for the merged PR, in the merge event's printed outcome (on_github.py posts nothing on GitHub)."""
    lines = []
    settled = (outcome or {}).get('settled') or {}
    seen = (outcome or {}).get('record') or {}
    if settled.get('already'):
        lines.append(f'Already handled by the {settled.get("by") or "other"} path; this event only acknowledges it.')
        return lines
    if settled.get('review_warning'):
        lines.append(f'**{settled["review_warning"]}**')
    if settled.get('verdict') == 'seen':
        lines.append(f'It merged the commit you reviewed (`{settled["reviewed"][:9]}`).')
        if settled.get('closed'):
            lines.append('Closed ' + ', '.join(f'#{n}' for n in settled['closed']) + '.')
        for session in settled.get('sessions', []):
            done = {'kill': 'ended', 'tell': 'told to report done and stop'}[session['how']]
            lines.append(f'Session `{session["id"]}` {done}' + ('.' if session['ok'] else ' (the harness did not answer; do it by hand).'))
        for told in settled.get('recorded', []):
            lines.append(f'The worker is told through the harness: {told["how"]} ({told["recorded"]}).')
        if settled.get('sessions_error'):
            lines.append(f'The worker was not told: {settled["sessions_error"]}.')
    elif settled.get('note'):
        lines.append(f'**{settled["note"]}**')
    elif seen.get('reviewed'):
        if seen['matches']:
            lines.append(f'It merged the commit you reviewed (`{seen["reviewed"][:9]}`).')
        else:
            lines.append(
                f'It merged `{seen["merged_head"][:9]}`, not the reviewed `{seen["reviewed"][:9]}`: the commits after the review merged unreviewed.'
            )
    if outcome and outcome.get('removed') is True:
        lines.append(f'Its worktree is removed: `{outcome["worktree"]}`.')
    elif outcome and outcome.get('kept'):
        lines.append(f'Its worktree stays because {" and ".join(outcome["kept"])}: `{outcome["worktree"]}`.')
    elif outcome and outcome.get('error'):
        lines.append(f'After-merge cleanup did not run: {outcome["error"]}.')
    return lines
