"""An ask is a one-question grill-with-ui session (owner, 6 Dec 2026: "does it invent its own template?"). One template for every page
the owner answers: grill-with-ui's page.html with its question card, the recommended choice first, "Pick this if" on the others, and
the discussion thread. The ask server (askpage.AskServer) redirects /ask/<id> to the session's grill server; the grill server runs the
session's on-send hook (`dispatch page-event <session>`) on every saved Send and the tick handles any Send left unhandled (#717), turning the
page's answer into the same answer the dispatcher always carried out. The page shows only the task the question is about: its title and
a link, never another issue's body."""
from __future__ import annotations

import html
import re
import time
from pathlib import Path
from typing import Callable, Optional

from . import reviewsession as rs

QUESTION = 'q1'


def session_dir(state, ask: dict) -> Path:
    return Path(state) / 'ask-sessions' / ask['id']


def _now() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime())


def _issue_url(task_id: Optional[str]) -> str:
    m = re.fullmatch(r'([\w.-]+/[\w.-]+)#(\d+)', task_id or '')
    return f'https://github.com/{m.group(1)}/issues/{m.group(2)}' if m else ''


def question(ask: dict, session: Path) -> dict:
    rec = int(ask.get('recommended') or 0)
    opts = []
    for i, o in enumerate(ask['options']):
        row = {'k': chr(65 + i), 'text': f'**{o["label"]}**' + (f': {o["detail"]}' if o.get('detail') and i == rec else '')}
        if i != rec and o.get('detail'):
            row['pickIf'] = o['detail']
        opts.append(row)
    body = (ask.get('context') or '').strip()
    if ask.get('visual_url'):
        body += f'\n\n[Open the picture full screen]({ask["visual_url"]})'
    about = (ask.get('about') or {}).get('title') or ask.get('title') or ask.get('task')
    refs = [f'[{ask.get("task")}: {about}]({_issue_url(ask.get("task"))})'] if _issue_url(ask.get('task')) else []
    refs += [f'[{l["label"]}]({l["url"]})' for l in ask.get('links') or [] if l.get('url') and 'issues/' not in l['url']]
    if refs:
        body += '\n\nRefs: ' + ', '.join(refs)
    rec_detail = ask['options'][rec].get('detail') if ask['options'] else ''
    return {'id': QUESTION, 'round': 1, 'title': ask['question'], 'status': 'open', 'body': body,
            'rec': {'option': chr(65 + rec), 'why': rec_detail or 'The recommended choice.'},
            'options': opts, 'deps': [], 'thread': [], 'durable': False, 'updated': False}


def create(state, ask: dict) -> Path:
    """The session for this ask (kept when it exists: its thread and answer survive a restart)."""
    session = session_dir(state, ask)
    if (session / 'state.json').exists():
        return session
    session.mkdir(parents=True, exist_ok=True)
    now = _now()
    st = {'topic': ask.get('title') or ask['question'], 'intent': '', 'doc': '', 'project': (ask.get('task') or '').split('#')[0],
          'created': now, 'agent': {'status': 'waiting', 'since': now, 'handled': 0}, 'terms': [], 'questions': [question(ask, session)]}
    picture = _picture(ask)
    if picture:                 # the picture is the page body and the question sits beside it, as on a review page
        (session / 'review').mkdir(exist_ok=True)
        (session / 'review' / 'index.html').write_text(picture)
        st['review'] = {'title': ask.get('title') or ask['question'], 'version': '1', 'at': now, 'kind': 'ask'}   # an ask has no PR: no "Comment on: the whole PR" line
    rs.write_new_state(session, st)
    (session / 'events.jsonl').touch()
    return session


def _picture(ask: dict) -> str:
    if ask.get('visual'):
        return ask['visual']
    if ask.get('visual_url'):
        u = html.escape(ask['visual_url'], quote=True)
        return (f'<!doctype html><html class="grill-base"><meta charset="utf-8"><style>html,body,iframe{{margin:0;border:0;width:100%;height:100%}}</style>'
                f'<iframe src="{u}"></iframe></html>')
    return ''


def label_of(ask: dict, action: dict) -> tuple:
    """(label, text) of an answer action: an option letter -> its label; a typed answer -> ('Text', text)."""
    if action.get('kind') == 'text' and str(action.get('text') or '').strip():
        return 'Text', str(action['text']).strip()
    i = ord(str(action.get('option') or '?')[:1].upper()) - 65
    if 0 <= i < len(ask['options']):
        return ask['options'][i]['label'], str(action.get('text') or '')
    return None, ''


def pump(state, ask: dict, on_answer: Callable[[str, str, str], dict], wait: bool = True, on_comment=None) -> Optional[bool]:
    """Handle the session's Sends past agent.handled once each: an answer calls on_answer(ask id, label, text) and is recorded on the
    page; a comment goes on the thread and to on_comment(ask, text), which sends it to the worker or GOD (owner, 8 Dec 2026). An answer after the ask was answered (a second click, or the ask answered or
    closed elsewhere) is marked handled and changes nothing. True when the ask got its answer now; None when another process is handling
    the session (wait=False, the tick)."""
    session = session_dir(state, ask)
    if not (session / 'state.json').exists():
        return False
    with rs.session_lock(session, wait) as got:
        return _pump(state, ask, session, on_answer, on_comment) if got else None


def _pump(state, ask: dict, session: Path, on_answer, on_comment=None) -> bool:
    from . import askpage
    st = rs.read_state(session)
    handled = int(st['agent'].get('handled') or 0)
    thread = session / 'thread.json'
    done = False
    for ev in rs.events(session):
        seq = int(ev.get('seq') or 0)
        if seq <= handled or ev.get('type') != 'send':
            continue
        if rs.read_state(session).get('finished') or (askpage.load(state, ask['id']) or {}).get('answered'):
            rs.patch_state(session, lambda s, seq=seq: s['agent'].__setitem__('handled', max(seq, int(s['agent'].get('handled') or 0))))
            continue
        actions = [a for a in ev.get('actions') or [] if isinstance(a, dict)]
        for a in actions:
            if a.get('type') == 'thread' and str(a.get('text') or '').strip():
                rs.thread_add(thread, 'owner', str(a['text']).strip())
                got = on_comment(ask, str(a['text']).strip()) if on_comment else {}
                if got.get('message') or got.get('error'):
                    rs.thread_add(thread, 'dispatcher', got.get('message') or f'Not sent: {got["error"]}')
        answer = next((a for a in actions if a.get('type') == 'answer' and a.get('q') == QUESTION), None)
        if answer and not done:
            label, text = label_of(ask, answer)
            got = on_answer(ask['id'], label, text) if label else {'ok': False, 'error': 'unknown choice'}
            rs.thread_add(thread, 'dispatcher', got.get('message') or ('Done.' if got.get('ok') else got.get('error') or 'That did not go through.'))
            if got.get('ok'):
                def fn(s, answer=answer):
                    q = s['questions'][0]
                    q['status'] = 'answered'
                    q['answer'] = {k: answer[k] for k in ('kind', 'option', 'text') if k in answer}
                    s['finished'] = {'at': _now(), 'ts': time.time(), 'note': got.get('message') or ''}
                rs.patch_state(session, fn)
                done = True
        thread_now = rs._state_thread(rs.thread_load(thread))

        def mark(s, seq=seq, thread_now=thread_now):
            s['questions'][0]['thread'] = thread_now
            s['agent']['handled'] = max(seq, int(s['agent'].get('handled') or 0))
        rs.patch_state(session, mark)
    return done


def url(state, ask: dict, hook: Optional[list] = None) -> str:
    """The session's page url; its grill server is started when it is not up (server.mjs reuses one already running). hook is the
    dispatcher's `page-event` command: the server runs it with the session folder on every saved Send."""
    session = create(state, ask)
    if hook:
        rs.set_hook(session, hook, {'kind': 'ask', 'ask': ask['id']})
    return rs.start_server(session)['url']


def pump_all(state, on_answer: Callable[[str, str, str], dict], on_comment=None) -> list:
    """The tick's backstop: every open ask's session handles the Sends its hook did not (a crash, a server started before #717).
    Returns the ask ids answered now."""
    from . import askpage
    out = []
    for ask in askpage.open_asks(state):
        try:
            if pump(state, ask, on_answer, wait=False, on_comment=on_comment):
                out.append(ask['id'])
        except (OSError, ValueError, KeyError) as err:     # one broken session never stops the others
            print(f'dispatch: ask page {ask["id"]}: {err}', flush=True)
    return out


def stop(state, ask: dict) -> None:
    session = session_dir(state, ask)
    rs.kill_server(session)
