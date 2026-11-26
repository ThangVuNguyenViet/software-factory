"""The decision card every review artifact ends with (retro 2, owner 2026-11-26): a review page, a research report, an architecture
or port audit, the UI references, the batch's remains. Each ends with ONE card titled "Are these changes good?" ("Is this finding
right?" for an audit), with 3 answers, exactly one recommended, and the recommended one worded "Do what is recommended: <next step>".

    card(kind, recommend, others, ...)    the card, refused unless it has the 3 answers (three_answers_problem)
    post(card, folder, artifact, links, extra)
                                          asks it: in a Pane Session through the orchestrator (`runpane report --state blocked
                                          --choices`, cards.relay), elsewhere with `runpane notify` (cards.ask); records it
    handed(card, folder, artifact)        records a card the step handed to the orchestrator as its blocked report itself
    require(folder, artifact)             the problem when the artifact has no answered or handed card, else ''
    picked(folder) -> key                 the key of the answer the card got
    profile_problems(path)                a profile step that opens an artifact whose success does not lead to its card (through a
                                          page-opened gate step, GATE_STEPS, when there is one)

The record is <folder>/final-card.json. A step that acts on the answer (a merge, a hand-off) calls require() first, so a run
whose final artifact has no card fails there; profile_problems() is the static half, run by `review-card lint` (ship.json) and
tests/test_review_card.py. The module parses on Python 3.9 (macOS's /usr/bin/python3).
"""

import json
import os
import re
from pathlib import Path

import cards

REVIEW = 'Are these changes good?'
AUDIT = 'Is this finding right?'
TITLES = {'review': REVIEW, 'audit': AUDIT}
RECOMMENDED = 'Do what is recommended: '
RECORD = 'final-card.json'
ANSWERS = 3


class BadCard(ValueError):
    """The card breaks the 3-answer rule; it is never posted."""


def three_answers_problem(choices):
    """Why these choices are not a decision card's, or ''. fix7 (branch fix/grill-choices-page-comments) is adding the shared
    3-answer validator; until it is on main this is the one function that checks the rule, so swapping it in is one change."""
    if not isinstance(choices, list) or len(choices) != ANSWERS:
        return f'a decision card has exactly {ANSWERS} answers, not {len(choices) if isinstance(choices, list) else choices!r}'
    labels = [str(c.get('label') or '').strip() for c in choices]
    if not all(labels) or len(set(labels)) != ANSWERS:
        return f'every answer needs its own label: {labels}'
    marked = [label for label, c in zip(labels, choices) if c.get('recommended')]
    if len(marked) != 1:
        return f'exactly one answer is recommended, not {len(marked)}'
    if not marked[0].startswith(RECOMMENDED) or not marked[0][len(RECOMMENDED) :].strip():
        return f'the recommended answer reads "{RECOMMENDED}<the next step>", not "{marked[0]}"'
    wrong = [label for label, c in zip(labels, choices) if label.startswith(RECOMMENDED) and not c.get('recommended')]
    if wrong:
        return f'only the recommended answer starts "{RECOMMENDED.strip()}": {wrong}'
    return ''


def card(kind, recommend, others, why='', recommend_detail=''):
    """kind is review or audit; recommend is (key, the next step); others are 2 of (key, label, detail)."""
    if kind not in TITLES:
        raise BadCard(f'kind is review or audit, not {kind!r}')
    key, step = recommend
    choices = [{'key': key, 'label': RECOMMENDED + step[0].lower() + step[1:], 'detail': recommend_detail, 'recommended': True}]
    choices += [{'key': k, 'label': label, 'detail': detail} for k, label, detail in others]
    problem = three_answers_problem(choices)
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


def post(the_card, folder, artifact, links=(), extra=()):
    """Asks the card and records it with its answer. Raises cards.Unavailable or cards.Refused when it reached nobody."""
    problem = three_answers_problem(the_card['choices'])
    if problem:
        raise BadCard(problem)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    choices = shown(the_card['choices'])
    files = [str(artifact)] if artifact else []

    def relayed():
        status = folder / 'final-card-status.json'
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
    key = answer_key(the_card, result)
    write(folder, the_card, artifact, via, answer=result, key=key)
    return key, result


def answer_key(the_card, result):
    """The key of the picked answer; a typed reply with no pick is '' (the step treats it as not the recommended one)."""
    if cards.typed(result):
        return ''
    pick = (cards.picks(result, 1) or [''])[0]
    return next((c['key'] for c in the_card['choices'] if c['label'] == pick), '')


def handed(the_card, folder, artifact):
    """The step handed the card to its orchestrator as its own blocked report; the profile's ask takes the relayed answer."""
    write(Path(folder), the_card, artifact, 'report', answer=None, key='')


def write(folder, the_card, artifact, via, answer, key):
    record = {'title': the_card['title'], 'kind': the_card['kind'], 'choices': the_card['choices'], 'artifact': str(artifact or ''),
              'via': via, 'answer': answer, 'key': key}  # fmt: skip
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
        return f'the card is titled "{record.get("title")}", not "{REVIEW}" or "{AUDIT}"'
    problem = three_answers_problem(record.get('choices'))
    if problem:
        return problem
    if artifact and Path(record.get('artifact') or '').resolve() != Path(artifact).resolve():
        return f'the card is about {record.get("artifact")}, not the final artifact {artifact}'
    return ''


def picked(folder):
    return (load(folder) or {}).get('key') or ''


# The profile check -----------------------------------------------------------------------------------------------------------

# A run step that opens a review artifact (a page or a report), and a run step that asks its card.
ARTIFACT_STEPS = ('spec-cards" research-page', 'arch-report" open', 'matt-batch" done', 'matt-batch" launch', 'sf-step" page')
# A run step between the artifact and its card that only checks the artifact was opened (pane/page_opened.py): its success is followed.
GATE_STEPS = ('matt-batch" opened',)
CARD_STEPS = ('review-card" ask', 'spec-cards" research-decide', 'arch-report" decide', 'matt-batch" decide', 'matt-batch" remains')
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
    """An `ask:` used as the card: titled with a card title, 3 choices, the first "Do what is recommended: ..."."""
    text, choices = ask_text(body), list(flow_map(body, 'choices'))
    if not any(text.startswith(title) for title in TITLES.values()):
        return f'ask {step} is the card, so it starts "{REVIEW}" or "{AUDIT}", not "{text[:60]}"'
    shaped = [{'label': name, 'recommended': name.startswith(RECOMMENDED)} for name in choices]
    problem = three_answers_problem(shaped)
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
