"""One test of an Orca plugin, for the red check (sf#797): `python3 plugintest.py <test name>` in the plugin's folder.

A plugin's tests import `orca/testing`, which only `orca plugin test` resolves, and it runs every test with no name filter. This runs it and
answers for the named test alone from its own result line (node:test's ✔/✖), so another failing test of the plugin neither reds nor greens it.
Exit 0 when it passed, 1 with its failure when it failed, 1 with "No tests found" (a wrong-reason red) when the run never reported it."""
from __future__ import annotations

import re
import subprocess
import sys


def result(output: str, name: str) -> tuple:
    """(exit code, what to print) for `name` in the output of `orca plugin test`."""
    mark = re.compile(r'^\s*([✔✖])\s+' + re.escape(name) + r'\s+\([\d.]+m?s\)\s*$')
    lines = output.splitlines()
    hits = [(i, m.group(1)) for i, ln in enumerate(lines) if (m := mark.match(ln))]
    if not hits:
        return 1, f'No tests found matching {name!r}\n{output[-2000:]}'
    if all(sign == '✔' for _, sign in hits):
        return 0, f'✔ {name}'
    # the failure's detail: under "failing tests:", the lines after the test's ✖ line up to the next ✖ line
    at = hits[-1][0]
    detail = []
    for ln in lines[at + 1:]:
        if re.match(r'^\s*[✖✔ℹ]\s', ln):
            break
        detail.append(ln)
    return 1, '\n'.join([f'✖ {name}', *detail])


def main(argv: list) -> int:
    name = argv[1]
    try:
        done = subprocess.run(['orca', 'plugin', 'test', '.'], capture_output=True, text=True, check=False, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as err:     # no orca here, or a hung run: the red check reads it as a run that could not run
        print(f'orca could not run: {err}')
        return 124
    code, text = result(done.stdout + done.stderr, name)
    print(text)
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv))
