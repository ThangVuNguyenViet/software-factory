#!/usr/bin/env python3
"""Token retro 1, the measure: merge cards per PR over a repository's last merged PRs, as they were and as replayed with the
same-content rule (libexec/same_change.py), from Pane's approvals (read-only) and git.

  tools/merge-card-replay.py --repo OWNER/NAME --checkout DIR [--last 10] [--db ~/.pane/sessions.db] [--json]

A card counts for a PR when its title names "<name> #<n>". A merge card names the head it merges at ("merge #n at <sha>", "only at
head <sha>"). Replayed: a merge card that follows an answered Merge for the same PR at another head is not needed when the patch-id
of that head over main at its card's time equals the approved head's over main at the approval's time (the head's own diff,
`git diff <merge-base> <head> | git patch-id --stable`). Checks are not replayed: every one of these heads merged, so they were green.
"""

import argparse
import json
import re
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'libexec'))
import same_change

SHA = re.compile(r'\bat (?:head |the reviewed head )?([0-9a-f]{7,40})\b')


def git(checkout, *args):
    return subprocess.run(['git', *args], cwd=checkout, capture_output=True, text=True, check=False).stdout.strip()


def merged_prs(repo, last):
    done = subprocess.run(['gh', 'pr', 'list', '--repo', repo, '--state', 'merged', '--limit', str(last), '--json', 'number,title,mergedAt'],
                          capture_output=True, text=True, check=True)  # fmt: skip
    return json.loads(done.stdout)


def cards(db, name, number):
    rows = sqlite3.connect(f'file:{db}?mode=ro', uri=True).execute(
        "select created_at, state, item_json from approvals where addressee = 'person' and item_json like ? order by created_at",
        (f'%{name} #{number}%',),
    )
    out = []
    for created, state, item in rows:
        item = json.loads(item or '{}')
        title = item.get('title') or ''
        if not re.search(rf'\b{re.escape(name)} #{number}\b', title):
            continue
        texts = [title] + [c.get('label', '') + ' ' + c.get('detail', '') for c in item.get('choices') or []]
        merge_choice = next((c for c in item.get('choices') or [] if 'merge' in (c.get('label') or '').lower()), None)
        head = next((m.group(1) for text in texts if 'merge' in text.lower() for m in [SHA.search(text)] if m), None)
        answer = item.get('answerSummary') or ''
        out.append({'at': created, 'state': state, 'title': title, 'head': head, 'answer': answer,
                    'merge_card': bool(merge_choice and head), 'merged': answer.lower().startswith(('merge', 'do what is recommended: merge'))})  # fmt: skip
    return out


def main_at(checkout, ms, head=None):
    """main's first-parent commit before `ms`. A PR that landed fast-forward put its own commits on that chain with their earlier
    dates, so a non-merge commit that `head` already contains is the PR's own and is passed over."""
    when = datetime.fromtimestamp(ms / 1000, tz=UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
    for line in git(checkout, 'rev-list', '--first-parent', '--parents', f'--before={when}', 'origin/main').splitlines():
        commit, *parents = line.split()
        own = (
            head
            and len(parents) == 1
            and subprocess.run(['git', 'merge-base', '--is-ancestor', commit, head], cwd=checkout, check=False).returncode == 0
        )
        if not own:
            return commit
    return ''


def pid_at(checkout, head, ms):
    full = git(checkout, 'rev-parse', '--verify', '-q', f'{head}^{{commit}}')
    if not full:
        subprocess.run(['git', 'fetch', '-q', 'origin', head], cwd=checkout, capture_output=True, check=False)
        full = git(checkout, 'rev-parse', '--verify', '-q', f'{head}^{{commit}}')
    return (same_change.local_patch_id(main_at(checkout, ms, full), full, cwd=checkout) if full else None), full


def changed_lines(checkout, head, ms):
    base = git(checkout, 'merge-base', main_at(checkout, ms, head), head)
    text = git(checkout, 'diff', base, head)
    return [line for line in text.splitlines() if line[:1] in '+-' and not line.startswith(('+++', '---'))]


def content_lines(checkout, approved, card):
    """How many changed lines differ between the approved head's own diff and the re-asked head's: 0 is a pure rebase."""
    import difflib

    old = changed_lines(checkout, approved['head'], approved['at'])
    new = changed_lines(checkout, card['head'], card['at'])
    return sum(1 for line in difflib.ndiff(old, new) if line[:2] in ('- ', '+ '))


def replay(checkout, pr_cards):
    """(cards now, cards with the rule, [the re-asks with the patch-ids compared])."""
    approved, saved, reasks = None, 0, []
    for card in pr_cards:
        if card['merge_card'] and approved and card['head'] and not approved['head'].startswith(card['head'][:7]):
            old, _ = pid_at(checkout, approved['head'], approved['at'])
            new, _ = pid_at(checkout, card['head'], card['at'])
            same = bool(old and old == new)
            saved += same
            files = git(
                checkout,
                'diff',
                '--shortstat',
                git(checkout, 'merge-base', main_at(checkout, card['at'], card['head']), card['head']),
                card['head'],
            )
            moved = content_lines(checkout, approved, card)
            reasks.append({'approved': approved['head'], 'asked': card['head'], 'approvedPatchId': old, 'askedPatchId': new, 'same': same,
                           'title': card['title'], 'diff': files, 'contentLines': moved})  # fmt: skip
        if card['merge_card'] and card['merged']:
            approved = card
    return len(pr_cards), len(pr_cards) - saved, reasks


def run(repo, checkout, last, db):
    name = repo.split('/')[1]
    subprocess.run(['git', 'fetch', '-q', 'origin'], cwd=checkout, capture_output=True, check=False)
    rows = []
    for pr in merged_prs(repo, last):
        found = cards(db, name, pr['number'])
        before, after, reasks = replay(checkout, found)
        rows.append({'pr': pr['number'], 'title': pr['title'], 'before': before, 'after': after, 'reasks': reasks})
    return {'repo': repo, 'rows': rows, 'before': sum(r['before'] for r in rows), 'after': sum(r['after'] for r in rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--repo', required=True)
    parser.add_argument('--checkout', required=True)
    parser.add_argument('--last', type=int, default=10)
    parser.add_argument('--db', default=str(Path.home() / '.pane' / 'sessions.db'))
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    result = run(args.repo, args.checkout, args.last, args.db)
    if args.json:
        print(json.dumps(result, indent=1))
        return
    for row in result['rows']:
        print(f'#{row["pr"]}: {row["before"]} card(s) -> {row["after"]}  {row["title"][:60]}')
        for r in row['reasks']:
            print(
                f'   re-ask {r["approved"][:7]} -> {r["asked"][:7]}: patch-id {(r["approvedPatchId"] or "-")[:12]} vs {(r["askedPatchId"] or "-")[:12]} {"SAME" if r["same"] else "differs"}'
            )
    print(f'{result["repo"]}: {result["before"]} cards before, {result["after"]} with the rule')


if __name__ == '__main__':
    main()
