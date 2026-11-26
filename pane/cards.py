"""Pane Approvals cards, shared by the steps that ask the owner on them (grill-cards, sf#362; matt-batch decide, one card per PR).

    ask(card_args) -> result     one card, answered
    relay(title, ...) -> result  one card a Session worker hands to its orchestrator, answered by the person
    update(item, what_changed)   a new version of a card (`notify --update`), kept on Autopilot's stack (keep_on_stack, sf#409)
    split(items) -> [[...]]      ⌈N/4⌉ cards of 2 to 4 (`notify --questions` takes 2 to 4)
    short(text, limit)           one line, cut with … (Pane refuses a title over 160 characters)
    picks(result, count)         the label picked for each question
    notes(result)                the note and any typed reply, as a list
    remember(why)                why a card was not shown, kept in $PANE_SCRATCH_DIR/notify.err for the typed fallback ask

`runpane notify` waits for the owner up to Pane's own limit, so a call has no timeout of ours. `waiting` goes on with --resume;
Pane giving up after a wait (unavailable after waiting) posts the card again, never drops it. Unavailable at once (Approvals
off, Pane not running, no result printed) raises Unavailable, which the step answers with its own fallback; `ok: false` raises
Refused: the owner never saw the card, and the card is wrong, not Approvals off. PANE_RUNPANE_BIN names runpane (the tests use
a fake). The module parses on Python 3.9 (macOS's /usr/bin/python3).

Who may call `notify` is decided here, before any card goes out (retro 3): a script outside any Pane tab, or a Session's own
orchestrator, posts its card with notify. A worker in a Session never calls notify: ask raises Unavailable at once, as Pane would,
and the step hands the card to its orchestrator as before. A worker in a bare Pane (a tab in no Session) has exactly one way to
ask: `runpane report --state blocked` with the card's question and choices, which Autopilot relays; ask raises Asked, an
Unavailable, so the step takes its own fallback and the answer reaches the tab as `answer: Q-n → …`.

In a Pane Session only the orchestrator asks the person (Pane D-79): `notify` from a step's tab comes back unavailable. `relay`
is that tab's way: `runpane report --state blocked --question <title> --questions|--choices <json> --summary-file <status>`,
whose needs_you gives the card its subtitle, files and Summary page; Pane shows the card at once and the orchestrator relays it.
The answer is read back from `runpane inbox` (its `answers`, matched to this tab and card). Only the person's answer counts:
one by Autopilot, the orchestrator or Pane is not taken, and the card is asked again.
"""

import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import card_dedup
import choices as pane_choices
import readable

PER_CARD = 4  # notify --questions takes 2 to 4
NOTIFY_ERR = 'notify.err'
TITLE_MAX = 150  # Pane refuses a title over 160 characters
PERSON = 'you'  # how `runpane inbox` names an answer the person gave
RELAY_ASKS = 3  # a card answered by someone else is asked again this many times in all, then the step stops


class Unavailable(Exception):
    """Notify went away; `record` holds what the step had answered before it did."""

    def __init__(self, why, record=None):
        super().__init__(why)
        self.record = record


class Asked(Unavailable):
    """A bare worker's card went out as its blocked report (the one way it asks); Autopilot relays it and the answer comes to the tab."""


class NoSession(Asked):
    """relay found the tab in no Pane Session: its blocked report is the card, which Autopilot relays. The step posts no notify
    card after it (that would be a second card for one question); it stops and takes its own fallback."""


class Duplicate(Unavailable):
    """The card was not posted: an open card in the same Session already asks the same (card_dedup). `card` is that card's id."""

    def __init__(self, card):
        super().__init__(f'duplicate of {card}: the same card is already open in this Session; not posted')
        self.card = card


def guarded(session, card_args, post, record=None, scope=None):
    """post() through card_dedup.once (one ledger of posted cards, sf#408). A duplicate of an open card our ledger knows, or of a
    card answered for `scope`, comes back as {'duplicate', 'entry', 'answered'?} for the caller to wait on or read; one only Pane's
    ledger knows raises Duplicate naming the open card."""
    title, choices, questions = card_dedup.questions_of(card_args)
    found = card_dedup.once(session, title, choices=choices, questions=questions, post=post, record=record, scope=scope)
    if isinstance(found, dict) and 'duplicate' in found and set(found) <= {'duplicate', 'entry', 'answered'}:
        if 'answered' in found or (found.get('entry') or {}).get('posted'):
            return found
        raise Duplicate(found['duplicate'])
    return found


def posted_key(card_args):
    title, choices, questions = card_dedup.questions_of(card_args)
    return card_dedup.key(title, choices, questions)


def ledger_mark(card_args, scope=None, **facts):
    """Records what became of a card in the Session's ledger of posted cards (answered, closed, superseded)."""
    card_dedup.mark(card_dedup.posted_path(card_dedup.session_of(None, card_args)), posted_key(card_args), scope, **facts)


class Refused(Exception):
    """Pane refused the card (`ok: false`): the owner never saw it, so it is not an answer."""


def runpane_bin():
    return os.environ.get('PANE_RUNPANE_BIN') or 'runpane'


def notify(*args):
    done = subprocess.run([runpane_bin(), 'notify', *args, '--json'], capture_output=True, text=True, check=False)
    try:
        result = json.JSONDecoder().raw_decode(done.stdout.lstrip())[0]
    except ValueError:
        raise Unavailable(f'runpane notify printed no result: {(done.stderr or done.stdout).strip()[-500:]}') from None
    if not isinstance(result, dict):
        raise Unavailable(f'runpane notify printed {json.dumps(result)[:300]}')
    if result.get('ok') is False or result.get('error'):
        error = result.get('error')
        why = (error.get('message') or error.get('code')) if isinstance(error, dict) else error
        raise Refused(f'Pane refused the card: {why or json.dumps(result)}')
    return result


def remember(why):
    """Keep why a card was not shown in $PANE_SCRATCH_DIR/notify.err (one line per failure), so the typed fallback ask and the
    next reader can name the cause; the step's stderr only reaches its own tab. Returns the file, or None with no scratch folder."""
    scratch = os.environ.get('PANE_SCRATCH_DIR')
    if not scratch:
        return None
    path = Path(scratch) / NOTIFY_ERR
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as out:
        out.write(f'{time.strftime("%Y-%m-%dT%H:%M:%S")} {" ".join(str(why).split())}\n')
    return path


SESSION_ONLY = 'Not shown to the person: in a Pane Session, only the orchestrator asks the person.'


def asker(env=None):
    """Who is asking: 'outside' (no Pane tab) or 'orchestrator' may notify; 'session' (a Session worker) reports to its
    orchestrator; 'bare' (a tab in no Session) reports blocked for Autopilot."""
    env = os.environ if env is None else env
    if env.get('PANE_ORCHESTRATION_SESSION_ID'):
        return 'orchestrator'
    if env.get('PANE_SESSION_DIR'):
        return 'session'
    return 'bare' if env.get('PANE_PANEL_ID') else 'outside'


def ask(card_args, taste=False, scope=None):
    """See ask_card. A card not shown is kept in notify.err with why (remember)."""
    try:
        return ask_card(card_args, taste, scope)
    except (Unavailable, Refused) as why:
        remember(why)
        raise


def ask_card(card_args, taste=False, scope=None):
    """One card, answered. Waiting resumes; Pane giving up after a wait posts the card again; unavailable at once is Unavailable.
    Its question is checked first (pane/choices.py: 3 to 5 suggested answers, exactly one recommended); a card that breaks the
    rule is Refused and never shown. `taste` is a verdict of the person's taste (a UI reference: good, bad or neutral), which has
    no recommendation. A worker never calls notify: in a Session it is Unavailable at once, in a bare Pane the card is its
    blocked report (Asked)."""
    if not taste:
        try:
            pane_choices.check_card_args(card_args)
        except pane_choices.Invalid as why:
            raise Refused(f'the card breaks the answer rule (3 to 5, one recommended): {why}') from None
    card_args = shown_as_html(card_args)
    who = asker()
    if who == 'session':
        raise Unavailable(SESSION_ONLY)
    if who == 'bare':
        raise Asked(report_blocked(card_args))
    def answered(result):  # notify returns once the card is answered: kept as answered, so a scoped repeat reads it back
        return {'id': str(result.get('id') or 'notify'), 'state': card_dedup.ANSWERED, 'result': result} if isinstance(result, dict) else None

    found = guarded(card_dedup.session_of(None, card_args), card_args, lambda: _ask(card_args), record=answered, scope=scope)
    if isinstance(found, dict) and 'duplicate' in found:
        if 'answered' in found:
            print(f'"{arg(card_args, "--title")}" was answered before (card {found["duplicate"]}); not asked again')
            return found['answered']
        raise Duplicate(found['duplicate'])
    return found


def _ask(card_args):
    while True:
        result, waited = notify(*card_args), False
        while result.get('waiting') and result.get('id'):
            waited = True
            result = notify('--resume', str(result['id']))
        if result.get('unavailable'):
            if waited:
                print('Pane stopped waiting on the card; posting it again')
                continue
            reason = result['unavailable'] if isinstance(result['unavailable'], str) else ''
            raise Unavailable(reason or result.get('next') or 'notify is unavailable')
        return result


def stack_settle_seconds():
    """How long update() lets Pane settle a new version before it reads the stack (SF_CARDS_STACK_SETTLE)."""
    return float(os.environ.get('SF_CARDS_STACK_SETTLE') or 3)


def update(item, what_changed, asked=None, extra=()):
    """A new version of card `item` (`runpane notify --update`) after the person's question, answered; returns notify's result.
    Pane marks a stack entry done when its item is answered and does not reopen it when --update puts the item back to waiting
    (sf#409), so the new version would wait with onStack false and Autopilot never brings it up. While the new version waits,
    keep_on_stack() reads `runpane autopilot waiting` once and pushes the item back when it is off the stack. A Session worker
    never calls notify (Unavailable, as ask). `waiting` goes on with --resume; unavailable is Unavailable, and the new version is
    never posted twice."""
    if asker() == 'session':
        raise Unavailable(SESSION_ONLY)
    args = ['--update', str(item), '--what-changed', what_changed, *(['--asked', asked] if asked else []), *extra]
    box = {}

    def call():
        try:
            box['result'] = notify(*args)
        except BaseException as why:  # re-raised on the caller's thread
            box['error'] = why

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    worker.join(stack_settle_seconds())
    if worker.is_alive() or (box.get('result') or {}).get('waiting'):
        keep_on_stack(item)
    worker.join()
    if 'error' in box:
        raise box['error']
    result = box['result']
    while result.get('waiting') and result.get('id'):
        result = notify('--resume', str(result['id']))
    if result.get('unavailable'):
        reason = result['unavailable'] if isinstance(result['unavailable'], str) else ''
        raise Unavailable(reason or result.get('next') or 'notify is unavailable')
    return result


def keep_on_stack(item):
    """Push `item` back onto Autopilot's stack when `runpane autopilot waiting` shows it waiting and off the stack. Returns
    'on-stack', 'not-waiting', 'pushed', or why it could not tell or push; never raises and never posts the card again."""
    try:
        waiting = runpane_json('autopilot', 'waiting')
    except Unavailable as why:
        remember(f'stack check for {item}: {why}')
        return f'unreadable: {why}'
    if waiting.get('ok') is False or not isinstance(waiting.get('items'), list):
        remember(f'stack check for {item}: autopilot waiting printed {json.dumps(waiting)[:300]}')
        return 'unreadable'
    found = next((i for i in waiting['items'] if isinstance(i, dict) and i.get('id') == str(item)), None)
    if found is None:
        return 'not-waiting'
    if found.get('onStack'):
        return 'on-stack'
    try:
        pushed = runpane_json('autopilot', 'stack', 'push', '--item', str(item))
    except Unavailable as why:
        remember(f'stack push for {item}: {why}')
        return f'push failed: {why}'
    if pushed.get('ok') is False or pushed.get('error'):
        remember(f'stack push for {item}: {json.dumps(pushed)[:300]}')
        return 'push refused'
    print(f'card {item} came back as a new version off the Autopilot stack; pushed it back (sf#409)')
    return 'pushed'


def shown_as_html(card_args):
    """The card's links as the person reads them: a Markdown or text file rendered to HTML first (pane/readable.py); a file that
    cannot be rendered refuses the card, never shows it raw."""
    try:
        return readable.card_args(card_args)
    except readable.Unreadable as why:
        raise Refused(f'the card was not posted: {why}') from None


def arg(args, name):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None


def report_blocked(card_args):
    """The card as this tab's blocked report: question, buttons, why and links. Returns what the step says about it."""
    title = arg(card_args, '--title') or 'A question from this run'
    needs_you = {'why': arg(card_args, '--context') or ''}
    try:
        links = json.loads(arg(card_args, '--links') or '[]')
    except ValueError:
        links = []
    files = [link['path'] for link in links if isinstance(link, dict) and link.get('path')]
    pages = [f'{link.get("label") or link["url"]}: {link["url"]}' for link in links if isinstance(link, dict) and link.get('url')]
    if files:
        needs_you['files'] = files
    if pages:
        needs_you['why'] = ' '.join([needs_you['why'], *pages]).strip()
    folder = Path(os.environ.get('PANE_SCRATCH_DIR') or tempfile.gettempdir())
    folder.mkdir(parents=True, exist_ok=True)
    status = folder / 'blocked-card.json'
    status.write_text(json.dumps({'needs_you': needs_you}, indent=1))
    args = ['report', '--state', 'blocked', '--question', title, '--summary-file', str(status)]
    for name in ('--questions', '--choices'):
        if arg(card_args, name):
            args += [name, arg(card_args, name)]
            break
    reported = runpane_json(*args)
    if reported.get('ok') is False or reported.get('error'):
        error = reported.get('error')
        why = (error.get('message') or error.get('code')) if isinstance(error, dict) else error
        raise Refused(f'Pane refused the blocked report: {why or json.dumps(reported)}')
    return f'"{title}" went out as this tab\'s blocked report (this Pane is in no Session); Autopilot relays it and the answer comes to this tab'


def runpane_json(*args):
    done = subprocess.run([runpane_bin(), *args, '--json'], capture_output=True, text=True, check=False)
    try:
        result = json.JSONDecoder().raw_decode(done.stdout.lstrip())[0]
    except ValueError:
        raise Unavailable(f'runpane {args[0]} printed no result: {(done.stderr or done.stdout).strip()[-500:]}') from None
    if not isinstance(result, dict):
        raise Unavailable(f'runpane {args[0]} printed {json.dumps(result)[:300]}')
    return result


def heartbeat_seconds():
    """The fallback heartbeat of a card's wait: it wakes on Pane's item.answered event (pane/events.py), and with none for this
    long it reads the inbox once anyway. SF_CARDS_POLL is the old name, kept for the tests that set it."""
    return float(os.environ.get('SF_CARDS_HEARTBEAT') or os.environ.get('SF_CARDS_POLL') or 600)


def relay(title, *, status_path, why='', choices=None, questions=None, files=(), summary=None, extra=(), resume=None, on_posted=None,
          scope=None):
    """One card handed to the orchestrator as a blocked report, answered by the person. Returns notify's result shape
    ({answer, answers?, note?} or {reply}), so picks() and notes() read it as they read a notify answer. The question is checked as
    ask() checks it. `resume` ({session, panel, asked_at, item}) is a card already open: its answer is waited for and no report is
    made; `on_posted` gets the same shape for each report made, so a caller can record it before waiting.

    Every report is kept in the Session's ledger of posted cards (card_dedup, sf#408): the same card from another tab while it is
    open posts nothing and waits on the first card's answer; with a `scope` (a grill round's card) a card already answered for it
    is not posted again and its answer is returned."""
    try:
        pane_choices.check_questions(questions) if questions else pane_choices.check(choices, title)
    except pane_choices.Invalid as why:
        raise Refused(f'the card breaks the answer rule (3 to 5, one recommended): {why}') from None
    needs_you = {'why': why}
    try:
        files = [str(readable.page(f)) for f in files]
        summary = readable.page(summary) if summary else summary
    except readable.Unreadable as why_not:
        raise Refused(f'the card was not posted: {why_not}') from None
    if files:
        needs_you['files'] = files
    if summary:
        needs_you['summary'] = str(summary)
    status_path.write_text(json.dumps({'needs_you': needs_you}, indent=1))
    args = ['report', '--state', 'blocked', '--question', title, '--summary-file', str(status_path)]
    args += ['--questions', json.dumps(questions)] if questions else ['--choices', json.dumps(choices)]
    args += list(extra)  # such as --pr <n> --head <sha>, so the orchestrator's card names the PR
    return _relay(title, args, questions, choices, resume, on_posted, scope)


def _relay(title, args, questions, choices, resume, on_posted, scope=None):
    """Each report goes through the guard; a duplicate of a card in our ledger is waited on (open) or read back (answered), never
    posted again. A resumed card is this tab's own open card, so it is waited on without the guard. The ledger entry follows the
    card: answered by the person, superseded when someone else answered it and it is asked again, closed when it left unanswered."""
    others, shape = [], questions or [{'title': title, 'choices': choices}]
    mine = (posted_key(args), scope)
    for _ in range(RELAY_ASKS):
        if resume:
            waiting, resume = resume, None
        else:
            found = guarded(card_dedup.session_of(), args, lambda: runpane_json(*args), record=_posted_entry, scope=scope)
            if 'duplicate' in found:
                if 'answered' in found:
                    print(f'"{title}" was answered before; not asked again')
                    return found['answered']
                entry = found['entry']
                print(f'"{title}" is already on a card ({entry.get("id")}); waiting for its answer instead of posting it again')
                waiting, mine = entry['posted'], (entry.get('key') or mine[0], entry.get('scope'))
            else:
                waiting = _reported(title, found)
                if on_posted:
                    on_posted(waiting)
        try:
            got = wait_for_answer(waiting['session'], waiting.get('panel'), title, waiting.get('asked_at') or '', waiting.get('item'))
        except Closed:
            card_dedup.mark(_ledger(), mine[0], mine[1], state=card_dedup.CLOSED)
            raise
        if got.get('by') == PERSON:
            # who answered and the card's id travel with the answer, so a PR's decision is kept as the person's (sf#412)
            result = {**as_result(got.get('answer') or '', shape), 'by': PERSON, 'approval': got.get('id')}
            card_dedup.mark(_ledger(), mine[0], mine[1], state=card_dedup.ANSWERED, result=result)
            if scope and mine[1] != scope:
                card_dedup.mark(_ledger(), mine[0], scope, state=card_dedup.ANSWERED, result=result)
            return result
        card_dedup.mark(_ledger(), mine[0], mine[1], state=card_dedup.SUPERSEDED, by=got.get('by'))
        mine = (posted_key(args), scope)
        others.append(got.get('by') or 'someone else')
        print(f'"{title}" was answered by {got.get("by")}, not by you; asking again: only you answer it')
    raise Unavailable(f'the card was answered by {", ".join(others)}, never by you, {RELAY_ASKS} times')


def _ledger():
    return card_dedup.posted_path(card_dedup.session_of())


def _posted_entry(reported):
    """The ledger entry of a report Pane took: where its answer is read (session, panel, asked_at). None for one it refused."""
    if not isinstance(reported, dict) or reported.get('ok') is False or reported.get('error') or not reported.get('sessionIds'):
        return None
    posted = {
        'session': reported['sessionIds'][0],
        'panel': reported.get('panelId'),
        'asked_at': (reported.get('report') or {}).get('reportedAt') or '',
    }
    return {'id': f'report:{posted["panel"]}@{posted["asked_at"]}', 'posted': posted}


def _reported(title, reported):
    if reported.get('ok') is False or reported.get('error'):
        error = reported.get('error')
        why_not = (error.get('message') or error.get('code')) if isinstance(error, dict) else error
        raise Refused(f'Pane refused the card: {why_not or json.dumps(reported)}')
    sessions = reported.get('sessionIds') or []
    if not sessions:
        raise NoSession(f'"{title}" went out as this tab\'s blocked report; the tab is in no Pane Session, so Autopilot relays it')
    return {
        'session': sessions[0],
        'panel': reported.get('panelId'),
        'asked_at': (reported.get('report') or {}).get('reportedAt') or '',
    }


class Closed(Unavailable):
    """The card left the inbox with no answer (closed by the person, or the report superseded)."""


def wait_for_answer(session, panel, title, asked_at, item=None):
    """The inbox answer to this tab's card, waiting for it however long the person takes. A card that leaves the inbox with no
    answer (closed, or the worker's report superseded) is Closed. `item` names an inbox item already known to be this card.
    Between two reads of the inbox it waits on Pane's item.answered event for this tab's Pane (pane/events.py), not a timer; the
    heartbeat is only the fallback."""
    import events  # pane/events.py, beside this file

    cursor = events.Cursor()
    events.start(runpane_bin(), cursor)  # before the first read: an answer given after it is an event, never missed
    pane = os.environ.get('PANE_SESSION_ID')
    seen, gone = item, 0
    while True:
        inbox = runpane_json('inbox', '--session', session)
        for item in inbox.get('items') or []:
            report = item.get('report') or {}
            if item.get('panelId') == panel and report.get('question') and report.get('reportedAt') == asked_at:
                seen = item.get('id')
        for answer in inbox.get('answers') or []:
            mine = answer.get('id') == seen if seen else answer.get('panelId') == panel and answer.get('title') == title
            if mine and (answer.get('answeredAt') or '') >= asked_at:
                return answer
        gone = gone + 1 if seen and not any(item.get('id') == seen for item in inbox.get('items') or []) else 0
        if gone >= 2:  # twice in a row: an answer recorded just after its item left is still read
            raise Closed(f'"{title}" was closed without an answer')
        if gone:
            continue  # the item left: read once more at once, for an answer recorded just after
        woke = events.wait_one(runpane_bin(), cursor, ('item.answered',), panes=[pane] if pane else (), timeout=heartbeat_seconds())
        if woke.get('kind') == '_error':
            time.sleep(min(heartbeat_seconds(), 30))  # no watch: the fallback heartbeat, labelled as such
        elif 'gen' in woke:
            cursor.mark(woke)


def as_result(text, questions):
    """An inbox answer (`a · b — "note"`, or a typed reply) in notify's result shape. Picks that are not the card's own labels
    are a typed reply: kept whole as a note, never guessed into a pick."""
    head, note = text, ''
    if text.endswith('"') and ' — "' in text:
        head, note = text.split(' — "', 1)
        note = note[:-1]
    parts = head.split(' · ') if len(questions) > 1 else [head]
    fits = len(parts) == len(questions) and all(
        part == '—' or any(c.get('label') == part for c in q.get('choices') or []) for part, q in zip(parts, questions)
    )
    if not fits:
        return {'reply': text}
    picks = ['' if part == '—' else part for part in parts]
    result = {'answer': picks[0], 'answers': picks} if len(questions) > 1 else {'answer': picks[0]}
    if note:
        result['note'] = note
    return result


def split(items):
    """⌈N/4⌉ cards, as even as possible, so no card of a bigger set holds one item alone."""
    if not items:
        return []
    count = math.ceil(len(items) / PER_CARD)
    base, extra = divmod(len(items), count)
    cards, start = [], 0
    for k in range(count):
        size = base + (1 if k < extra else 0)
        cards.append(items[start : start + size])
        start += size
    return cards


def short(text, limit=TITLE_MAX):
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + '…'


def typed(result):
    """The owner typed a reply in the card's box instead of picking: its text is a note, never a pick."""
    return 'reply' in result


def picks(result, count):
    """The label picked for each question; a typed reply without picks leaves them empty."""
    given = result.get('answers') if isinstance(result.get('answers'), list) else result.get('picks')
    if isinstance(given, list):
        labels = [p if isinstance(p, str) else (p or {}).get('label') or (p or {}).get('answer') or '' for p in given]
    elif result.get('answer') and not typed(result):
        labels = [result['answer']]
    else:
        labels = []
    return (labels + [''] * count)[:count]


def notes(result):
    return [text.strip() for text in (result.get('note'), result.get('reply')) if isinstance(text, str) and text.strip()]
