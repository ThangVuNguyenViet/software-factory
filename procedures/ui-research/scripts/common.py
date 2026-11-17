"""What every step of the ui-research procedure shares: its input and output, and where the research folder is."""

import json
import os
import subprocess
import sys
import unicodedata
from pathlib import Path

# procedures/ui-research/scripts/ -> the software-factory repository.
REPO = Path(__file__).resolve().parents[3]
CHECK = REPO / 'pi' / 'ao-role-tools' / 'references-check.mjs'


def state():
    return json.load(sys.stdin)['state']


def finish(**outputs):
    json.dump(outputs, sys.stdout)


def project():
    """The project checkout the screen belongs to: aip's --workdir (a step itself runs from this scripts folder), at its git root."""
    workdir = Path(os.environ.get('AIP_WORKDIR') or os.getcwd())
    top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=workdir, capture_output=True, text=True, check=False)
    return Path(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else workdir


def research_root():
    """Where the topic folders go. UI_RESEARCH_HOME when set; else, in an AO session (the AO adapter), the session folder the Pi
    worker gate reads, $AO_DATA_DIR/artifacts/$AO_SESSION_ID/research; else, under any harness, the project's ship.json ui.research
    (default docs/research/ui), the folder bin/ship ui-references reads, so the research is committed with the change."""
    if os.environ.get('UI_RESEARCH_HOME'):
        return Path(os.environ['UI_RESEARCH_HOME'])
    session = os.environ.get('AO_SESSION_ID')
    if session:
        data = Path(os.environ.get('AO_DATA_DIR') or Path.home() / '.ao' / 'data')
        return data / 'artifacts' / session / 'research'
    root = project()
    try:
        research = json.loads((root / 'ship.json').read_text()).get('ui', {}).get('research')
    except (OSError, ValueError, AttributeError):
        research = None
    return root / (research if isinstance(research, str) and research else 'docs/research/ui')


def slug(text):
    keep = ''.join(c if c.isalnum() else '-' for c in text.lower())
    return '-'.join(part for part in keep.split('-') if part)[:60] or 'ui'


def reference_id(ref):
    """One reference's key on the references page and in its `verdicts` collection (page.py, bin/sdlc reference-verdicts)."""
    # The page's database takes ASCII letters, digits and `_ - . ~ : @ +` in a path: "Delirium Café" is `delirium-cafe`.
    return slug(unicodedata.normalize('NFKD', ref.get('name') or ref.get('url') or '').encode('ascii', 'ignore').decode())


def check(path, minimum):
    """The gate's own check of references.json, so the procedure and the gate cannot disagree."""
    run = subprocess.run(['node', str(CHECK), str(path), str(minimum)], capture_output=True, text=True, check=False)
    return json.loads(run.stdout) if run.stdout.strip() else {'problems': [run.stderr.strip() or 'the check failed']}
