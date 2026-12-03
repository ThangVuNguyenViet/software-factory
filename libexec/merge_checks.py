"""The merge checks and the repository list (sdlc/merge-checks.json), and the owner's Merge answer (check 2).

The owner's Merge is an Orca decision gate (owner, 2026-11-29): the review-artifact skill raises
`orca orchestration gate-create --task <id> --question "<owner/repo>#<pr> at <head sha>: Merge, Send back or Hold? ..." --options
'["Merge","Send back","Hold"]'` and the coordinator resolves it with the person's answer. Orca keeps it in its orchestration database
(table decision_gates); `merge_answer` reads that read-only, accepts a resolved gate whose question names the repository, the PR and the
head, and records the answer in the ship ledger (loop/scripts/ledger.py decisions/) so it outlives the database. Orca does not record
who resolved a gate; the gate is the person's answer relayed by the coordinator.

Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): `merge_refusal` still says why a merge would
have been refused, and its callers (libexec/ship-merge, libexec/gh-shim) print that as a note and merge anyway.

Runs on macOS's /usr/bin/python3 (3.9).
"""

import json
import os
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))
import ledger

MERGE, SEND_BACK, HOLD = 'Merge', 'Send back', 'Hold'
OPTIONS = [MERGE, SEND_BACK, HOLD]
SHA = re.compile(r'\b[0-9a-f]{7,40}\b')


def config(path=None):
    return json.loads(Path(path or os.environ.get('SDLC_SPEC') or ROOT / 'sdlc' / 'merge-checks.json').read_text())


def repo_entry(slug, cfg=None):
    """The config entry for `slug` (by slug or alias), or None."""
    for entry in (cfg or config())['repos']:
        if slug.lower() in [entry['slug'].lower(), *[a.lower() for a in entry.get('aliases', [])]]:
            return entry
    return None


def review_required(slug, cfg=None):
    """A repository not listed is `required`; software-factory is `own-merge` (no Merge answer, but still a review page)."""
    return (repo_entry(slug, cfg) or {}).get('review', 'required') == 'required'


def orca_db():
    return Path(os.environ.get('SHIP_ORCA_DB') or Path.home() / 'Library' / 'Application Support' / 'orca' / 'orchestration.db')


def resolved_gates(db=None):
    """Every resolved Orca decision gate: [{id, task, question, resolution, at}], newest last. [] when Orca's database is not here."""
    path = Path(db) if db else orca_db()
    if not path.exists():
        return []
    try:
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
        try:
            rows = conn.execute(
                "SELECT id, task_id, question, resolution, resolved_at FROM decision_gates WHERE status = 'resolved' ORDER BY resolved_at"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    return [{'id': r[0], 'task': r[1], 'question': r[2] or '', 'resolution': (r[3] or '').strip(), 'at': r[4]} for r in rows]


def names_head(question, repo, pr, head):
    """Whether a gate's question is about `repo#pr` at `head`: it names the PR (owner/repo#n or its URL) and a 7+ character prefix of the head."""
    about = re.search(rf'{re.escape(repo)}#{pr}\b', question, re.IGNORECASE) or re.search(
        rf'github\.com/{re.escape(repo)}/pull/{pr}\b', question, re.IGNORECASE
    )
    return bool(about) and any(head.startswith(sha) for sha in SHA.findall(question.lower()))


def pick_of(resolution):
    """Merge, Send back or Hold from a gate's resolution text, else None."""
    text = resolution.strip().lower()
    return next((o for o in OPTIONS if text.startswith(o.lower())), None)


def ledger_pick(repo, pr, head, patch=None):
    """The pick recorded in the ship ledger for this head (or the same patch-id), latest wins; None."""
    folder = ledger.root() / 'decisions'
    prefix = f'{ledger.slug(repo, pr)}@'
    found = None
    for path in sorted(folder.glob(re.sub(r'([*?\[])', r'[\1]', prefix) + '*.json')) if folder.is_dir() else []:
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if path.stem[len(prefix) :] == head or (patch and patch in (record.get('patchId'), record.get('patch_id'))):
            found = record.get('pick') or found
    return found


def merge_answer(repo, pr, head, patch=None, gates=None):
    """(pick, where) for repo#pr at head: the answer on its Orca gate or in the ship ledger; (None, why) when there is none. A resolved
    Merge gate is recorded in the ledger on the way."""
    pick = ledger_pick(repo, pr, head, patch)
    if pick:
        return pick, 'ship ledger'
    mine = [g for g in (resolved_gates() if gates is None else gates) if names_head(g['question'], repo, pr, head)]
    for gate in reversed(mine):
        pick = pick_of(gate['resolution'])
        if pick:
            if len(head) == 40:
                ledger.record_decision(
                    repo, pr, head, pick, via='orca-gate', by=f'orca gate {gate["id"]}', approval=gate['id'], patch_id=patch
                )
            return pick, f'Orca gate {gate["id"]}'
    if mine:
        return None, f'the Orca gate {mine[-1]["id"]} was resolved {mine[-1]["resolution"]!r}, not Merge, Send back or Hold'
    return None, 'no resolved Orca decision gate names this PR and head'


def merge_refusal(repo, pr, head, patch=None, gates=None):
    """Check 2 as a refusal: why `repo#pr` must not merge at `head`, or None. A repository whose review is `own-merge` is exempt from the answer."""
    if not review_required(repo):
        return None
    pick, where = merge_answer(repo, pr, head, patch, gates)
    if pick == MERGE:
        return None
    if pick:
        return f'{repo}#{pr} at {head[:12]} was decided {pick}, not Merge ({where})'
    return (
        f'{repo}#{pr} has no Merge answer for head {head[:12]}: {where}. Its review page needs an Orca decision gate '
        '(`orca orchestration gate-create --task <id> --question "<owner/repo>#<pr> at <head sha>: Merge, Send back or Hold?" '
        '--options \'["Merge","Send back","Hold"]\'`) the person answers Merge'
    )
