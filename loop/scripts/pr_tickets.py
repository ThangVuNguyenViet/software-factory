"""Which tickets a PR carries, read one way by bin/sdlc-check (the ready gate, the start gate) and the ticket loop (start tasks,
needs-review.md), so a ticket an open PR already carries is continued on that PR instead of built twice (software-factory#228).

A PR names a ticket by `Closes #n` (or Fixes/Resolves), an issue URL, `Ticket: n` / `Ticket #n`, `owner/repo#n`, or its branch:
`loop/<repo>/<n>` or a name ending in `-<n>`. A bare `#n` is not a name (a `Map: #94` line would make every PR on a map a
duplicate), and neither is a link in a gap bullet under `Not done`, `Still missing` or `Not done here` (the gaps stage requires it
to point at an open ticket the PR does not carry, so two PRs linking each other's ticket there are not duplicates, sf#284), nor a
number inside a branch segment (in `ao/hackathon-187/...` the 187 counts sessions, not tickets). Tickets are keyed
by (repository name, number), lowercased: every factory repository has one owner, and a source's name is its repository's name.
"""

import re

SLUG = r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+'
# owner/name or a source's bare name: `software-factory#469` names a ticket as well as `ThangVuNguyenViet/software-factory#469`.
REPO = r'(?:[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+'
NAMES = (
    re.compile(rf'(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+(?:(?P<repo>{REPO})#|#)(?P<n>\d+)\b'),
    re.compile(rf'(?i)github\.com/(?P<repo>{SLUG})/issues/(?P<n>\d+)\b'),
    re.compile(r'(?i)\bticket:?\s*#?(?P<n>\d+)\b'),
    re.compile(rf'(?<![\w/.-])(?P<repo>{REPO})#(?P<n>\d+)\b'),
)
BARE = re.compile(r'(?<![\w/])#(?P<n>\d+)\b')
# Lines that point at other issues for another reason: the ticket's map, the PR a stack sits on.
NOT_A_TICKET = re.compile(r'(?im)^\W*(?:map|stacked on|depends on|blocked by)\b.*$')
# A PR description's stated gaps (sf#206): the bullets under a `Not done`, `Still missing` or `Not done here` heading.
GAP_HEAD = re.compile(r'(?i)^\s*(?:#+\s*|\*\*|__)?\s*(?:not done(?: here)?|still missing)\b[^\n]*$')
OTHER_HEAD = re.compile(r'^\s*(?:#+\s|\*\*[^*]+\*\*\s*:?\s*$|[A-Z][^.\n]{0,60}:\s*$)')
BULLET = re.compile(r'^\s*(?:[-*+]|\d+[.)])\s+(?P<text>.+)$')
LOOP_BRANCH = re.compile(r'(?:^|/)loop/(?P<repo>[^/]+)/(?P<n>\d+)$')
TRAILING = re.compile(r'-(?P<n>\d+)$')


def key(repo, number):
    """(name, number) for owner/name or a bare name."""
    return (str(repo).rsplit('/', 1)[-1].lower(), int(number))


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


def naming_text(title, body):
    """The title and body with the lines that name issues for another reason left out: map and stack lines, and gap bullets."""
    gaps = {i for i, _ in gap_lines(body)}
    kept = '\n'.join(line for i, line in enumerate((body or '').splitlines()) if i not in gaps)
    return NOT_A_TICKET.sub('', f'{title or ""}\n{kept}')


def named(title, body, branch, repo):
    """The tickets a PR names, as keys in the order found; `repo` is the PR's own repository (owner/name or name)."""
    text = naming_text(title, body)
    found = []
    for pattern in NAMES:
        for match in pattern.finditer(text):
            found.append(key(match.groupdict().get('repo') or repo, match.group('n')))
    branch = branch or ''
    loop = LOOP_BRANCH.search(branch)
    if loop:
        found.append(key(loop.group('repo'), loop.group('n')))
    elif TRAILING.search(branch):
        found.append(key(repo, TRAILING.search(branch).group('n')))
    return list(dict.fromkeys(found))


def first_bare(title, body, repo):
    """The first bare `#n` outside a map or stack line or a gap bullet, for a PR that names no ticket any other way (`Work in progress for #311`)."""
    match = BARE.search(naming_text(title, body))
    return key(repo, match.group('n')) if match else None


def stacked(one, other, by_head):
    """Whether two open PRs sit in one stack: following base branches up from either reaches the other's head. `by_head` maps each
    open PR's head branch to (head, base); a stack may carry one ticket in several PRs on purpose."""

    def reaches(start, target):
        seen, base = set(), start[1]
        while base in by_head and base not in seen:
            if base == target[0]:
                return True
            seen.add(base)
            base = by_head[base][1]
        return False

    return reaches(one, other) or reaches(other, one)
