#!/usr/bin/env python3
"""The ticket unblocker (owner, 2026-11-26): "I want all tickets to be 'me unblocked', only depending on another ticket, so the loop
can run smoothly." Every open ticket is in one state, decided by code with no model:

    workable   labelled ready-for-agent, none of the hold labels, every dependency done (closed) or queued (ready-for-agent);
               the queue keeper (keeper.py) starts it under its cap once its blockers are closed
    ticket     waits on ticket #n: an open dependency (`Blocked by`, GitHub's dependencies) or a valid Parked line
    person     waits on the person, and must have an open card: needs-info, needs-triage, needs-human, ready-for-human,
               wayfinder:grilling/research/prototype, an unlabelled ticket, or a parked ticket without both a reason and a ticket
    lookup     every open question of the ticket can be answered by the repository itself: a lookup worker is on it
    map        a wayfinder:map, which is an index of tickets and never itself work

    python3 loop/scripts/unblocker.py once [--dry-run]   one pass over every repo of ticket-sources.json with a `keeper` entry
    python3 loop/scripts/unblocker.py hold <card.json>   (internal) holds one card's `runpane notify` call until it is answered;
                                                         an identical card already open in the Session is not posted again
                                                         (pane/card_dedup.py), and the ticket counts that card as its own

The keeper's watch (keeper.py watch) runs a pass before each of its own, so an applied answer is started in the same event.

One pass, per repo:
1. its open issues, each classified (classify(ticket, graph): a pure function of the ticket and its dependencies' states);
2. answers: a card the person answered is applied ticket by ticket: the hold labels come off and ready-for-agent goes on (or the
   ticket is closed when they picked Close), and an `## Answered` section appended to the issue body quotes their answer, the card
   id and Pane's Q-n (scripts post no issue comments: lint/check-no-pr-comments.mjs); the keeper then queues it;
3. lookups: a question line tagged `lookup: <path or command>` (the rule below) goes to a lookup worker, not the card;
4. cards: the `person` tickets with no open card and inputs not already asked go on grilling cards of up to 4 questions each
   (cards.split), posted to the repo's own Session (keeper.session_for; never a forbidden Session). A question offers the ticket's
   own options when it lists them as (a) … (b) … (c) …, else build it as written, build it with the note (recommended when the
   ticket lists open questions), or close it, with exactly one recommended (pane/choices.py). Its links are the issue and the research files the body names, rendered to HTML;
5. the status file plans/reports/loop/keeper/<repo>.tickets.json and .html: the count per state and each ticket's state and card;
6. the breach: a person or lookup ticket with no open card (or no live lookup worker) for 15 minutes posts ONE card naming it,
   never again for the same reason, and the pass exits 1 (keeper.py's mechanism).

Never re-raised: a ticket whose card is open, or whose inputs are unchanged since its last card (inputs = its number, updated_at,
labels and a hash of its body). A card that went away unanswered with the same inputs is a breach, not a second card.

The lookup rule (deterministic): in the ticket body, a question is each non-empty bullet or line under a heading that names
questions or decisions ("Open questions", "Open question for the owner", "Open decisions for the owner", "Questions"). A question
whose line carries `lookup: <path|command>` is answered by the repository: a file or folder path, or a read-only command in
backticks (`git log …`, `gh pr view …`). Only untagged questions go on the card. A ticket whose every question is tagged is in state
`lookup`; one with both gets a card with the untagged ones and a lookup worker for the rest.
Parses on Python 3.9.
"""

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'pane'))

import card_dedup
import cards as pane_cards
import choices as pane_choices
import keeper
from eligibility import HOLD_LABELS, WORKABLE_LABEL

OUT = keeper.OUT
STATES = ('workable', 'ticket', 'person', 'lookup', 'map')
PERSON_LABELS = ('needs-info', 'needs-triage', 'needs-human', 'ready-for-human', 'wayfinder:grilling', 'wayfinder:research',
                 'wayfinder:prototype')  # fmt: skip
MAP_LABEL = 'wayfinder:map'
BREACH_MINUTES = 15
CLOSE = 'Close it: not needed'
BUILD = 'Build it as the ticket says'
WITH_NOTE = 'Build it with my note on this card'
PARKED = re.compile(r'(?im)^\W*parked\b\s*[:\-–—]\s*(?P<reason>[^;\n]*?)\s*;\s*waits? on\s+(?P<ref>(?:[\w.-]+/[\w.-]+)?#\d+)')
QUESTION_HEADING = re.compile(r'(?im)^#{1,6}\s+(?:open\s+(?:questions?|decisions?)|questions?)\b.*$')
HEADING = re.compile(r'(?m)^#{1,6}\s')
LOOKUP = re.compile(r'\s*lookup:\s*`?(?P<what>[^`\n]+?)`?\s*$', re.IGNORECASE)
OPTION = re.compile(r'\(([a-e])\)\s*(.+?)(?=\s*\([a-e]\)\s|$)', re.DOTALL)
RESEARCH = re.compile(r'(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.md)\b')


# Pure rules -----------------------------------------------------------------------------------------------------------------------


def parked_on(body, slug):
    """(reason, (slug, n)) of a ticket's `Parked: <reason>; waits on #n` line, or None when it states not both."""
    match = PARKED.search(body or '')
    if not match or not match.group('reason').strip():
        return None
    refs = keeper.REFERENCE.findall(match.group('ref'))
    repo, number = refs[0]
    return match.group('reason').strip(), (repo or slug, int(number))


def questions(body):
    """(questions for the person, [{question, lookup}]) of a ticket body, by the lookup rule in the module's doc."""
    text = body or ''
    asks, lookups = [], []
    for heading in QUESTION_HEADING.finditer(text):
        tail = text[heading.end() :]
        stop = HEADING.search(tail)
        for line in (tail[: stop.start()] if stop else tail).splitlines():
            line = re.sub(r'^\s*(?:[-*+]|\d+[.)])\s*', '', line).strip()
            if not line:
                continue
            tagged = re.search(r'\blookup:', line, re.IGNORECASE)
            if tagged:
                found = LOOKUP.search(line[tagged.start() :])
                question = line[: tagged.start()].strip()
                if found and question:
                    lookups.append({'question': question, 'lookup': found.group('what').strip()})
                continue
            asks.append(line)
    return asks, lookups


def _ref(ref, slug):
    return f'#{ref[1]}' if ref[0].lower() == slug.lower() else f'{ref[0]}#{ref[1]}'


def classify(ticket, graph):
    """{state, why, waits_on?} of one open ticket. `ticket` is {number, slug, labels, body, dependencies: [(slug, n)]}; `graph`
    maps (slug, n) to 'done', 'queued' or 'open' (a dependency missing from it counts as open)."""
    labels, slug, body = list(ticket.get('labels') or []), ticket['slug'], ticket.get('body') or ''
    if MAP_LABEL in labels:
        return {'state': 'map', 'why': 'a wayfinder map, an index of tickets'}
    if 'parked' in labels:
        parked = parked_on(body, slug)
        if not parked:
            return {'state': 'person', 'why': 'parked without both a reason and the ticket it waits on'}
        reason, ref = parked
        if graph.get((ref[0], ref[1])) == 'done' or graph.get((slug, ref[1])) == 'done' and ref[0] == slug:
            return {'state': 'person', 'why': f'parked on {_ref(ref, slug)}, which is done: unpark or close it'}
        return {'state': 'ticket', 'why': f'parked: {reason}', 'waits_on': _ref(ref, slug)}
    held = [name for name in PERSON_LABELS if name in labels]
    asks, lookups = questions(body)
    if held or WORKABLE_LABEL not in labels:
        why = 'labelled ' + ', '.join(held) if held else 'no ready-for-agent label: it needs triage'
        if lookups and not asks and held:
            return {'state': 'lookup', 'why': why + '; every question can be looked up'}
        return {'state': 'person', 'why': why}
    other = [name for name in HOLD_LABELS if name in labels and name not in PERSON_LABELS]
    if other:
        return {'state': 'person', 'why': 'labelled ' + ', '.join(other)}
    deps = list(dict.fromkeys(list(ticket.get('dependencies') or []) + keeper.body_blockers(body, slug)))
    for ref in deps:
        if graph.get(ref) not in ('done', 'queued'):
            return {'state': 'ticket', 'why': f'waits on {_ref(ref, slug)}', 'waits_on': _ref(ref, slug)}
    return {'state': 'workable', 'why': 'ready for an agent'}


def inputs_key(issue):
    """What a card was asked on: the number, updated_at, labels and a hash of the body. Any change asks again."""
    labels = sorted(label['name'] for label in issue.get('labels') or [])
    body = hashlib.sha256((issue.get('body') or '').encode()).hexdigest()[:16]
    return f'{issue["number"]}|{issue.get("updated_at")}|{",".join(labels)}|{body}'


def options_of(body):
    """The ticket's own options, `(a) … (b) … (c) …` under an open-question heading, as [(letter, text)]; [] when it lists none."""
    for heading in QUESTION_HEADING.finditer(body or ''):
        tail = body[heading.end() :]
        stop = HEADING.search(tail)
        section = ' '.join((tail[: stop.start()] if stop else tail).split())
        found = [(m.group(1), m.group(2).strip().rstrip('.')) for m in OPTION.finditer(section)]
        if len(found) >= 2:
            return found[:4]
    return []


def question(row):
    """One card question for a `person` ticket: its own options plus Close, or build / build with the note / close. Exactly one is
    recommended: the option the ticket marks recommended, else its first."""
    asks = row.get('asks') or []
    why = row.get('why') or ''
    if asks:
        why += '. Open: ' + ' '.join(asks)[:400]
    options = options_of(row.get('body') or '')
    if options:
        marked = next((i for i, (_, text) in enumerate(options) if 'recommended' in text.lower()), 0)
        picks = [{'label': pane_cards.short(f'({letter}) {re.sub(r"(?i)[ (]*recommended[) ]*", " ", text).strip()}', 80),
                  'detail': text, **({'recommended': True} if i == marked else {})} for i, (letter, text) in enumerate(options)]  # fmt: skip
        picks.append({'label': CLOSE, 'detail': 'Close the ticket as not needed.'})
    else:  # open questions: the answer belongs in the note; none listed: build it as written
        picks = [
            {'label': BUILD, 'detail': 'It goes to ready-for-agent and the queue starts it.', **({} if asks else {'recommended': True})},
            {
                'label': WITH_NOTE,
                'detail': "Type the answer in the card's note; it is posted on the ticket for the builder.",
                **({'recommended': True} if asks else {}),
            },
            {'label': CLOSE, 'detail': 'Close the ticket as not needed.'},
        ]
    found = {'title': pane_cards.short(f'#{row["number"]} {row["title"]}', 150), 'why': why[:600], 'choices': picks[:5],
             'ticket': row['number']}  # fmt: skip
    pane_choices.check(found['choices'], found['title'])
    return found


def comment_text(card_id, answer_id, pick, note, title):
    lines = [f'Answered by the person on card {card_id}' + (f' ({answer_id})' if answer_id else '') + f': "{title}"', '']
    if pick:
        lines += [f'> {pick}', '']
    if note:
        lines += ['> ' + line for line in note.splitlines()] + ['']
    lines.append('The unblocker relabelled it ready-for-agent; the queue keeper starts it.' if pick != CLOSE else 'Closed as not needed.')
    return '\n'.join(lines)


# The world --------------------------------------------------------------------------------------------------------------------------


class World(keeper.World):
    """keeper.World plus the reads and writes of the unblocker. The tests replace it."""

    def __init__(self, runpane=None, out=OUT):
        super().__init__(runpane)
        self.out = out

    def all_issues(self, slug):
        import gh_rest

        found = gh_rest.get_all(f'repos/{slug}/issues?state=open&sort=created&direction=asc&per_page=100')
        return [i for i in found if 'pull_request' not in i]

    def internal_session(self, session):
        found = self._json('sessions', 'get', '--session', session)
        return ((found or {}).get('session') or {}).get('internalSessionId')

    def raise_card(self, card, session):
        """Posts the card in the repo's Session by holding its notify call in a detached process (`unblocker.py hold`): the card
        is filed under the Session whose orchestrator tab the call names, and stays until it is answered or the holder ends."""
        internal = self.internal_session(session)
        if not internal:
            return False, f'Pane has no Session {session}'
        qs = [{k: q[k] for k in ('title', 'why', 'choices') if q.get(k)} for q in card['questions']]
        args = [
            'notify',
            '--ui',
            'options',
            '--title',
            card['title'],
            '--context',
            card['context'],
            '--links',
            json.dumps(card['links'][:6]),
        ]
        args += ['--questions', json.dumps(qs)] if len(qs) > 1 else ['--choices', json.dumps(qs[0]['choices'])]
        try:
            pane_choices.check_card_args(args)
        except pane_choices.Invalid as why:
            return False, f'the card breaks the answer rule: {why}'
        path = self.out / 'cards' / f'{card["id"]}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'card': card, 'args': args, 'pane': internal, 'session': session}, indent=1) + '\n')
        with open(path.with_suffix('.log'), 'a') as log:
            child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), 'hold', str(path)], stdout=log, stderr=log,
                                     start_new_session=True, cwd=str(ROOT))  # fmt: skip
        record = json.loads(path.read_text())
        record['pid'] = child.pid
        path.write_text(json.dumps(record, indent=1) + '\n')
        return True, ''

    def _record(self, record):
        try:
            return json.loads((self.out / 'cards' / f'{record["id"]}.json').read_text())
        except (OSError, ValueError):
            return {}

    def card_result(self, record):
        return self._record(record).get('result')

    def card_open(self, record):
        found = self._record(record)
        if found.get('duplicate'):  # the same card was already open in the Session (card_dedup): open while that one is
            return any(ident == found['duplicate'] for ident, _ in card_dedup.open_cards(found.get('session'), os.environ) or [])
        if found.get('result') or not found.get('pid'):
            return False
        try:
            os.kill(found['pid'], 0)
            return True
        except OSError:
            return False

    def relabel(self, slug, number, add, remove):
        import gh_rest

        ok = True
        for name in remove:
            status, _, _ = gh_rest.request(f'repos/{slug}/issues/{number}/labels/{name.replace(":", "%3A")}', method='DELETE')
            ok = ok and status in (200, 404)
        for name in add:
            status, _, _ = gh_rest.request(f'repos/{slug}/issues/{number}/labels', method='POST', fields=[f'labels[]={name}'])
            ok = ok and status == 200
        return ok

    def comment(self, slug, number, text):
        """The answer appended to the issue's own body as an `## Answered` section: scripts post no issue comments (owner,
        2026-11-17, lint/check-no-pr-comments.mjs), and the builder reads the body."""
        import gh_rest

        body = (gh_rest.get_json(f'repos/{slug}/issues/{number}') or {}).get('body') or ''
        fields = [f'body={body.rstrip()}\n\n## Answered\n\n{text}\n']
        return gh_rest.request(f'repos/{slug}/issues/{number}', method='PATCH', fields=fields)[0] == 200

    def close(self, slug, number):
        import gh_rest

        fields = ['state=closed', 'state_reason=not_planned']
        return gh_rest.request(f'repos/{slug}/issues/{number}', method='PATCH', fields=fields)[0] == 200

    def start_lookup(self, repo, source, session, row, lookups):
        """One worker that answers the tagged questions from the repository and posts the answers on the ticket."""
        checkout = os.path.expanduser(source.get('checkout') or str(ROOT))
        asked = '\n'.join(f'- {item["question"]} (look in: {item["lookup"]})' for item in lookups)
        prompt = (
            f'Lookup for {row["url"]}. Answer each question below from the repository only (read the file or folder, or run the '
            'read-only command named) and change no code. Append ONE `## Looked up` section to the issue body (`gh issue edit --body-file`), '
            'quoting each question and its answer with the file and line or the command output it came from, and remove the '
            f'`lookup:` tag from each answered line. Then `runpane report --state done`.\n{asked}'
        )
        name = f'lookup-{repo}-{row["number"]}'
        started = self._json('agents', 'start', '--repo', checkout, '--name', name, '--agent', 'claude', '--prompt', prompt, '--yes')
        pane = ((started or {}).get('pane') or {}).get('paneId') or (started or {}).get('paneId')
        if not pane:
            return False, 'runpane agents start gave no Pane'
        self._json('sessions', 'associate', '--session', session, '--pane', pane)
        return True, pane

    def lookup_running(self, record):
        return any(p.get('paneId') == record.get('pane') and p.get('status') in keeper.LIVE for p in self.panes() or [])


# One pass ---------------------------------------------------------------------------------------------------------------------------


def research_links(body, source, pages):
    """[{label, path}] for each .md the body names that exists in the repo's checkout, rendered to HTML under `pages`."""
    checkout = Path(os.path.expanduser(source.get('checkout') or str(ROOT)))
    found = []
    for name in dict.fromkeys(RESEARCH.findall(body or '')):
        path = checkout / name
        if not path.is_file():
            continue
        out = pages / (re.sub(r'[^\w.-]', '_', name)[:-3] + '.html')
        out.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(['node', str(ROOT / 'review/markdown-page.mjs'), '--in', str(path), '--out', str(out)],
                              capture_output=True, text=True, check=False)  # fmt: skip
        if done.returncode == 0 and out.is_file():
            found.append({'label': Path(name).name[:-3][:60], 'path': str(out)})
    return found


def graph_of(slug, issues, world):
    """(slug, n) -> done | queued | open for every issue of the repo and every dependency the bodies name."""
    graph = {}
    for item in issues:
        names = [label['name'] for label in item.get('labels') or []]
        workable = WORKABLE_LABEL in names and not any(h in names for h in HOLD_LABELS)
        graph[(slug, item['number'])] = 'queued' if workable else 'open'
    for item in issues:
        refs = keeper.body_blockers(item.get('body'), slug)
        parked = parked_on(item.get('body'), slug)
        refs += [parked[1]] if parked else []
        for ref in refs:
            if ref not in graph:
                graph[ref] = 'open' if world.is_open(*ref) else 'done'
    return graph


def repo_pass(repo, source, world, state, now, dry_run, config, env, pages):
    from loop import on_github

    slug = '/'.join(on_github(source))
    issues = world.all_issues(slug)
    by_number = {i['number']: i for i in issues}
    rs = state.setdefault(repo, {})
    asked, cards, lookups = rs.setdefault('asked', {}), rs.setdefault('cards', {}), rs.setdefault('lookups', {})
    session = keeper.session_for(repo, source, config, env)
    why_not = None if session else 'no Session is configured for this repo (ticket-sources.json keeper.session)'
    applied = []
    # answers
    for card_id, record in list(cards.items()):
        result = None if dry_run else world.card_result(record)
        if not result:
            continue
        picks = pane_cards.picks(result, len(record['tickets']))
        note = '\n'.join(pane_cards.notes(result))
        for number, pick in zip(record['tickets'], picks):
            if number not in by_number:
                continue
            labels = [l['name'] for l in by_number[number].get('labels') or []]
            if not pick and not note:
                continue
            world.comment(slug, number, comment_text(card_id, result.get('id'), pick, note, by_number[number]['title']))
            if pick == CLOSE:
                world.close(slug, number)
            elif pick:
                world.relabel(slug, number, [WORKABLE_LABEL], [name for name in labels if name in HOLD_LABELS])
            applied.append(f'#{number}')
        del cards[card_id]
    if applied:
        issues = world.all_issues(slug)
        by_number = {i['number']: i for i in issues}
    graph = graph_of(slug, issues, world)
    open_cards = {n: cid for cid, rec in cards.items() for n in rec['tickets'] if dry_run or world.card_open(rec)}
    for cid in [cid for cid, rec in cards.items() if not dry_run and not world.card_open(rec)]:
        del cards[cid]
    rows, to_ask = [], []
    for item in issues:
        labels = [l['name'] for l in item.get('labels') or []]
        deps = (
            [] if not (item.get('issue_dependencies_summary') or {}).get('blocked_by') else world.dependency_blockers(slug, item['number'])
        )
        found = classify({'number': item['number'], 'slug': slug, 'labels': labels, 'body': item.get('body'), 'dependencies': deps}, graph)
        asks, tagged = questions(item.get('body'))
        key = inputs_key(item)
        row = {'number': item['number'], 'title': item['title'], 'url': item['html_url'], 'labels': labels, **found,
               'waits_on': found.get('waits_on'), 'card': open_cards.get(item['number']), 'lookup': None}  # fmt: skip
        if found['state'] in ('person', 'lookup') and tagged and session:
            record = lookups.get(str(item['number']))
            if record and record['key'] == key:
                row['lookup'] = record.get('pane') if (dry_run or world.lookup_running(record)) else None
            elif not dry_run:
                ok, pane = world.start_lookup(repo, source, session, row, tagged)
                lookups[str(item['number'])] = {'key': key, 'pane': pane if ok else None, 'at': now}
                row['lookup'] = pane if ok else None
            else:
                row['lookup'] = 'would start'
        if found['state'] == 'person' and not row['card'] and asked.get(str(item['number'])) != key:
            to_ask.append({**row, 'body': item.get('body') or '', 'asks': asks, 'key': key})
        rows.append(row)
    # cards
    posted = []
    if to_ask and session:
        for batch in pane_cards.split(to_ask):
            qs = [question(r) for r in batch]
            ident = 'U-' + hashlib.sha256('|'.join(r['key'] for r in batch).encode()).hexdigest()[:10]
            links = [{'label': f'#{r["number"]} on GitHub', 'url': r['url']} for r in batch]
            for r in batch:
                links += research_links(r['body'], source, pages / repo)
            card = {
                'id': ident, 'questions': qs, 'links': links[:6], 'tickets': [r['number'] for r in batch],
                'title': pane_cards.short(f'{repo}: {len(batch)} ticket{"s" if len(batch) > 1 else ""} wait on you to start', 150),
                'context': f'Each answer moves the ticket to the build queue or closes it. Card {ident}.',
            }  # fmt: skip
            if dry_run:
                print(
                    'unblocker: would post ' + json.dumps({'session': session, 'title': card['title'], 'tickets': card['tickets']}),
                    file=sys.stderr,
                )
                ok, why = True, ''
            else:
                ok, why = world.raise_card(card, session)
            for r in batch:
                row = next(x for x in rows if x['number'] == r['number'])
                if ok:
                    row['card'] = ident
                    if not dry_run:  # a dry run asks nothing, so the next pass would still ask
                        asked[str(r['number'])] = r['key']
                else:
                    row['card_failed'] = why
            if ok and not dry_run:
                cards[ident] = {'id': ident, 'tickets': card['tickets'], 'at': now}
                posted.append(ident)
            else:
                why_not = why_not or why
    counts = {s: sum(1 for r in rows if r['state'] == s) for s in STATES}
    return {'session': session, 'why_not': why_not, 'counts': counts, 'tickets': rows, 'posted': posted, 'applied': applied}


def breaches_of(report, state, now):
    """Person and lookup tickets with no open card (or live lookup worker) for more than 15 minutes; `post` only the first time a
    ticket is in breach for its reason."""
    found = []
    clocks, posted = state.setdefault('since', {}), state.setdefault('posted', {})
    for repo, data in report['repos'].items():
        for row in data['tickets']:
            key = f'{repo}#{row["number"]}'
            stuck = row['state'] in ('person', 'lookup') and not row.get('card') and not row.get('lookup')
            if not stuck:
                clocks.pop(key, None)
                posted.pop(key, None)
                continue
            since = clocks.setdefault(key, now)
            if now - since <= BREACH_MINUTES * 60:
                continue
            reason = (
                row.get('card_failed') or data.get('why_not') or 'its card was closed without an answer and its inputs have not changed'
            )
            found.append({'repo': repo, 'number': row['number'], 'state': row['state'], 'reason': reason, 'since': since,
                          'post': posted.get(key) != reason})  # fmt: skip
            posted[key] = reason
    return found


STYLE = keeper.STYLE + '.workable{color:#0a7d32}.ticket{color:#777}.person{color:#b25e00}.lookup{color:#2a5db0}.map{color:#777}'


def page_html(repo, data, at):
    e = html.escape
    order = {s: i for i, s in enumerate(('person', 'lookup', 'ticket', 'workable', 'map'))}
    rows = ''.join(
        f'<tr><td><a href="{e(r["url"])}">#{r["number"]}</a> {e(r["title"])}</td><td class="s {r["state"]}">{r["state"]}</td>'
        f'<td>{e(r["why"])}</td><td>{e(r.get("waits_on") or "")}</td><td>{e(r.get("card") or "")}{e(r.get("lookup") and " lookup " + r["lookup"] or "")}</td></tr>'
        for r in sorted(data['tickets'], key=lambda r: (order[r['state']], r['number']))
    )
    counts = ' · '.join(f'{n} {s}' for s, n in data['counts'].items())
    note = f'<p>No cards: {e(data["why_not"])}</p>' if data.get('why_not') else ''
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(repo)} tickets</title><style>{STYLE}</style></head><body>'
        f'<h1>{e(repo)} tickets</h1><p>{at} · {counts} · Session {e(data["session"] or "none")}</p>{note}'
        '<table><thead><tr><th>Ticket</th><th>State</th><th>Why</th><th>Waits on</th><th>Card</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></body></html>\n'
    )


def breach_card(breaches, repo, page):
    listed = ', '.join(f'#{b["number"]}' for b in breaches[:8])
    title = f'{repo}: {len(breaches)} ticket{"s" if len(breaches) > 1 else ""} wait on you with no card'
    context = f'For over {BREACH_MINUTES} min {listed} had no open card. Why: {breaches[0]["reason"]}.'
    return title, context, [{'label': f'{repo} tickets', 'path': str(page)}]


def once(dry_run=False, world=None, sources=None, config=None, out=OUT, now=None, env=None):
    """One pass with its files and cards. Returns (report, exit status): 1 on a breach."""
    from loop import SOURCES

    sources = json.loads(SOURCES.read_text()) if sources is None else sources
    world = world or World(out=out)
    now = time.time() if now is None else now
    config = {**keeper.DEFAULTS, **(config or keeper.keeper_config())}
    state_path = out / ('unblocker-dry-run.json' if dry_run else 'unblocker.json')
    state = keeper.load_state(state_path)
    report = {'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now)), 'dry_run': dry_run, 'repos': {}, 'unreadable': {}}
    for repo, source in sources.items():
        if 'keeper' not in source:
            continue
        try:
            report['repos'][repo] = repo_pass(repo, source, world, state.setdefault('repos', {}), now, dry_run, config, env, out / 'pages')
        except (RuntimeError, ValueError, SystemExit) as failed:
            report['unreadable'][repo] = str(failed)[-200:]
    out.mkdir(parents=True, exist_ok=True)
    pages = {}
    for repo, data in report['repos'].items():
        (out / f'{repo}.tickets.json').write_text(json.dumps({**data, 'at': report['at']}, indent=2) + '\n')
        pages[repo] = out / f'{repo}.tickets.html'
        pages[repo].write_text(page_html(repo, data, report['at']))
    breaches = breaches_of(report, state, now)
    report['breaches'] = breaches
    for repo in dict.fromkeys(b['repo'] for b in breaches if b['post']):
        new = [b for b in breaches if b['repo'] == repo and b['post']]
        if dry_run:
            print('unblocker: would post ' + json.dumps(breach_card(new, repo, pages[repo])[:2]), file=sys.stderr)
        else:
            world.post(*breach_card(new, repo, pages[repo]))
    state_path.write_text(json.dumps(state, indent=2) + '\n')
    return report, 1 if breaches else 0


def hold(path):
    """Holds one card's notify call (keeps it open through `waiting` with --resume) and writes the answer into the card file."""
    path = Path(path)
    record = json.loads(path.read_text())
    env = {k: v for k, v in os.environ.items() if not k.startswith('PANE_') or k == 'PANE_DIR'}
    env['PANE_SESSION_ID'] = record['pane']  # the Session's orchestrator tab: Pane files the card under that Session
    runpane = keeper.pane_watch.runpane_bin()

    def call(args):
        done = subprocess.run([runpane, *args, '--json'], capture_output=True, text=True, env=env, check=False)
        try:
            return json.JSONDecoder().raw_decode(done.stdout.lstrip())[0]
        except ValueError:
            return {'unavailable': (done.stderr or done.stdout).strip()[-300:]}

    def ask():
        result = call(record['args'])
        while isinstance(result, dict) and result.get('waiting') and result.get('id'):
            result = call(['notify', '--resume', str(result['id'])])
        return result

    title, choices, questions = card_dedup.questions_of(record['args'])
    result = card_dedup.once(record.get('session'), title, choices=choices, questions=questions, post=ask)
    if isinstance(result, dict) and set(result) == {'duplicate'}:
        record['duplicate'] = result['duplicate']
        path.write_text(json.dumps(record, indent=1) + '\n')
        return 0
    record['result' if isinstance(result, dict) and not result.get('unavailable') and result.get('ok') is not False else 'ended'] = result
    path.write_text(json.dumps(record, indent=1) + '\n')
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=('once', 'hold'))
    parser.add_argument('path', nargs='?')
    parser.add_argument('--dry-run', action='store_true', help='post, relabel, comment and start nothing; write the status')
    args = parser.parse_args()
    if args.command == 'hold':
        sys.exit(hold(args.path))
    found, code = once(args.dry_run)
    print(json.dumps({'at': found['at'], 'counts': {r: d['counts'] for r, d in found['repos'].items()}, 'unreadable': found['unreadable'],
                      'breaches': len(found['breaches'])}, indent=2))  # fmt: skip
    sys.exit(code)
