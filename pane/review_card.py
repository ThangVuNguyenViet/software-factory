"""The decision card every review artifact ends with (retro 2, owner 2026-11-26): a review page, a research report, an architecture
or port audit, the UI references, the batch's remains. Each ends with ONE card titled "Are these changes good?" ("Is this finding
right?" for an audit), with 3 to 5 suggested answers (pane/choices.py), exactly one tagged recommended (Pane tags a profile ask's
first choice).

    card(kind, recommend, others, ...)    the card, refused unless its answers keep the rule (answers_problem)
    post(card, folder, artifact, links, extra, decision='pr')
                                          asks it: in a Pane Session through the orchestrator (`runpane report --state blocked
                                          --choices`, cards.relay), elsewhere with `runpane notify` (cards.ask); records it;
                                          decision='pr' marks a PR's card as the person's alone and keeps who answered (sf#412)
    ask_choices(card, folder, ...)        asks any 3-answer card the same way and returns (result, via); records nothing
                                          (pane/next_work.py asks the next-work card through it)
    handed(card, folder, artifact)        records a card the step handed to the orchestrator as its blocked report itself
    require(folder, artifact)             the problem when the artifact has no answered or handed card, else ''
    picked(folder) -> key                 the key of the answer the card got
    repeat_line(earlier, now)             a repeat card's first line: "Same content as approved at <sha>, only rebased." or
                                          "Changed since <sha>: <files (+a −b)>; <what the new commits say>."
    profile_problems(path)                a profile step that opens an artifact whose success does not lead to its card (through a
                                          page-opened gate step, GATE_STEPS, when there is one)

The record is <folder>/final-card.json. A step that acts on the answer (a merge, a hand-off) calls require() first, so a run
whose final artifact has no card fails there; profile_problems() is the static half, run by `review-card lint` (ship.json) and
tests/test_review_card.py. The module parses on Python 3.9 (macOS's /usr/bin/python3).

A PR's card (post with pr, head and repo) that comes back after the person decided on an earlier head says what changed (token
retro 4): its subtitle starts with repeat_line(), worked out from the decision stored when the earlier card was answered (its
head, merge base, `git patch-id --stable` change id, each file's diff and the commit subjects), under
$SF_DECISIONS_DIR (~/.dsh/state/decisions) by project and PR. The earlier head need not exist any more: its diff is stored.
"""

import datetime
import difflib
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import approvals
import cards
import choices as pane_choices
import readable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'libexec'))
import carry

REVIEW = 'Are these changes good?'
AUDIT = 'Is this finding right?'
PROPOSAL = 'Start these workstreams?'  # a proposal page's card (pane/proposals.py): nothing starts before its answer
TITLES = {'review': REVIEW, 'audit': AUDIT, 'proposal': PROPOSAL}
RECORD = 'final-card.json'
PERSON_ONLY = 'Only your answer merges this PR; an answer from Autopilot does not.'  # a PR's decision card (sf#412)
ANSWERS = pane_choices.LEAST  # a card() builds the recommended answer and 2 others


class BadCard(ValueError):
    """The card breaks the 3-answer rule; it is never posted."""


def answers_problem(choices):
    """Why these choices are not a decision card's, or ''. The rule itself is pane/choices.py (fix 7), shared with every card:
    3 to 5 suggested answers, exactly one recommended."""
    return '; '.join(pane_choices.problems(choices))


three_answers_problem = answers_problem  # the name #394 gave it


def card(kind, recommend, others, why='', recommend_detail=''):
    """kind is review, audit or proposal; recommend is (key, the next step); others are 2 of (key, label, detail)."""
    if kind not in TITLES:
        raise BadCard(f'kind is review, audit or proposal, not {kind!r}')
    key, step = recommend
    choices = [{'key': key, 'label': pane_choices.recommend(step), 'detail': recommend_detail, 'recommended': True}]
    choices += [{'key': k, 'label': label, 'detail': detail} for k, label, detail in others]
    problem = answers_problem(choices)
    if problem:
        raise BadCard(problem)
    return {'kind': kind, 'title': TITLES[kind], 'why': why, 'choices': choices}


def shown(choices):
    """The choices as notify and report take them: no keys, no empty details."""
    return [{k: v for k, v in c.items() if k != 'key' and v not in ('', None)} for c in choices]


def in_session():
    """A step's tab in a Pane Session hands its cards to the orchestrator: only the orchestrator asks the person there. A caller
    outside any Pane tab, or the orchestrator itself, posts the card with notify (cards.asker, retro 3)."""
    return cards.asker() == 'session'


def post(the_card, folder, artifact, links=(), extra=(), pr=None, head=None, repo=None, decision=None):
    """Asks the card and records it with its answer. Raises cards.Unavailable or cards.Refused when it reached nobody.
    With pr and head (and repo, the PR's checkout) a card that comes back after an earlier decision says what changed since, and
    the answer is stored for the next one.

    decision='pr' marks a PR's decision card as the person's alone (sf#412): its words say so, and who answered (`by`, 'you' for
    the person) and the card's id (`approval`) are kept in the record and returned in the result. A relayed card's answer says
    who gave it; a notify card's does not (Pane 2.4.253), so it is read from Pane's approvals (pane/approvals.py). Only the
    person's Merge merges (pane/open_prs.py merge_refusal)."""
    problem = answers_problem(the_card['choices'])
    if problem:
        raise BadCard(problem)
    if decision == 'pr' and PERSON_ONLY not in the_card['why']:
        the_card = {**the_card, 'why': f'{the_card["why"]} {PERSON_ONLY}'.strip()}
    asked_ms = int(time.time() * 1000)
    now = change_at(repo, head) if pr and head else None
    line = repeat_line(earlier_decision(repo, pr), now) if now else ''
    if line:
        the_card = {**the_card, 'why': f'{line} {the_card["why"]}'.strip()}
    if pr and head and '--pr' not in extra:
        extra = [*extra, '--pr', str(pr), '--head', str(head)]
    try:
        artifact = readable.page(artifact) if artifact else artifact  # the person reads HTML, never raw Markdown; the record names it
    except readable.Unreadable as why:
        raise cards.Refused(f'the card was not posted: {why}') from None
    result, via = ask_choices(the_card, folder, artifact, links, extra)
    if decision == 'pr':
        result = {**result, **answered_by(the_card, result, links, pr, asked_ms)}
    key = answer_key(the_card, result)
    write(folder, the_card, artifact, via, answer=result, key=key, by=result.get('by'), approval=result.get('approval'))
    if now:
        remember(repo, pr, now, approved=bool(key) and key == recommended_key(the_card), key=key)
    return key, result


def answered_by(the_card, result, links, pr, asked_ms):
    """{by, approval} of a PR decision card's answer: what the relayed answer says, else the newest answered card in Pane's
    approvals with this title and PR link, answered since it was asked; {by: None} when Pane does not say."""
    if result.get('by'):
        return {'by': result['by'], 'approval': result.get('approval')}
    number = pr or next((m.group(1) for link in links for m in [re.search(r'/pull/(\d+)', str(link.get('url') or ''))] if m), None)
    row = approvals.latest(approvals.answered(), title=the_card['title'], pr=number, since_ms=asked_ms - 1000)
    return {'by': row['by'], 'approval': row['id']} if row else {'by': None, 'approval': None}


def ask_choices(the_card, folder, artifact=None, links=(), extra=(), status_name='final-card-status.json'):
    """Asks a card whose answers keep pane/choices.py ({title, why, choices}) and returns (result, via): in a Pane Session through the orchestrator, else
    with notify. Shared by the decision card (post) and the next-work card (next_work.propose_next); records nothing."""
    problem = answers_problem(the_card['choices'])
    if problem:
        raise BadCard(problem)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        artifact = readable.page(artifact) if artifact else artifact  # the person reads HTML, never raw Markdown
    except readable.Unreadable as why:
        raise cards.Refused(f'the card was not posted: {why}') from None
    choices = shown(the_card['choices'])
    files = [str(artifact)] if artifact else []

    def relayed():
        status = folder / status_name
        return cards.relay(
            the_card['title'], status_path=status, why=the_card['why'], choices=choices, files=files, summary=artifact, extra=extra
        )

    result = None
    if in_session():
        # In no Session after all, the blocked report relay sent is the card (cards.NoSession, an Asked): never a second
        # one by notify (retro 3). The step takes its fallback.
        result, via = relayed(), 'orchestrator'
    if result is None:
        args = ['--ui', 'options', '--title', the_card['title'], '--context', the_card['why'] or the_card['title']]
        args += ['--choices', json.dumps(choices)]
        page = [{'label': Path(artifact).name, 'path': str(artifact)}] if artifact else []
        args += ['--links', json.dumps((page + list(links))[:6])]
        try:
            result, via = cards.ask(args), 'notify'
        except cards.Unavailable as why:
            if 'only the orchestrator' not in str(why):
                raise
            result, via = relayed(), 'orchestrator'
    return result, via


def recommended_key(the_card):
    return next((c['key'] for c in the_card['choices'] if c.get('recommended')), '')


# A repeat card says what changed (token retro 4) -----------------------------------------------------------------------------------

SHOWN_FILES = 4  # files named on the line; the rest are counted
LINE_MAX = 400


def decisions_dir(repo=None):
    """Where this machine keeps the PR decisions of the project checked out at `repo`, named by its origin."""
    root = Path(os.environ.get('SF_DECISIONS_DIR') or Path.home() / '.dsh' / 'state' / 'decisions')
    origin = carry.git('remote', 'get-url', 'origin', cwd=repo) or carry.git(
        'rev-parse', '--path-format=absolute', '--git-common-dir', cwd=repo
    )
    return root / hashlib.sha256((origin or str(repo or '')).encode()).hexdigest()[:16]


def base_ref(repo=None):
    return 'origin/main' if carry.git('rev-parse', '--verify', '--quiet', 'origin/main', cwd=repo) else 'main'


def file_patches(diff):
    """{path: that file's part of a `git diff`}, split at each `diff --git a/<path> b/<path>` header."""
    patches, path = {}, None
    for line in diff.split('\n'):
        if line.startswith('diff --git '):
            path = line.split(' b/', 1)[-1]
            patches[path] = []
        if path is not None:
            patches[path].append(line)
    return {p: '\n'.join(lines) for p, lines in patches.items()}


def change_at(repo, head, base=None):
    """What the PR at `head` changes over its merge base with main: {head, mergeBase, changeId, patches, subjects}, or None."""
    change = carry.change_of(base or base_ref(repo), head, cwd=repo)
    if not change.get('mergeBase'):
        return None
    merge_base = change['mergeBase']
    diff = carry.git('diff', '--no-renames', '--no-color', merge_base, head, cwd=repo)
    subjects = carry.git('log', '--no-merges', '--reverse', '--format=%s', f'{merge_base}..{head}', cwd=repo)
    return {'head': carry.git('rev-parse', head, cwd=repo) or head, 'mergeBase': merge_base, 'changeId': change['changeId'],
            'patches': file_patches(diff), 'subjects': [s for s in subjects.split('\n') if s]}  # fmt: skip


def decision_path(repo, pr):
    return decisions_dir(repo) / f'pr-{pr}.json'


def earlier_decision(repo, pr):
    return carry.read_json(decision_path(repo, pr)) if pr else None


def remember(repo, pr, change, approved, key=''):
    """Stores the person's decision on this PR at this head, for the card that comes back after it."""
    stamp = datetime.datetime.now(datetime.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
    carry.write_json(decision_path(repo, pr), {**change, 'approved': approved, 'key': key, 'decidedAt': stamp})


def body(patch):
    """A file's patch without what a rebase moves: its index line and the line numbers in its hunk headers."""
    lines = [line for line in patch.split('\n') if not line.startswith('index ')]
    return [re.sub(r'^@@ [^@]* @@', '@@', line) for line in lines]


def stat(patch):
    """(added, removed) lines of one file's patch."""
    lines = [line for line in patch.split('\n') if not line.startswith(('+++', '---'))]
    return sum(line.startswith('+') for line in lines), sum(line.startswith('-') for line in lines)


def interdiff(old, new):
    """(added, removed) lines of the patch itself between the earlier change and this one, for one file. A file only one of them
    changes counts its own diff (with + and − swapped when the PR no longer changes it)."""
    if not old or not new:
        added, removed = stat(new or old)
        return (added, removed) if new else (removed, added)
    added = removed = 0
    for line in difflib.ndiff(body(old), body(new)):
        if line.startswith('+ '):
            added += 1
        elif line.startswith('- '):
            removed += 1
    return added, removed


def repeat_line(earlier, now):
    """The first line of a card that comes back after the person decided on `earlier`'s head; '' when there is nothing earlier or
    the head is the same one."""
    if not earlier or not now or not earlier.get('head') or earlier['head'] == now['head']:
        return ''
    sha, verb = earlier['head'][:7], 'approved' if earlier.get('approved') else 'decided'
    if earlier.get('changeId') and earlier['changeId'] == now['changeId']:
        return f'Same content as {verb} at {sha}, only rebased.'
    old, new = earlier.get('patches') or {}, now.get('patches') or {}
    changed = []
    for path in sorted(set(old) | set(new)):
        if body(old.get(path, '')) == body(new.get(path, '')):
            continue
        added, removed = interdiff(old.get(path, ''), new.get(path, ''))
        note = ' (no longer changed)' if path not in new else ' (new in this PR)' if path not in old else ''
        changed.append(f'{path} (+{added} −{removed}){note}')
    files = ', '.join(changed[:SHOWN_FILES]) + (f' and {len(changed) - SHOWN_FILES} more' if len(changed) > SHOWN_FILES else '')
    fresh = [s for s in now.get('subjects') or [] if s not in set(earlier.get('subjects') or [])]
    said = fresh[-1] + (f' (and {len(fresh) - 1} more commits)' if len(fresh) > 1 else '') if fresh else 'the commits were rewritten'
    return cards.short(f'Changed since {sha}: {files or "the same files"}; {said}.', LINE_MAX)


def answer_key(the_card, result):
    """The key of the picked answer; a typed reply with no pick is '' (the step treats it as not the recommended one)."""
    if cards.typed(result):
        return ''
    pick = (cards.picks(result, 1) or [''])[0]
    return next((c['key'] for c in the_card['choices'] if c['label'] == pick), '')


def handed(the_card, folder, artifact):
    """The step handed the card to its orchestrator as its own blocked report; the profile's ask takes the relayed answer."""
    write(Path(folder), the_card, artifact, 'report', answer=None, key='')


def write(folder, the_card, artifact, via, answer, key, by=None, approval=None):
    record = {'title': the_card['title'], 'kind': the_card['kind'], 'choices': the_card['choices'], 'artifact': str(artifact or ''),
              'via': via, 'answer': answer, 'key': key, 'at': time.strftime('%Y-%m-%dT%H:%M:%S%z')}  # fmt: skip
    if by or approval:
        record.update(by=by, approval=approval)
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / RECORD).write_text(json.dumps(record, indent=1))


def load(folder):
    path = Path(folder) / RECORD
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def require(folder, artifact=None):
    """'' when the final artifact ended with its card, else why not."""
    record = load(folder)
    if not record:
        return f'the final artifact ended with no decision card ({Path(folder) / RECORD} is missing)'
    if record.get('title') not in TITLES.values():
        return f'the card is titled "{record.get("title")}", not one of {", ".join(TITLES.values())}'
    problem = answers_problem(record.get('choices'))
    if problem:
        return problem
    shown = readable.html_path(artifact) if artifact and readable.is_raw(artifact) else artifact  # a note's card is about its page
    if artifact and Path(record.get('artifact') or '').resolve() != Path(shown).resolve():
        return f'the card is about {record.get("artifact")}, not the final artifact {artifact}'
    return ''


def picked(folder):
    return (load(folder) or {}).get('key') or ''


# The profile check -----------------------------------------------------------------------------------------------------------

# A run step that opens a review artifact (a page or a report), and a run step that asks its card.
ARTIFACT_STEPS = ('spec-cards" research-page', 'arch-report" open', 'matt-batch" done', 'matt-batch" launch', 'sf-step" page')
# A run step between the artifact and its card that only checks the artifact was opened (pane/page_opened.py): its success is followed.
GATE_STEPS = ('matt-batch" opened',)
CARD_STEPS = (
    'matt-batch" propose',
    'review-card" ask',
    'spec-cards" research-decide',
    'arch-report" decide',
    'matt-batch" decide',
    'matt-batch" remains',
)
STEP = re.compile(r'^  ([\w-]+):(.*)$')


def flow_steps(text):
    """{step id: its text} for the flow section of a profile (the steps are two-space keys under `flow:`)."""
    flow = re.split(r'\n(?:samples|runs):', text.split('\nflow:', 1)[1])[0]
    steps, current = {}, None
    for line in flow.split('\n'):
        match = STEP.match(line)
        if match:
            current = match.group(1)
            steps[current] = match.group(2)
        elif current and line.startswith('   '):
            steps[current] += '\n' + line
    steps.pop('start', None)
    return steps


def flow_map(body, key):
    """The {name: target} of `key: { a: b, "c d": e }` in a step's text, quoted names kept whole."""
    found = re.search(rf'\b{key}:\s*\{{(.*?)\}}', body, re.DOTALL)
    if not found:
        return {}
    pairs = re.findall(r'\s*("[^"]*"|\'[^\']*\'|[^:,]+?)\s*:\s*([\w-]+)\s*(?:,|$)', found.group(1))
    return {name.strip().strip('"\''): target for name, target in pairs}


def ask_text(body):
    found = re.search(r'\bask:\s*("(?:[^"\\]|\\.)*"|.+)', body)
    return found.group(1).strip().strip('"') if found else ''


def card_ask_problem(step, body):
    """An `ask:` used as the card: titled with a card title, 3 to 5 choices; Pane tags an ask's first choice recommended."""
    text, choices = ask_text(body), list(flow_map(body, 'choices'))
    if not any(text.startswith(title) for title in TITLES.values()):
        titles = ' or '.join(f'"{title}"' for title in TITLES.values())
        return f'ask {step} is the card, so it starts {titles}, not "{text[:60]}"'
    shaped = [{'label': name, 'recommended': k == 0} for k, name in enumerate(choices)]
    problem = answers_problem(shaped)
    return f'ask {step}: {problem}' if problem else ''


def is_card(body):
    return any(marker in body for marker in CARD_STEPS)


def profile_problems(path):
    """Every step that opens a review artifact leads, on success, to its card: a card step, or an ask that is the card."""
    steps = flow_steps(Path(path).read_text())
    problems = []
    for step, body in steps.items():
        if not any(marker in body for marker in ARTIFACT_STEPS):
            continue
        outcomes = list(flow_map(body, 'outcomes').values())
        if not outcomes:
            problems.append(f'{step} opens an artifact but declares no outcomes')
            continue
        target = outcomes[0]
        nxt = steps.get(target, '')
        while any(marker in nxt for marker in GATE_STEPS) and flow_map(nxt, 'outcomes'):
            target = list(flow_map(nxt, 'outcomes').values())[0]
            nxt = steps.get(target, '')
        if is_card(nxt):
            continue
        if re.search(r'\bask:', nxt):
            problem = card_ask_problem(target, nxt)
            if problem:
                problems.append(f'{step} → {problem}')
            continue
        problems.append(f'{step} opens an artifact, and its success goes to {target}, which is not its decision card')
    for step, body in steps.items():  # a card step's fallback ask, when it is the card, keeps the rule too
        if is_card(body):
            fallback = list(flow_map(body, 'outcomes').values())[1:2]
            nxt = steps.get(fallback[0], '') if fallback else ''
            if nxt and any(ask_text(nxt).startswith(t) for t in TITLES.values()):
                problem = card_ask_problem(fallback[0], nxt)
                if problem:
                    problems.append(f'{step} → {problem}')
    return problems
