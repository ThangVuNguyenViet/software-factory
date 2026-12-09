"""Stacked PRs (ADR 0028; owner, 6 Dec 2026: "once a PR is ready, the work that needs it is auto-dispatched"). A ticket blocked by another
waits until its blocker is ready (its PR pushed, verified or judged small, its review page built), never until the owner merges it; then
its implementor starts from the blocker's branch and opens its PR on that branch: a stack. The branch must have all of main first (sf#896,
ADR 0045): one behind main is updated by GitHub before the build starts, and one that clashes goes back to its implementor. The stack keeps itself current: when the base
merges the PR is retargeted to main and its implementor merges main; when the base's head moves its implementor merges the new base.
Conflicts on the way are the implementor's (AGENTS.md). The owner merges bottom-up: a Merge on a PR whose base is still open waits for it.

Facts only, from the issue and GitHub: the edges are GitHub's native blocked-by links and the "Blocked by" section /to-tickets writes."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Optional

READY_STEPS = ('merge-gate', 'done')     # a blocker at these steps has a verified PR and its review page (merge-gate requires both)


@dataclass(frozen=True)
class Plan:
    kind: str                  # 'main' | 'stack' | 'wait'
    why: str = ''
    on: Optional[str] = None   # the blocker task id a stack sits on
    branch: Optional[str] = None
    head: Optional[str] = None
    pr: Optional[str] = None
    base_state: str = ''       # sf#896: 'fresh' | 'updating' | 'conflict' | 'unknown', the blocker's branch against main
    marks: Optional[dict] = None   # artifacts the waiting task records (the once-per-main-head mark of the update asked)


_REF_LINE = re.compile(r'^\s*(?:[-*]\s*)?(?:(?:https://github\.com/[\w.-]+/[\w.-]+/issues/\d+|(?:[\w.-]+/[\w.-]+)?#\d+)[\s,;]*)+$')


def _section(body: str) -> str:
    m = re.search(r'^#{1,6}\s*Blocked by\s*$(.*?)(?=^#{1,6}\s|\Z)', body or '', flags=re.M | re.S | re.I)
    if m:
        # The section is its first block of lines: blocker refs or "None ...". Prose after a blank line (file-change appends "Parent #682:
        # approved in its design session") is not a blocker (7 Dec 2026: that line held the whole #682 chain forever).
        lines, started = [], False
        for line in m.group(1).splitlines():
            if not line.strip():
                if started:
                    break
                continue
            started = True
            if _REF_LINE.match(line):
                lines.append(line)
            elif not re.match(r'^\s*(?:[-*]\s*)?none\b', line, flags=re.I):
                lines.append(line)      # a ref inside a sentence in the list block still counts, as before
        return '\n'.join(lines)
    m = re.search(r'^\*\*Blocked by:?\*\*:?(.*)$', body or '', flags=re.M | re.I)
    return m.group(1) if m else ''


def from_body(task) -> list:
    """Blocker ids named in the issue's "Blocked by" section ("#12", "owner/repo#12", an issue url); none for "None"."""
    out = []
    for m in re.finditer(r'(?:https://github\.com/([\w.-]+/[\w.-]+)/issues/|([\w.-]+/[\w.-]+)?#)(\d+)', _section(task.body)):
        repo = m.group(1) or m.group(2) or task.repo
        ref = f'{repo}#{m.group(3)}'
        if ref != task.id and ref not in out:
            out.append(ref)
    return out


def native(task, gh) -> list:
    """GitHub's own blocked-by links (the issue dependencies API); empty when the API or the repo has none."""
    try:
        got = json.loads(gh('api', f'repos/{task.repo}/issues/{task.number}/dependencies/blocked_by') or '[]')
    except Exception:         # an older GitHub, no access: the body's section is the fallback
        return []
    out = []
    for i in got if isinstance(got, list) else []:
        m = re.search(r'repos/([\w.-]+/[\w.-]+)/issues/(\d+)$', str(i.get('url') or ''))
        if m and i.get('state', 'open') == 'open':
            out.append(f'{m.group(1)}#{m.group(2)}')
    return out


REF = r'(?:https://github\.com/([\w.-]+/[\w.-]+)/issues/|([\w.-]+/[\w.-]+)?#)(\d+)'
# a short list of dependency verbs right before the ref (ADR 0030; owner, 6 Dec 2026: narrow, a new miss adds a phrase to the fixtures)
DEPENDENCY = re.compile(r'\b(?:(?:builds?|built|building)\s+on|start(?:s|ed|ing)?\s+after|depend(?:s|ing|ent)?\s+on|'
                        r'rebas(?:e|es|ed|ing)\s+on|stack(?:s|ed|ing)?\s+on|blocked\s+by|requires?)\s+' + REF +
                        r'|\bneeds?\s+' + REF + r'\s+first\b|\bafter\s+' + REF + r"(?:'s)?\s+PR\s+(?:merges|lands|is\s+merged)\b", re.I)
QUOTED = (re.compile(r'```.*?```', re.S), re.compile(r'`[^`\n]*`'), re.compile(r'^[ \t]*>.*$', re.M), re.compile(r'"[^"\n]*"'),
          re.compile(r'\u201c[^\u201d\n]*\u201d'), re.compile(r'\u2018[^\u2019\n]*\u2019'),
          re.compile(r"(?<!\w)'(?=\S)[^\n]*?(?<=\S)'(?!\w)"))   # 'quoted', where an apostrophe (#15's) neither opens nor closes


def prose(text: str, repo: str, self_id: str) -> list:
    """Blocker ids a sentence names as a dependency, after removing `code`, "quoted", 'quoted' and > quoted text (a citation).
    A bare #N is in `repo`."""
    for q in QUOTED:
        text = q.sub(' ', text or '')
    out = []
    for m in DEPENDENCY.finditer(text):
        g = m.groups()
        for i in range(0, len(g), 3):
            if g[i + 2]:
                ref = f'{g[i] or g[i + 1] or repo}#{g[i + 2]}'
                if ref != self_id and ref not in out:
                    out.append(ref)
    return out


def prose_blockers(task, gh=None) -> list:
    """prose() over the issue body and the people's and sessions' comments: none for a retro or fix issue (they cite tickets as evidence),
    none already an edge (the Blocked by section, GitHub's own link, or one this dispatcher linked before and someone may have removed)."""
    if getattr(task, 'retro', False) or getattr(task, 'fix', False):
        return []
    found = []
    for text in (task.body, *getattr(task, 'notes', ())):
        found += [r for r in prose(text, task.repo, task.id) if r not in found]
    found = [r for r in found if r not in from_body(task) and not task.artifacts.get(f'prose-linked-{r}')]
    if found and gh:
        found = [r for r in found if r not in native(task, gh)]
    return found


def full_ref(text: str, repo: str) -> Optional[str]:
    """'#12', 'owner/repo#12' or an issue url as 'owner/repo#12'; None when it is none of them."""
    m = re.fullmatch(REF, (text or '').strip())
    return f'{m.group(1) or m.group(2) or repo}#{m.group(3)}' if m else None


def short(ref: str, repo: str) -> str:
    return '#' + ref.split('#')[1] if ref.split('#')[0] == repo else ref


def section_body(body: str, ref: str, repo: str) -> str:
    """The body with `ref` added to its "Blocked by" section (one is added at the end when it has none)."""
    line = f'- {short(ref, repo)}'
    body = (body or '').rstrip()
    m = re.search(r'^#{1,6}\s*Blocked by\s*$(.*?)(?=^#{1,6}\s|\Z)', body, flags=re.M | re.S | re.I)
    if m:           # the line goes after the section's last one
        head, rest = body[:m.end(1)].rstrip(), body[m.end(1):]
        head = re.sub(r'\n\s*None\b[^\n]*$', '\n', head).rstrip()       # "None (can start immediately)" no longer holds
        head += '\n' if re.search(r'^#{1,6}\s*Blocked by$', head.rsplit('\n', 1)[-1], flags=re.I) else ''
        return f'{head}\n{line}\n' + (f'\n{rest}'.rstrip() + '\n' if rest else '')
    m = re.search(r'^\*\*Blocked by:?\*\*:?.*$', body, flags=re.M | re.I)
    if m:
        return f'{body[:m.end()]} {short(ref, repo)}{body[m.end():]}\n'
    return f'{body}\n\n## Blocked by\n\n{line}\n'


def link_native(task, ref: str, gh) -> bool:
    """GitHub's own blocked-by link (the issue dependencies API takes the blocker's numeric id). False when the API refuses."""
    repo, number = ref.split('#')
    try:
        blocker = json.loads(gh('api', f'repos/{repo}/issues/{number}') or '{}').get('id')
        if not blocker:
            return False
        gh('api', '-X', 'POST', f'repos/{task.repo}/issues/{task.number}/dependencies/blocked_by', '-F', f'issue_id={blocker}')
        return True
    except Exception:          # no access, an older GitHub: the section is the fallback
        return False


def link(task, ref: str, gh) -> str:
    """Write the blocked-by edge for `ref`: GitHub's own link, else a "Blocked by" section in the body. 'native' | 'section'."""
    # a new edge goes where the others are (blockers() reads both since sf#778, so this only keeps one place to look)
    if (native(task, gh) or not from_body(task)) and link_native(task, ref, gh):
        return 'native'
    gh('issue', 'edit', str(task.number), '-R', task.repo, '--body', section_body(task.body, ref, task.repo))
    return 'section'


def blockers(task, gh=None) -> list:
    """Every blocker the ticket names: GitHub's own links and its Blocked by section together (sf#778: a link added to a ticket whose
    section named another hid the section's blocker, and the build started before it)."""
    got = native(task, gh) if gh else []
    return got + [r for r in from_body(task) if r not in got]


def pr_of(task) -> str:
    return str(task.artifacts.get('pr') or '').rsplit('/', 1)[-1]


def plan(task, tasks, gh) -> Plan:
    """Where a build starts: main, on a ready blocker's branch, or not yet (and on what it waits)."""
    by_id = {t.id.lower(): t for t in tasks}        # GitHub repo names are case-insensitive
    open_blockers = []
    for ref in blockers(task, gh):
        b = by_id.get(ref.lower())
        other_repo = ref.split('#')[0].lower() != task.repo.lower()
        if b is None or other_repo:     # not an open task (closed, or not a factory task yet), or another repo's: never a stack base
            try:
                state = gh('issue', 'view', ref.split('#')[1], '-R', ref.split('#')[0], '--json', 'state', '-q', '.state').strip()
            except Exception:
                state = 'OPEN'
            if state.upper() != 'CLOSED':
                # sf#895: a PR's base must be a branch of its own repo, so another repo's blocker holds the ticket until it closes
                return Plan('wait', f'blocked by {ref} in another repo: starts when it closes' if other_repo
                            else f'blocked by {ref}, which is not a factory task yet')
            continue
        open_blockers.append(b)
    if not open_blockers:
        return Plan('main')
    waiting = [b for b in open_blockers if b.step not in READY_STEPS or not pr_of(b)]
    if waiting:
        return Plan('wait', 'blocked by ' + ', '.join(f'{b.id} (at {b.step})' for b in waiting) + ': starts when its PR is ready')
    base = open_blockers[-1]
    try:
        got = json.loads(gh('pr', 'view', pr_of(base), '-R', base.repo, '--json', 'headRefName,headRefOid,state,baseRefName') or '{}')
    except Exception as err:
        return Plan('wait', f'blocked by {base.id}: its PR could not be read ({str(err)[:120]})')
    if got.get('state') == 'MERGED':
        return Plan('main')
    where = dict(on=base.id, branch=got.get('headRefName'), head=got.get('headRefOid'), pr=pr_of(base))
    # sf#896 (ADR 0045; owner, 8 Dec 2026, Q1 A): the build starts only on a base that has all of main (#795 started on #781's branch,
    # which lacked #736, and went back to build after the owner's Merge)
    # the mark lives on the blocker (the limit is per blocker, owner Q5 A; critic of PR #917), and on this task as sf#873's upkeep reads it
    kept = base if base.artifacts.get('stack-base-main') else task
    answer, marks = fresh(base.repo, pr_of(base), got, gh, kept.artifacts.get('stack-base-main'), kept.artifacts.get('stack-base-update'))
    if answer == 'fresh':
        return Plan('stack', base_state=answer, **where)
    named = f'its base {base.id} (PR #{pr_of(base)})'
    why = {'updating': f'{named} is taking main first (GitHub\'s branch update); the build starts on its new head',
           'conflict': f'{named} clashes with main: its implementor resolves it, then the build starts on its new head',
           }.get(answer, f'whether {named} is behind main could not be read; looking again next tick')
    return Plan('wait', why, base_state=answer, marks=marks or None, **where)


def artifacts(p: Plan) -> dict:
    return {'stack-on': p.on, 'stack-base': p.branch, 'stack-base-head': p.head, 'stack-base-pr': p.pr}


def brief(task) -> str:
    """What a stacked implementor is told (in its build brief)."""
    on, branch, pr = task.artifacts.get('stack-on'), task.artifacts.get('stack-base'), task.artifacts.get('stack-base-pr')
    if not on or not branch:
        return ''
    return (f'This ticket is stacked on {on} (PR #{pr}, branch `{branch}`): it is ready but not merged yet. Start from that branch '
            f'(`git fetch origin {branch} && git merge origin/{branch}` if your worktree began elsewhere), open your PR with `--base {branch}`, '
            f'and build the review page from the diff against `origin/{branch}` (`--base` its sha), never main, with one line in system.md saying '
            f'it sits on {on} (PR #{pr}). When the base changes or merges you get a message '
            'to merge it in; conflicts are yours to resolve.\n'
            f'While stacked, never merge origin/main into your branch (sf#873, ADR 0044): main reaches you through the base, which the '
            f'dispatcher updates with main; merge origin/{branch} instead (step 8\'s "merge the base tip" means this branch), or `dispatch '
            'worker-done` refuses the PR because its diff shows main\'s files. Never merge your PR yourself: it merges after its base, into '
            'main.\n')


@dataclass(frozen=True)
class Upkeep:
    kind: str                 # 'retarget' (the base merged) | 'rebase' (the base head moved) | 'base-behind' (the base took main) | 'none'
    text: str = ''
    artifacts: Optional[dict] = None


def upkeep(task, tasks, gh, default_branch: str = 'main') -> Upkeep:
    """What a stacked PR needs now that its base changed: a retarget to main once the base merged, or a merge of the base's new head.
    A base behind main takes main first, through GitHub's branch update, once per main head per base (sf#873; owner, 8 Dec 2026: "Keep
    the limit"); the PR above never merges main itself, and gets the base's new head as a 'rebase' on a later tick."""
    on = task.artifacts.get('stack-on')
    if not on or task.artifacts.get('stack-retargeted') or not pr_of(task):
        return Upkeep('none')
    base_pr = task.artifacts.get('stack-base-pr')
    base_repo = on.split('#')[0]
    try:
        mine = json.loads(gh('pr', 'view', pr_of(task), '-R', task.repo, '--json', 'state') or '{}').get('state')
    except Exception:        # unreadable now: upkeep goes on as before; a merged PR's own landed check comes later in the tick
        mine = None
    if mine in ('MERGED', 'CLOSED'):     # merged into its base or closed: the tick's landed check owns it (critic of PR #892)
        return Upkeep('none')
    try:
        got = json.loads(gh('pr', 'view', str(base_pr), '-R', base_repo, '--json', 'headRefOid,state,baseRefName,headRefName') or '{}')
    except Exception:
        return Upkeep('none')
    branch = task.artifacts.get('stack-base')
    if got.get('state') in ('MERGED', 'CLOSED'):     # closed unmerged: the base was rescoped (#663, 8 Dec 2026); the PR stands on main
        gh('pr', 'edit', pr_of(task), '-R', task.repo, '--base', default_branch)
        how = 'merged' if got.get('state') == 'MERGED' else 'was closed without merging (its work is not on main)'
        return Upkeep('retarget', f'Your base {on} (PR #{base_pr}) {how}, and your PR #{pr_of(task)} now targets {default_branch}. Merge '
                                  f'origin/{default_branch} into your branch, resolve any conflicts, re-run the checks and push. The owner\'s '
                                  'answers on this task stand.', {'stack-retargeted': '1'})
    head = got.get('headRefOid')
    if head and head != task.artifacts.get('stack-base-head'):
        return Upkeep('rebase', f'Your base {on} (PR #{base_pr}, branch `{branch}`) has a new head {head[:8]}. Merge origin/{branch} into '
                                f'your branch, resolve any conflicts, re-run the checks and push.', {'stack-base-head': head})
    if got.get('state') == 'OPEN':
        return base_takes_main(base_repo, base_pr, got, task.artifacts.get('stack-base-main'), gh)
    return Upkeep('none')


def base_takes_main(repo: str, base_pr, got: dict, done: Optional[str], gh) -> Upkeep:
    """The open base PR behind its own base (main, or the PR under it) takes it: GitHub's branch update, once per head of that branch.
    A conflict is the base implementor's (ADR 0035), as any conflict; the PR above waits on the base's new head."""
    _, marks = fresh(repo, base_pr, got, gh, done)
    return Upkeep('base-behind', '', marks) if marks else Upkeep('none')


def fresh(repo: str, base_pr, got: dict, gh, done: Optional[str] = None, how: Optional[str] = None) -> tuple:
    """Whether an open base PR's branch has all of its own base (main, or the PR under it), and (answer, marks): 'fresh' (not behind),
    'updating' (GitHub was asked to merge it in, this tick or earlier for this head of the base, and the branch is still behind),
    'conflict' (GitHub said the merge conflicts: the base's implementor's) or 'unknown' (unreadable, or GitHub failed: asked again next
    tick). The update is asked at most once per head of that base per base PR (sf#873, sf#896; owner, 8 Dec 2026: "Keep the line"): the
    marks record it, and `done`/`how` are the marks recorded before."""
    under, branch = got.get('baseRefName') or 'main', got.get('headRefName')
    if not branch:
        return 'unknown', {}
    try:
        cmp = json.loads(gh('api', f'repos/{repo}/compare/{under}...{branch}') or '{}')
    except Exception:          # unreadable now: the next tick looks again
        return 'unknown', {}
    if not cmp.get('behind_by'):
        return 'fresh', {}
    mark = f'{base_pr}@{(cmp.get("base_commit") or {}).get("sha") or "?"}'
    if mark == done:           # asked for this head already: GitHub's update has not landed yet, or it clashed
        return ('conflict' if how == 'conflict' else 'updating'), {}
    try:        # GitHub's branch update (ADR 0035, dispatcher/merge.py#update_branch), with this tick's gh
        gh('api', '-X', 'PUT', f'repos/{repo}/pulls/{base_pr}/update-branch')
        how = 'updated'
    except Exception as err:     # noqa: BLE001
        how = 'conflict' if 'merge conflict' in str(err).lower() else 'failed'
    if how == 'failed':          # GitHub did not answer: the next tick tries again for this main head
        return 'unknown', {}
    return ('conflict' if how == 'conflict' else 'updating'), {'stack-base-main': mark, 'stack-base-update': how}


def merge_waits(task, tasks, gh=None) -> Optional[str]:
    """One line when this PR must wait: its stack base is still open (the owner merges bottom-up), or any blocker of its ticket is still
    open (ADR 0030: how PR #21 merged before PR #23). None when it may merge. The owner's Merge stands and runs once they are merged."""
    on = task.artifacts.get('stack-on')
    if on and not task.artifacts.get('stack-retargeted') and any(t.id == on for t in tasks):
        return f'PR #{pr_of(task)} sits on {on} (PR #{task.artifacts.get("stack-base-pr")}), which is not merged yet: merge that one first.'
    if gh is None:
        return None
    by_id = {t.id for t in tasks}
    for ref in blockers(task, gh):
        if ref == on and task.artifacts.get('stack-retargeted'):
            continue
        if ref not in by_id:
            try:
                state = gh('issue', 'view', ref.split('#')[1], '-R', ref.split('#')[0], '--json', 'state', '-q', '.state').strip()
            except Exception:
                state = 'OPEN'
            if state.upper() == 'CLOSED':
                continue
        return f'PR #{pr_of(task)} is blocked by {ref}, which is not merged or closed (or could not be read): merge {ref} first.'
    return None


def fingerprint_part(task, tasks) -> list:
    """The blockers' own state, so a task waiting on (or stacked on) one is looked at again when it changes, not skipped by the gate."""
    refs = from_body(task) + ([task.artifacts['stack-on']] if task.artifacts.get('stack-on') else []) \
        + [k.split('-', 2)[2] for k in task.artifacts if k.startswith(('prose-linked-', 'hot-stack-'))]    # a native link the body does not show
    by_id = {t.id: t for t in tasks}
    return sorted((r, by_id[r].seen if r in by_id else 'gone') for r in set(refs))
