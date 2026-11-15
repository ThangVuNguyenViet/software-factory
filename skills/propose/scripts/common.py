"""What every step of the propose procedure shares: its input, its output, the bin/ scripts it runs and the checkout it works on."""

import json
import os
import subprocess
import sys
from pathlib import Path

# skills/propose/scripts/ -> the software-factory repository, which holds bin/sdlc.
REPO = Path(__file__).resolve().parents[3]


def state():
    return json.load(sys.stdin)['state']


def finish(**outputs):
    json.dump(outputs, sys.stdout)


def checkout():
    """The project checkout the run proposes for: aip's --workdir. A step itself runs from this scripts folder."""
    return Path(os.environ.get('AIP_WORKDIR') or os.getcwd())


def tool(name, *arguments, stdin=None):
    """Runs one of `bin/sdlc`'s steps in the checkout and returns its JSON. Its errors go to stderr, because a step's stdout is its result."""
    call = subprocess.run([str(REPO / 'bin' / 'sdlc'), name, *arguments], capture_output=True, text=True, cwd=checkout(), input=stdin)
    if call.returncode != 0:
        sys.exit(f'propose: {name} failed:\n{call.stderr.strip() or call.stdout.strip()}')
    return json.loads(call.stdout)


def save(folder, name, value):
    path = Path(folder) / name
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + '\n')
    return str(path)
