"""New ideas become a proposal page the person approves, and nothing starts without that approval (owner, 2026-11-26).

An idea reaches software-factory from the person's prompt to a Session or to Autopilot, from a batch-grill-me round (sf-matt-pocock's
plan-batch: to-tickets, wayfinder) or from "just do it". Each becomes a proposal: one card per workstream on a page in the style of
Pane Autopilot's docs/workstreams.html (Pane's pane-autopilot skill, "From a brain-dump to Sessions (D-92)", styled like the
Autopilot run's docs/plan.html), and ONE decision card: start all, pick some (one question per workstream: Start, Later or Drop), or
send back. The answer is recorded as an approval with an id; the launchers refuse to start anything without one.

    problems(proposal) -> [why]           a proposal is {title, workstreams: [{id, title, what, why: [{quote, source, at}], size,
                                          repos, depends}], left_out: [{idea, why}]}: every field filled, ids unique, depends known
    render(proposal) -> html              the page
    ask(proposal, folder, runpane) -> (record or None, outcome)
                                          opens the page beside the run (pane/page_opened.py), asks the card (pane/review_card.py,
                                          kind proposal) and, for "pick some", one Start/Later/Drop question per workstream; records
                                          the approval. outcome is 'approved' or 'sent back' (no record; the note is in
                                          <folder>/proposal-feedback.md)
    record(proposal, verdicts, via, by, page='', notes=()) -> record
                                          writes the approval and returns it: {id, verdicts {workstream: start|later|drop}, ...}
    from_answer(workstream, title, quote, source, at, by, via) -> record
                                          an approval recorded from an answer the person already gave on a card that names the start
                                          (the research hand-off, the audit's grill, "request changes", the owner's `start <n>`)
    require(approval_id, workstream) -> record
                                          the guard: NotApproved unless the id names a recorded approval that marks this workstream Start
    approved(record) -> [workstream ids]  the ones marked Start, in page order

Approvals are JSON files in $SF_APPROVALS_DIR, else $SHIP_LEDGER_DIR/approvals, else ~/.dsh/state/ship-ledger/approvals, so a launch in
another Pane reads the same record. Parses on Python 3.9.
"""

import hashlib
import html
import json
import os
import re
import time
from pathlib import Path

import cards
import page_opened
import review_card

START, LATER, DROP = 'Start', 'Later', 'Drop'
VERDICTS = {START: 'start', LATER: 'later', DROP: 'drop'}
SIZES = ('S', 'M', 'L')
PAGE = 'proposal.html'
FEEDBACK = 'proposal-feedback.md'
ID = re.compile(r'^A-\d{12}-[0-9a-f]{6}$')


class NotApproved(Exception):
    """The guard's refusal: no recorded approval marks this workstream Start."""


class BadProposal(ValueError):
    pass


def store(env=None):
    env = os.environ if env is None else env
    if env.get('SF_APPROVALS_DIR'):
        return Path(env['SF_APPROVALS_DIR'])
    return Path(env.get('SHIP_LEDGER_DIR') or Path.home() / '.dsh/state/ship-ledger') / 'approvals'


# The proposal -------------------------------------------------------------------------------------------------------------------


def problems(proposal):
    found = []
    streams = proposal.get('workstreams') if isinstance(proposal, dict) else None
    if not isinstance(streams, list) or not streams:
        return ['a proposal has at least one workstream']
    ids = [w.get('id') for w in streams if isinstance(w, dict)]
    if len(ids) != len(streams) or not all(ids) or len(set(ids)) != len(ids):
        found.append(f'every workstream needs its own id: {ids}')
    for w in streams:
        if not isinstance(w, dict):
            continue
        name = w.get('id') or w.get('title') or '?'
        for field in ('title', 'what'):
            if not str(w.get(field) or '').strip():
                found.append(f'{name}: no {field}')
        if w.get('size') not in SIZES:
            found.append(f'{name}: size is one of {", ".join(SIZES)}, not {w.get("size")!r}')
        if not isinstance(w.get('repos'), list) or not w['repos']:
            found.append(f'{name}: name the repos it touches')
        why = w.get('why')
        if not isinstance(why, list) or not why:
            found.append(f"{name}: why quotes the person's words, with source and time")
        else:
            for quote in why:
                if not isinstance(quote, dict) or not all(str(quote.get(k) or '').strip() for k in ('quote', 'source', 'at')):
                    found.append(f'{name}: each why has quote, source and at, not {quote!r}')
        unknown = [d for d in w.get('depends') or [] if d not in ids]
        if unknown:
            found.append(f'{name}: depends on unknown workstreams {unknown}')
    return found


def check(proposal):
    found = problems(proposal)
    if found:
        raise BadProposal('; '.join(found))
    return proposal


def digest(proposal):
    return hashlib.sha256(json.dumps(proposal, sort_keys=True).encode()).hexdigest()


# The page -----------------------------------------------------------------------------------------------------------------------

STYLE = """:root{color-scheme:light dark;--line:#8884;--soft:#8881}
body{font:15px/1.5 system-ui,-apple-system,sans-serif;margin:1rem auto;max-width:60rem;padding:0 1rem}
h1{font-size:1.5rem;margin:.5rem 0}.lead{opacity:.8}
.ws{border:1px solid var(--line);border-radius:10px;padding:.9rem 1.1rem;margin:1rem 0}
.ws h2{font-size:1.1rem;margin:0 0 .35rem}.ws .id{opacity:.6;font-weight:400;margin-right:.4rem}
.meta{display:flex;flex-wrap:wrap;gap:.4rem;margin:.4rem 0}.tag{background:var(--soft);border-radius:6px;padding:.05rem .5rem;font-size:13px}
blockquote{margin:.4rem 0;padding:.2rem .8rem;border-left:3px solid var(--line)}cite{display:block;font-size:13px;opacity:.7;font-style:normal}
dt{font-weight:600;margin-top:.5rem}dd{margin:0}"""


def e(text):
    return html.escape(str(text))


def workstream_html(w, titles):
    quotes = ''.join(f'<blockquote>{e(q["quote"])}<cite>{e(q["source"])}, {e(q["at"])}</cite></blockquote>' for q in w['why'])
    depends = ', '.join(f'{e(d)} {e(titles.get(d, ""))}' for d in w.get('depends') or []) or 'Nothing; it can start now'
    return (
        f'<section class="ws" id="{e(w["id"])}"><h2><span class="id">{e(w["id"])}</span>{e(w["title"])}</h2>'
        f'<div class="meta"><span class="tag">Size {e(w["size"])}</span>'
        + ''.join(f'<span class="tag">{e(r)}</span>' for r in w['repos'])
        + '</div>'
        f'<dl><dt>What it is</dt><dd>{e(w["what"])}</dd><dt>Why</dt><dd>{quotes}</dd>'
        f'<dt>Depends on</dt><dd>{depends}</dd></dl></section>'
    )


def render(proposal):
    check(proposal)
    streams = proposal['workstreams']
    titles = {w['id']: w['title'] for w in streams}
    count = f'{len(streams)} workstream{"s" if len(streams) != 1 else ""}'
    left = proposal.get('left_out') or []
    left_html = '<h2>Left out</h2><ul>' + ''.join(f'<li>{e(i.get("idea"))}: {e(i.get("why"))}</li>' for i in left) + '</ul>' if left else ''
    title = proposal.get('title') or 'Proposed workstreams'
    return (
        f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{e(title)}</title><style>{STYLE}</style><h1>{e(title)}</h1>'
        f'<p class="lead">{count}. Nothing starts until you answer the card: start all, pick some, or send it back.</p>'
        + ''.join(workstream_html(w, titles) for w in streams)
        + left_html
        + '</html>\n'
    )


# The approval -------------------------------------------------------------------------------------------------------------------


def new_id(seed):
    return f'A-{time.strftime("%y%m%d%H%M%S")}-{hashlib.sha256(seed.encode()).hexdigest()[:6]}'


def write(record):
    folder = store()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{record["id"]}.json').write_text(json.dumps(record, indent=1))
    return record


def record(proposal, verdicts, via, by, page='', notes=()):
    """The approval of `proposal`: verdicts maps each workstream id to start, later or drop."""
    check(proposal)
    ids = [w['id'] for w in proposal['workstreams']]
    if set(verdicts) != set(ids) or not set(verdicts.values()) <= set(VERDICTS.values()):
        raise BadProposal(f'a verdict (start, later or drop) for each of {ids}, not {verdicts}')
    seed = f'{digest(proposal)}{time.time()}{os.getpid()}'
    return write({
        'id': new_id(seed),
        'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'by': by,
        'via': via,
        'page': str(page or ''),
        'proposal': digest(proposal),
        'workstreams': {w['id']: {'title': w['title'], 'repos': w['repos'], 'size': w['size']} for w in proposal['workstreams']},
        'order': ids,
        'verdicts': {i: verdicts[i] for i in ids},
        'notes': list(notes),
    })  # fmt: skip


def from_answer(workstream, title, quote, source, at, by, via):
    """One workstream approved by an answer the person gave on a card whose recommended step was this start. Only the person's
    answer counts: one by Autopilot, the orchestrator or Pane is refused."""
    if by != cards.PERSON:
        raise NotApproved(f'{workstream}: the answer was given by {by or "nobody"}, not by you')
    if not str(quote or '').strip():
        raise NotApproved(f'no answer to record for {workstream}')
    proposal = {'workstreams': [{'id': workstream, 'title': title, 'what': title, 'size': 'S', 'repos': ['(the run\'s repo)'],
                                 'why': [{'quote': quote, 'source': source, 'at': at or '?'}]}]}  # fmt: skip
    return record(proposal, {workstream: 'start'}, via=via, by=by)


def from_card(folder, run, workstream, title, key, typed_step, source, typed_label):
    """The approval of a start the person chose on a step's decision card: the card's recorded answer (final-card.json, asked
    through the orchestrator or notify) picked `key`, or the profile's typed copy of the card (`typed_step` in the run's history)
    was answered by the person with `typed_label`, its choice that starts the work. Else NotApproved."""
    card = review_card.load(folder) or {}
    if card.get('key') == key and card.get('via') in ('notify', 'orchestrator'):
        label = next((c['label'] for c in card.get('choices') or [] if c.get('key') == key), key)
        return from_answer(workstream, title, label, source, card.get('at') or time.strftime('%Y-%m-%dT%H:%M:%S%z'), cards.PERSON,
                           card['via'])  # fmt: skip
    typed = [h for h in (run or {}).get('history') or [] if h.get('step') == typed_step and h.get('answer')]
    if typed and str(typed[-1]['answer']).strip() == typed_label:
        last = typed[-1]
        return from_answer(workstream, title, last['answer'], source, last.get('at'), last.get('by'), 'typed card')
    raise NotApproved(f'{workstream}: no answer of yours on the card chose to start it')


def load(approval_id):
    if not approval_id or not ID.match(str(approval_id)):
        raise NotApproved(f'no approval id ({approval_id!r}): propose it on a page and let the person approve it first')
    path = store() / f'{approval_id}.json'
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        raise NotApproved(f'approval {approval_id} is not recorded in {store()}') from None


def require(approval_id, workstream):
    """The guard every launcher calls before it creates a Session, Pane or to-do."""
    found = load(approval_id)
    verdict = (found.get('verdicts') or {}).get(workstream)
    if verdict != 'start':
        said = f'marks it {verdict}' if verdict else 'does not name it'
        raise NotApproved(f'approval {approval_id} {said}: {workstream} was not approved to start')
    return found


def approved(found):
    return [i for i in found.get('order') or found.get('verdicts') or [] if found['verdicts'].get(i) == 'start']


def mark_started(approval_id, workstream, what):
    """Remembers what a start created, so starting an approval again creates nothing twice."""
    found = load(approval_id)
    found.setdefault('started', {})[workstream] = what
    write(found)


# The card -----------------------------------------------------------------------------------------------------------------------

ALL, PICK, BACK, LATER_ALL = 'all', 'pick', 'back', 'later'


def proposal_card(proposal):
    streams = proposal['workstreams']
    n = len(streams)
    back = (BACK, 'Send it back with my note', 'Nothing starts; the planner reads your note and proposes again')
    if n == 1:
        step = (ALL, f'start {streams[0]["title"][:70]}')
        others = [(LATER_ALL, 'Later: keep it on the page, start nothing now', 'It stays recorded as Later'), back]
    else:
        step = (ALL, f'start all {n} workstreams')
        others = [(PICK, 'Pick which to start', 'One question per workstream: Start, Later or Drop'), back]
    why = f'{n} proposed workstream{"s" if n != 1 else ""} on the page; each starts only once you approve it.'
    return review_card.card('proposal', step, others, why=why, recommend_detail='Each gets its own run in this Session')


def each_question(w):
    detail = f'Size {w["size"]}, {", ".join(w["repos"])}'
    return {
        'title': cards.short(f'{w["id"]}: {w["title"]}'),
        'choices': [{'label': START, 'detail': detail, 'recommended': True}, {'label': LATER}, {'label': DROP}],
    }


def answer(title, why, page, folder, number, choices=None, questions=None):
    """One card, asked as review_card.post asks: through the orchestrator in a Session, else notify."""
    status = Path(folder) / f'proposal-card-{number}.json'
    if review_card.in_session():
        return cards.relay(title, status_path=status, why=why, choices=choices, questions=questions, files=[page], summary=page)
    args = ['--ui', 'options', '--title', title, '--context', why]
    args += ['--questions', json.dumps(questions)] if questions else ['--choices', json.dumps(choices)]
    args += ['--links', json.dumps([{'label': Path(page).name, 'path': str(page)}])]
    try:
        return cards.ask(args)
    except cards.Unavailable as why_not:
        if 'only the orchestrator' not in str(why_not):
            raise
        return cards.relay(title, status_path=status, why=why, choices=choices, questions=questions, files=[page], summary=page)


def ask_each(proposal, page, folder):
    """{workstream id: verdict} from one Start/Later/Drop question per workstream, 2 to 4 to a card. Unanswered ones are Later."""
    streams = proposal['workstreams']
    verdicts, notes = {}, []
    chunks = cards.split(streams)
    for k, chunk in enumerate(chunks, 1):
        questions = [each_question(w) for w in chunk]
        title = cards.short(f'Which workstreams start? Card {k}/{len(chunks)}')
        why = 'Start runs it now; Later keeps it on the page; Drop leaves it out.'
        if len(chunk) == 1:
            result = answer(questions[0]['title'], why, page, folder, k, choices=questions[0]['choices'])
        else:
            result = answer(title, why, page, folder, k, questions=questions)
        for w, label in zip(chunk, cards.picks(result, len(chunk))):
            verdicts[w['id']] = VERDICTS.get(label, 'later')
        notes += cards.notes(result)
    return verdicts, notes


def ask(proposal, folder, runpane):
    """The page opened beside the run, then its card; (the approval record, 'approved') or (None, 'sent back')."""
    check(proposal)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    page = folder / PAGE
    page.write_text(render(proposal), encoding='utf-8')
    page_opened.open_page(runpane, page, folder, title=proposal.get('title') or 'Proposed workstreams')
    (folder / 'proposal.json').write_text(json.dumps(proposal, indent=1))
    the_card = proposal_card(proposal)
    key, result = review_card.post(the_card, folder, page.resolve())
    notes = cards.notes(result)
    ids = [w['id'] for w in proposal['workstreams']]
    if key == ALL:
        verdicts = {i: 'start' for i in ids}
    elif key == LATER_ALL:
        verdicts = {i: 'later' for i in ids}
    elif key == PICK:
        verdicts, more = ask_each(proposal, page.resolve(), folder)
        notes += more
    else:
        lines = ['# Sent back', '', *[f'- {n}' for n in notes or ['(no note)']]]
        (folder / FEEDBACK).write_text('\n'.join(lines) + '\n')
        return None, 'sent back'
    (folder / FEEDBACK).unlink(missing_ok=True)
    found = record(proposal, verdicts, via=(review_card.load(folder) or {}).get('via') or 'card', by='you', page=page, notes=notes)
    return found, 'approved'
