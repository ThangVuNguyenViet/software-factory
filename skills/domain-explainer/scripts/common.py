"""What every step of the explainer procedure shares: its input, its output and plain failures."""
import json
import subprocess
import sys
from pathlib import Path

# skills/domain-explainer/scripts/ -> the repository, which holds explainer/.
REPO = Path(__file__).resolve().parents[3]


def state():
    return json.load(sys.stdin)['state']


def finish(**outputs):
    json.dump(outputs, sys.stdout)


def node(script, *args):
    """Runs one of explainer/'s scripts. Its own output goes to stderr, because a step's stdout is its JSON result."""
    return subprocess.run(['node', str(REPO / 'explainer' / script), *args], text=True, capture_output=True)
