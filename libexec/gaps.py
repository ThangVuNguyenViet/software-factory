"""A PR description's stated gaps (sf#206): the bullets under a `Not done`, `Still missing` or `Not done here` heading.

Read one way by the gaps stage (`libexec/sdlc-check`, which requires each to link an open ticket the PR does not carry) and the
ticket loop (`loop/scripts/loop.py`, where a link in a gap never names a ticket the PR carries, sf#284).
"""

import re

GAP_HEAD = re.compile(r'(?i)^\s*(?:#+\s*|\*\*|__)?\s*(?:not done(?: here)?|still missing)\b[^\n]*$')
OTHER_HEAD = re.compile(r'^\s*(?:#+\s|\*\*[^*]+\*\*\s*:?\s*$|[A-Z][^.\n]{0,60}:\s*$)')
BULLET = re.compile(r'^\s*(?:[-*+]|\d+[.)])\s+(?P<text>.+)$')


def gap_lines(body):
    """(line index, bullet text) for each bullet under a gap heading of a PR description."""
    out, inside = [], False
    for i, line in enumerate((body or '').splitlines()):
        if GAP_HEAD.match(line):
            inside = True
            continue
        bullet = BULLET.match(line)
        if inside and bullet:
            out.append((i, bullet.group('text').strip()))
        elif inside and line.strip() and (OTHER_HEAD.match(line) or not line.startswith((' ', '\t'))):
            inside = False
    return out


def gap_bullets(body):
    """The bullets under each `Not done`, `Still missing` or `Not done here` heading of a PR description."""
    return [text for _, text in gap_lines(body)]


def without_gaps(body):
    """The description with its gap bullets left out."""
    gaps = {i for i, _ in gap_lines(body)}
    return '\n'.join(line for i, line in enumerate((body or '').splitlines()) if i not in gaps)
