"""What every step of the ui-research procedure shares: its input and output, and where the research folder is."""

import json
import os
import subprocess
import sys
from pathlib import Path

# procedures/ui-research/scripts/ -> the software-factory repository.
REPO = Path(__file__).resolve().parents[3]
CHECK = REPO / 'pi' / 'ao-role-tools' / 'references-check.mjs'


def state():
    return json.load(sys.stdin)['state']


def finish(**outputs):
    json.dump(outputs, sys.stdout)


def research_root():
    """The session's research folder, which the worker gate reads: $AO_DATA_DIR/artifacts/$AO_SESSION_ID/research.
    Outside an AO session (tests, a person at a terminal) UI_RESEARCH_HOME replaces it."""
    if os.environ.get('UI_RESEARCH_HOME'):
        return Path(os.environ['UI_RESEARCH_HOME'])
    session = os.environ.get('AO_SESSION_ID')
    if not session:
        sys.exit('ui-research: no AO_SESSION_ID, so there is no session research folder; set UI_RESEARCH_HOME to choose one.')
    data = Path(os.environ.get('AO_DATA_DIR') or Path.home() / '.ao' / 'data')
    return data / 'artifacts' / session / 'research'


def slug(text):
    keep = ''.join(c if c.isalnum() else '-' for c in text.lower())
    return '-'.join(part for part in keep.split('-') if part)[:60] or 'ui'


def check(path, minimum):
    """The gate's own check of references.json, so the procedure and the gate cannot disagree."""
    run = subprocess.run(['node', str(CHECK), str(path), str(minimum)], capture_output=True, text=True, check=False)
    return json.loads(run.stdout) if run.stdout.strip() else {'problems': [run.stderr.strip() or 'the check failed']}
