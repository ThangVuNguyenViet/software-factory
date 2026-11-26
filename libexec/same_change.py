"""Merge at a rebased head with no new card when its content is the one the person approved (token retro 1).

The person approves a PR at one head. A rebase that changes nothing of the PR's own diff (main moved under it, no conflict
resolved into it) gives a new head with the same `git patch-id --stable` of `git diff <merge-base> <head>`. Then the merge step
merges at the new head without asking again, and says so: "Merged at <new>: same content as approved at <old>, only rebased
(patch-id <id>)." A different patch-id, or checks that are not green on the new head, ask again.

The decision record keeps the approved patch-id next to the approved sha (`approved()`), so the merge step compares with what the
person saw, not with what the branch holds now. Each caller reads its diff and checks its own way (`gh pr diff`, a local
`git diff`, REST) and hands the text here; nothing in this module talks to GitHub.
"""

import subprocess

UNMOVED, SAME, ASK = 'unmoved', 'same', 'ask'


def patch_id(diff):
    """`git patch-id --stable` of a diff (text or bytes): stable across line offsets, None for an empty diff."""
    data = diff.encode() if isinstance(diff, str) else diff or b''
    if not data.strip():
        return None
    done = subprocess.run(['git', 'patch-id', '--stable'], input=data, capture_output=True, check=False)
    found = done.stdout.decode().split()
    return found[0] if found else None


def local_patch_id(base, head, cwd=None):
    """The patch-id of `head`'s own change over `base` (its merge base with it), from a local checkout; None when git cannot tell."""
    merge_base = subprocess.run(['git', 'merge-base', base, head], cwd=cwd, capture_output=True, text=True, check=False).stdout.strip()
    if not merge_base:
        return None
    diff = subprocess.run(['git', 'diff', '--binary', merge_base, head], cwd=cwd, capture_output=True, check=False).stdout
    return patch_id(diff)


def approved(head, pid):
    """The fields a decision record keeps for the approved head."""
    return {'approvedHead': head, 'approvedPatchId': pid}


def checks_green(rollup):
    """(green, why) of a `gh pr view --json statusCheckRollup` list: every check finished and passed (none at all is green)."""
    bad = []
    for check in rollup or []:
        name = check.get('name') or check.get('context') or '?'
        if check.get('__typename') == 'StatusContext' or 'state' in check and 'conclusion' not in check:
            state = (check.get('state') or '').upper()
            if state != 'SUCCESS':
                bad.append(f'{name} {state.lower() or "pending"}')
            continue
        if (check.get('status') or 'COMPLETED').upper() != 'COMPLETED':
            bad.append(f'{name} {check.get("status", "").lower()}')
        elif (check.get('conclusion') or '').upper() not in ('SUCCESS', 'NEUTRAL', 'SKIPPED'):
            bad.append(f'{name} {(check.get("conclusion") or "no conclusion").lower()}')
    return (not bad, '; '.join(bad))


def rule(approved_head, approved_pid, head, pid, green, why_not_green=''):
    """(outcome, words): UNMOVED merges as approved; SAME merges at the new head with no card; ASK says why the person is asked
    again."""
    if head == approved_head:
        return UNMOVED, ''
    if not approved_pid:
        return ASK, f'the head moved to {head[:12]} and the approval at {approved_head[:12]} recorded no patch-id'
    if not pid or pid != approved_pid:
        return ASK, (f'the head moved to {head[:12]} and its content changed since the approval at {approved_head[:12]} '
                     f'(patch-id {(pid or "none")[:12]}, approved {approved_pid[:12]})')  # fmt: skip
    if not green:
        return ASK, f'{head[:12]} has the approved content but its checks are not green: {why_not_green or "unknown"}'
    return SAME, said(approved_head, head, pid)


def said(old, new, pid):
    return f'Merged at {new[:12]}: same content as approved at {old[:12]}, only rebased (patch-id {pid[:12]}).'
