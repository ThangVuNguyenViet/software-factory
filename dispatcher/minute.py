"""The minute check (ADR 0046, owner 9 Dec 2026: "agree"): everything open is being worked on or is in Needs you with a working link.

Plain code, no model call, and no state of its own: each minute it reads the facts (GOD's Orca items with their links, the pages that
wait on the owner, the PRs those items link) and plans the item writes that make Orca's list match them. GOD's router extension runs the
plan from GOD's process, which holds the bot token (`dispatch minute --plan`). An item is tied to its page by the page's fixed address on
the one page server, linked on the item, so nothing is mirrored in a file:
- a page waits and no open item links its address -> an item in Needs you that links it (an item already linked to the page's task,
  by its PR or worker, takes the link instead of a second item);
- an item in Needs you whose page no longer waits (answered) -> In progress, with his words when the page server delivered them;
- an open item whose linked PRs are all merged or closed -> done;
- an In-progress item whose workers all finished, with no page and no open PR -> done.
The rest of the rule is elsewhere and runs on the same minute: a request with no live worker gets one from its draft PR
(dispatcher/requests.py, the tick), and every page is served by the one launchd page server (dispatcher/pageserver.py)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

OPEN = ('needs_you', 'in_progress')


def plan(items: list, pages: list, prs: dict, words: dict = None, tasks: dict = None) -> list:
    """items: GOD's Orca items ({number, status, title, links: [{kind, ref, state?}]}); pages: what waits on the owner ({key, url, line,
    title, refs}); prs: {'owner/repo#n': 'open'|'merged'|'closed'}; words: {page url: his words sent on it}; tasks: {open task: its
    refs} (task-links.json): an item of a task still open is not done because its workers finished. An item made for the page before
    pages were linked (by its title) takes the link too. Returns the item writes, at most one per item."""
    words, tasks = words or {}, tasks or {}
    busy = {r for rs in tasks.values() for r in rs}
    live = [i for i in items if i.get('status') in OPEN]
    ops, touched = [], set()

    def refs(i):
        return {f'{l["kind"]}:{l["ref"]}' if l.get('kind') in ('dispatch', 'pr') else l.get('ref') for l in i.get('links') or []}

    waiting = {p['url'] for p in pages}
    for p in pages:
        if any(p['url'] in refs(i) for i in live):
            continue
        mate = next((i for i in live if i['number'] not in touched and (i.get('title') == p['title'][:120]
                                                                         or set(p.get('refs') or []) & refs(i))), None)
        if mate is not None:
            touched.add(mate['number'])
            ops.append({'op': 'open', 'key': p['key'], 'item': str(mate['number']), 'title': p['title'], 'line': p['line'], 'url': p['url'],
                        'links': [p['url']]})
        else:
            ops.append({'op': 'open', 'key': p['key'], 'item': None, 'title': p['title'], 'line': p['line'], 'url': p['url'],
                        'links': [p['url'], *(p.get('refs') or [])]})
    for i in live:
        if i['number'] in touched:
            continue
        mine = refs(i)
        page_links = {r for r in mine if r and r.startswith('http')}     # an owner page's address, or a stuck task's issue
        pr_refs = [r[3:] for r in mine if r and r.startswith('pr:')]
        states = [prs.get(r) for r in pr_refs]
        if pr_refs and all(s in ('merged', 'closed') for s in states) and not page_links & waiting:
            what = ', '.join(f'PR {r} {s}' for r, s in zip(pr_refs, states))
            ops.append({'op': 'done', 'item': str(i['number']), 'note': f'{what[:300]}.'})
        elif i['status'] == 'needs_you' and page_links and not page_links & waiting:
            url = sorted(page_links)[0]
            ops.append({'op': 'close', 'item': str(i['number']), 'key': url, **({'note': words[url][:900]} if url in words else {})})
        elif (i['status'] == 'in_progress' and not page_links & waiting and not any(s == 'open' for s in states)
              and _workers(i) and all(w == 'completed' for w in _workers(i)) and not mine & busy):
            ops.append({'op': 'done', 'item': str(i['number']), 'note': 'Its workers finished, and nothing on it is open.'})
    for task, want in tasks.items():     # a task's item shows its live session and PR, a lost worker's successor too (sf#702)
        for i in live:
            missing = [r for r in want if r not in refs(i)]
            if set(want) & refs(i) and missing and str(i['number']) not in {o.get('item') for o in ops}:
                ops.append({'op': 'link', 'item': str(i['number']), 'task': task, 'links': missing})
    return ops


def _workers(item: dict) -> list:
    return [l.get('state') for l in item.get('links') or [] if l.get('kind') == 'dispatch']


# ---- the facts ---------------------------------------------------------------------------------------------------------------------

def items(orca: str = 'orca') -> list:
    done = subprocess.run([orca, 'bot', 'item', 'list', '--bot', 'GOD', '--all', '--limit', '500', '--json'], capture_output=True,
                          text=True, timeout=60)
    if done.returncode:
        raise RuntimeError(f'orca bot item list: {(done.stderr or done.stdout).strip()[:300]}')
    got = json.loads(done.stdout or '{}')
    return (got.get('result') or got).get('items') or []


def task_refs(state) -> dict:
    try:
        return json.loads((Path(state) / 'task-links.json').read_text())
    except (OSError, ValueError):
        return {}


def pages(state) -> list:
    """What waits on the owner now, each with its fixed address and the refs of its task (task-links.json, written by the tick)."""
    from . import askpage, needsyou
    links = task_refs(state)
    out = []
    for e in askpage.waiting(state)['items']:
        task = _task(state, e)
        url = needsyou.page_link(e, task) or e.get('url')     # a stuck task's line links its issue (sf#898)
        if not url:
            continue
        if e.get('sent'):     # sent on: it waits on the worker, and the item moves on with his words
            continue
        out.append({'key': e['key'], 'url': url, 'title': e.get('title') or '', 'line': needsyou.line(e), 'refs': links.get(task) or []})
    return out


def _task(state, e: dict):
    """The task a waiting entry is about: its own, the one its gate key names ('grill:<owner/repo#n>'), or its ask's."""
    from . import needsyou
    named = e['key'].split(':', 1)[-1]
    return e.get('task') or (named if '#' in named and '/' in named else None) or needsyou._task_of_ask(state, e['key'])


def sent(state) -> dict:
    """{page url: his words} for pages the owner sent on (the item that moves to In progress carries them)."""
    from . import askpage, needsyou
    out = {}
    for e in askpage.waiting(state)['items']:
        if e.get('sent'):
            url = needsyou.page_link(e, _task(state, e))
            if url:
                out[url] = f'Your answer: {e["said"]} Sent to {e["sent"]}.' if e.get('said') else f'Sent on the page; waiting on {e["sent"]}.'
    return out


def pr_states(refs, gh=None) -> dict:
    """{'owner/repo#n': 'open'|'merged'|'closed'} for the PRs the open items link, one `gh pr list` per repo."""
    from . import ledger
    gh = gh or ledger.gh
    out = {}
    for repo in sorted({r.split('#')[0] for r in refs}):
        try:
            rows = json.loads(gh('pr', 'list', '-R', repo, '--state', 'all', '--limit', '300', '--json', 'number,state') or '[]')
        except Exception:   # noqa: BLE001 -- a repo GitHub cannot answer for is left as it is this minute
            continue
        out.update({f'{repo}#{r["number"]}': r['state'].lower() for r in rows})
    return out


def run(state) -> list:
    got = items()
    refs = {l['ref'] for i in got if i.get('status') in OPEN for l in i.get('links') or [] if l.get('kind') == 'pr'}
    return plan(got, pages(state), pr_states(refs), sent(state), task_refs(state))
