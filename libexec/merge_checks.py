"""The merge check and the repository list (sdlc/merge-checks.json).

The rule audit (owner, 6 Dec 2026) kept one merge check, a ticket for each Not done line and STUB, as a warning; checks 1 to 3 (review
page names the head, the owner's Merge answer, local/gate) were deleted because the dispatcher records the review page and the owner's
Merge from facts on the issue.

Runs on macOS's /usr/bin/python3 (3.9).
"""

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def config(path=None):
    return json.loads(Path(path or os.environ.get('SDLC_SPEC') or ROOT / 'sdlc' / 'merge-checks.json').read_text())


def repo_entry(slug, cfg=None):
    """The config entry for `slug` (by slug or alias), or None."""
    for entry in (cfg or config())['repos']:
        if slug.lower() in [entry['slug'].lower(), *[a.lower() for a in entry.get('aliases', [])]]:
            return entry
    return None
