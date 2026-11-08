#!/usr/bin/env python3
"""Checks the explainer's JSON: its shape and the checks before posting (explainer/check-explainer.mjs).

stdin:  {"state": {"explainer": str}}
stdout: {"checked": str}
On a problem the step fails with one line per problem; fix the JSON and resume the run, which runs this step again.
"""
import sys

from common import finish, node, state

current = state()
result = node('check-explainer.mjs', current['explainer'])
if result.returncode:
    sys.exit(f'domain-explainer: fix these in {current["explainer"]}, then resume:\n{result.stdout.strip() or result.stderr.strip()}')
finish(checked=current['explainer'])
