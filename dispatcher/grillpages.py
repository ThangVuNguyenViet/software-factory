"""Grill-with-ui sessions served by the one page server (ADR 0046; owner, 9 Dec 2026: "okay agree yes"). A session's page is
grill-with-ui's own page.html, served at http://localhost:8765/w/<owner>/<repo>/<n>/ for its task: no server per session.

A Send is saved in the session's events.jsonl (grill-with-ui's format, so `server.mjs pending` and the agent's own tools read it as
before) and delivered at once: the owner's answers go IN the Orca message to the session's agent (orca.json), else to Factory. A
session the dispatcher owns (on-send.json: review pages, one-question pages) runs its handler instead, as grill-with-ui does.
forwarded.json records the last Send delivered; the page server's minute loop delivers any Send saved but not delivered (Orca down,
the agent's chat gone). The Needs-you item follows from the facts: a Send past agent.handled makes the waiting list say it was sent,
with his words, and GOD's router moves the item to In progress (only a bot's own chat may write its items)."""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Optional

SKILL = Path(os.environ.get('GRILL_WITH_UI') or Path.home() / '.agents' / 'skills' / 'grill-with-ui')
GRILL_HOME = Path(os.environ.get('GRILL_HOME') or Path.home() / '.grill-with-ui')
FALLBACK = os.environ.get('FACTORY_BOT') or 'bot:Factory'
THEMES = ('system', 'light', 'dark')
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.mjs': 'text/javascript',
         '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
         '.webp': 'image/webp', '.gif': 'image/gif', '.webm': 'video/webm', '.mp4': 'video/mp4', '.txt': 'text/plain'}
SANDBOX = {'content-security-policy': 'sandbox allow-scripts'}

# Kept on the page: what he typed survives a reload or a dead server, and a Send that did not reach the server is sent again when it
# answers (owner, 9 Dec 2026).
KEEPER = r'''<script>
(() => {
  const key = 'grill-keep:' + location.pathname;
  const save = () => { const v = {}; document.querySelectorAll('textarea[id], input[type=text][id]').forEach((el) => { if (el.value) v[el.id] = el.value; });
    try { localStorage.setItem(key + ':fields', JSON.stringify(v)); } catch (e) {} };
  document.addEventListener('input', save, true);
  const restore = () => { try { const v = JSON.parse(localStorage.getItem(key + ':fields') || '{}');
    for (const [id, text] of Object.entries(v)) { const el = document.getElementById(id); if (el && !el.value) el.value = text; } } catch (e) {} };
  setTimeout(restore, 600);
  const queue = () => { try { return JSON.parse(localStorage.getItem(key + ':outbox') || '[]'); } catch (e) { return []; } };
  const keep = (q) => { try { localStorage.setItem(key + ':outbox', JSON.stringify(q)); } catch (e) {} };
  const real = window.fetch.bind(window);
  window.fetch = async (url, opts) => {
    const isSend = String(url).split('?')[0].endsWith('/send') && opts && opts.method === 'POST';
    try { const r = await real(url, opts); if (isSend && r.ok) { try { localStorage.removeItem(key + ':fields'); } catch (e) {} } return r; }
    catch (err) {
      if (!isSend) throw err;
      keep(queue().concat([{ url: String(url), body: opts.body }]));
      return new Response(JSON.stringify({ ok: true, seq: 0, queued: true }), { headers: { 'content-type': 'application/json' } });
    }
  };
  const flush = async () => { const q = queue(); if (!q.length) return; const left = [];
    for (const s of q) { try { const r = await real(s.url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: s.body }); if (!r.ok) left.push(s); } catch (e) { left.push(s); } }
    keep(left); };
  setInterval(flush, 5000); flush();
})();
</script>'''


SSH = ['ssh', '-o', 'ConnectTimeout=8', '-o', 'BatchMode=yes', '-o', 'ControlMaster=auto',
       '-o', 'ControlPath=~/.ssh/cm-factory-%r@%h:%p', '-o', 'ControlPersist=600']
SENDS = Path(os.environ.get('GOD_HOME') or Path.home() / '.orca' / 'bots' / 'god') / 'page-sends.json'


class Session:
    """A grill-with-ui session folder on this Mac (machine 'local') or on another machine, read and written over ssh."""

    def __init__(self, path, machine: str = 'local', key: str = ''):
        self.path, self.machine, self.key = str(path), machine or 'local', key
        self.name = Path(self.path).name

    @property
    def local(self) -> bool:
        return self.machine == 'local'

    def __str__(self) -> str:
        return self.path

    def read(self, name: str) -> Optional[bytes]:
        if self.local:
            try:
                return (Path(self.path) / name).read_bytes()
            except OSError:
                return None
        done = subprocess.run([*SSH, self.machine, 'cat', f'{self.path}/{name}'], capture_output=True, timeout=20)
        return done.stdout if done.returncode == 0 else None

    def exists(self, name: str) -> bool:
        if self.local:
            return (Path(self.path) / name).is_file()
        return subprocess.run([*SSH, self.machine, 'test', '-f', f'{self.path}/{name}'], capture_output=True, timeout=20).returncode == 0

    def append(self, name: str, text: str) -> None:
        if self.local:
            with open(Path(self.path) / name, 'a') as f:
                f.write(text)
            return
        subprocess.run([*SSH, self.machine, 'cat', '>>', f'{self.path}/{name}'], input=text.encode(), check=True, timeout=20)

    def write(self, name: str, text: str) -> None:
        if self.local:
            (Path(self.path) / name).write_text(text)
            return
        subprocess.run([*SSH, self.machine, 'cat', '>', f'{self.path}/{name}'], input=text.encode(), check=True, timeout=20)


def _load(session: Session, name: str):
    raw = session.read(name)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def record(key: str, rec: Optional[dict] = None) -> dict:
    """GOD's view of each page's last Send ({key: {seq, to, said, at, handled}}): the waiting list reads it, so an item clears on a
    page whose session is on another machine too."""
    try:
        data = json.loads(SENDS.read_text())
    except (OSError, ValueError):
        data = {}
    if rec is not None:
        data[key] = {**data.get(key, {}), **rec}
        SENDS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SENDS.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, indent=1) + '\n')
        tmp.replace(SENDS)
    return data.get(key, {}) if key else data


REVIEW_BRIDGE = ('<script>(function(){var up=function(a){parent.postMessage({grillAnchor:a},"*")};'
                 'window.addEventListener("message",function(e){var d=e.data;if(d&&d.ndNode&&e.source!==window)up("graph "+(Number(d.ndGraph)+1)+" node "+d.ndNode)});'
                 'document.addEventListener("click",function(e){var h=e.target.closest&&e.target.closest(".nd-hunk-head,.nd-hunk");if(!h)return;'
                 'var head=h.classList.contains("nd-hunk")?h.previousElementSibling:h;if(head)up("hunk "+head.textContent.trim().slice(0,120))},true)})()</script>')
REVIEW_FILL = '<style data-grill-fill>html,body{min-height:100%}html{background:inherit}body{box-sizing:border-box;padding:18px 24px}</style>'


def review_bridge(html: str) -> str:
    """grill-with-ui's injectReviewBridge: a hunk or graph-node click in the review reaches the page as a "comment on" anchor."""
    html = html.replace('</head>', REVIEW_FILL + '</head>', 1) if '</head>' in html else REVIEW_FILL + html
    return html.replace('</body>', REVIEW_BRIDGE + '</body>', 1) if '</body>' in html else html + REVIEW_BRIDGE


def theme() -> str:
    try:
        t = json.loads((GRILL_HOME / 'ui.json').read_text()).get('theme')
        return t if t in THEMES else 'system'
    except (OSError, ValueError):
        return 'system'


def page(prefix: str) -> bytes:
    html = (SKILL / 'page.html').read_text().replace('__GRILL_THEME__', theme()).replace('/*__GRILL_CSS__*/', (SKILL / 'grill.css').read_text())
    html = html.replace('withToken("/', f'withToken("{prefix}/').replace('withToken(`/', f'withToken(`{prefix}/')
    return html.replace('</head>', KEEPER + '</head>', 1).encode()


def events(session: Session) -> list:
    out = []
    for line in (session.read('events.jsonl') or b'').decode('utf-8', 'replace').splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def last_seq(session: Path) -> int:
    return max((int(e.get('seq') or 0) for e in events(session)), default=0)


def state(session: Session) -> Optional[bytes]:
    st = _load(session, 'state.json')
    if st is None:
        return None
    if session.key:
        handled = int((st.get('agent') or {}).get('handled') or 0)
        if record(session.key).get('handled') != handled and record(session.key):
            record(session.key, {'handled': handled})
    agent = _load(session, 'orca.json')
    if agent and agent.get('terminal'):
        st['canOpenAgent'] = True
        st['opener'] = {'terminal': agent['terminal'], 'cwd': agent.get('cwd') or '', 'host': os.uname().nodename,
                        'environment': agent.get('environment') or ('' if session.local else session.machine)}
    if hook(session):
        st['handler'] = True
    return json.dumps(st).encode()


def listener(session: Session) -> dict:
    """The page server delivers every Send itself, so the page is always heard."""
    return {'listening': True, 'via': 'pageserver', 'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'session': str(session)}


def hook(session: Session) -> Optional[list]:
    if not session.local:
        return None     # a handler is the dispatcher's own (review and question pages), always on this Mac
    argv = (_load(session, 'on-send.json') or {}).get('argv')
    return argv if isinstance(argv, list) and argv and all(isinstance(a, str) and a for a in argv) else None


def file(session: Session, rel: str) -> Optional[tuple]:
    """(name, bytes) of the session's today view, visual or built review (review/...), never outside them."""
    if rel in ('today', 'visual'):
        name = f'{rel}.html'
    elif rel == 'review' or rel.startswith('review/'):
        sub = rel[len('review/'):] or 'index.html'
        if '..' in sub.split('/') or sub.startswith('/'):
            return None
        name = f'review/{sub}'
    else:
        return None
    body = session.read(name)
    if body is not None and name == 'review/index.html':
        body = review_bridge(body.decode('utf-8', 'replace')).encode()
    return (name, body) if body is not None else None


def save_send(session: Session, actions: list) -> int:
    seq = last_seq(session) + 1
    line = json.dumps({'type': 'send', 'seq': seq, 'at': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()), 'session': str(session),
                       'actions': actions})
    session.append('events.jsonl', line + '\n')
    return seq


def words(session: Session, actions: list) -> str:
    """His Send in plain lines, each against its question: what goes in the Orca message."""
    qs = {q.get('id'): q for q in ((_load(session, 'state.json') or {}).get('questions') or [])}
    out = []
    for a in actions:
        q = qs.get(a.get('q')) or {}
        about = f'{a.get("q")} ({(q.get("title") or q.get("question") or "")[:80]})' if a.get('q') else 'the page'
        kind = a.get('type')
        if kind == 'answer':
            what = a.get('text') or ', '.join(a.get('options') or []) or a.get('option') or a.get('kind')
            out.append(f'- {about}: answered {what}' + (' (the recommendation)' if a.get('kind') == 'accept' else ''))
        elif kind == 'thread':
            out.append(f'- {about}: "{a.get("text")}"')
        elif kind in ('reopen', 'defer', 'explore'):
            out.append(f'- {about}: {kind}')
        elif kind == 'visual-feedback':
            out.append(f'- the visual: "{a.get("text")}"')
        elif kind in ('visualize', 'finish', 'decision'):
            out.append(f'- {kind}' + (f': {a.get("choice") or a.get("text")}' if a.get('choice') or a.get('text') else ''))
        else:
            out.append(f'- {about}: {json.dumps(a)[:300]}')
    return '\n'.join(out)


def delivered(session: Session) -> int:
    return int((_load(session, 'forwarded.json') or {}).get('seq') or 0)


def deliver(session: Session, task: str = '', orca: str = 'orca') -> Optional[dict]:
    """Every saved Send past the last delivered one, in one message: to the session's handler, else its agent, else Factory."""
    sends = [e for e in events(session) if e.get('type') == 'send' and int(e.get('seq') or 0) > delivered(session)]
    if not sends:
        return None
    seq = int(sends[-1]['seq'])
    argv = hook(session)
    if argv:    # the dispatcher's own page (review, question): its handler runs detached; the tick's backstop takes what it misses
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         env={**os.environ, 'GRILL_SESSION': str(session)})
        to, address = 'handler', argv[0]
    else:
        st = _load(session, 'state.json') or {}
        agent = _load(session, 'orca.json') or {}
        address = f'orca_session_id:{agent["agentSession"]}' if agent.get('agentSession') else agent.get('terminal')
        lines = '\n\n'.join(f'Send {e["seq"]}:\n{words(session, e.get("actions") or [])}' for e in sends)
        body = (f'The owner answered on the grill page "{st.get("topic") or session.name}"{f" for {task}" if task else ""}:\n\n{lines}\n\n'
                f'Act on it, then update the page as usual (`node {SKILL / "server.mjs"} patch --session {session}` with agent.handled '
                f'= {seq}).')
        if task:
            body += f' The page: http://localhost:8765/w/{task.replace("#", "/")}/'
        subject = f'Owner Send {seq}: {(st.get("topic") or "a grill page")}'[:140]
        where = agent.get('environment') or ('' if session.local else session.machine)
        env = ['--environment', where] if where else []

        def send(to_addr, extra):
            return subprocess.run([orca, 'orchestration', 'send', '--to', to_addr, '--type', 'handoff', '--subject', subject, '--body', body,
                                   *extra], capture_output=True, text=True, timeout=30).returncode == 0
        to = None
        if address and send(address, [*env, '--from', FALLBACK]):
            to = 'worker'
        elif send(FALLBACK, []):
            to, address = 'Factory', FALLBACK
    if not to:
        return None
    rec = {'seq': seq, 'to': to, 'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'address': address, 'by': 'pageserver'}
    session.write('forwarded.json', json.dumps(rec) + '\n')
    if session.key:
        said = '; '.join(words(session, e.get('actions') or []).replace('\n- ', '; ').lstrip('- ') for e in sends)
        record(session.key, {'seq': seq, 'to': 'the worker' if to == 'worker' else to, 'said': said[:600], 'at': time.time()})
    return rec


def set_theme(t: str) -> bool:
    if t not in THEMES:
        return False
    GRILL_HOME.mkdir(parents=True, exist_ok=True)
    (GRILL_HOME / 'ui.json').write_text(json.dumps({'theme': t}))
    return True


def open_agent(session: Session, orca: str = 'orca') -> dict:
    agent = _load(session, 'orca.json') or {}
    if not agent.get('terminal'):
        return {'ok': False, 'error': 'This session has no Orca terminal on record.'}
    where = agent.get('environment') or ('' if session.local else session.machine)
    env = ['--environment', where] if where else []
    for args in (['terminal', 'switch', '--terminal', agent['terminal']], *([['worktree', 'activate', '--worktree', f'path:{agent["cwd"]}']]
                                                                          if agent.get('cwd') else [])):
        done = subprocess.run([orca, *args, *env], capture_output=True, text=True, timeout=15)
        if done.returncode == 0 and not any(w in done.stdout.lower() for w in ('superseded', 'navigation was skipped')):
            subprocess.run(['open', '-a', 'Orca'], capture_output=True)
            return {'ok': True}
    return {'ok': False, 'error': "Orca could not open the agent's chat or terminal."}
