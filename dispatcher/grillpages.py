"""Grill-with-ui sessions served by the one page server (ADR 0046; owner, 9 Dec 2026: "okay agree yes"). A session's page is
grill-with-ui's own page.html, served at http://localhost:8765/w/<owner>/<repo>/<n>/ for its task: no server per session.

A Send is saved in the session's events.jsonl (grill-with-ui's format, so `server.mjs pending` and the agent's own tools read it as
before) and delivered at once: the owner's answers go IN the Orca message to the session's agent (orca.json), else to Factory. A
session the dispatcher owns (on-send.json: review pages, one-question pages) runs its handler instead, as grill-with-ui does.
forwarded.json records the last Send delivered; the page server's minute loop delivers any Send saved but not delivered (Orca down,
the agent's chat gone). The Needs-you item follows from the facts: a Send past agent.handled makes the waiting list say it was sent,
with his words, and GOD's router moves the item to In progress (only a bot's own chat may write its items)."""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

SKILL = Path(os.environ.get('GRILL_WITH_UI') or Path.home() / '.agents' / 'skills' / 'grill-with-ui')
GRILL_HOME = Path(os.environ.get('GRILL_HOME') or Path.home() / '.grill-with-ui')
FALLBACK = os.environ.get('FACTORY_BOT') or 'bot:Factory'
THEMES = ('system', 'light', 'dark')
SEND_TIMEOUT = 30     # seconds an Orca send may take; past it, it was refused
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
  const WHERE = { worker: 'reached the worker', handler: 'was carried out', 'the issue': 'is on the issue, and the worker on this task answers it first', Factory: 'went to Factory, since no worker runs now' };
  const say = (text) => { if (!document.body) return; let el = document.getElementById('keeper-said');
    if (!el) { el = document.createElement('div'); el.id = 'keeper-said';
      el.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:9999;max-width:420px;padding:10px 14px;border-radius:8px;font:14px system-ui;background:#1d3b5a;color:#fff;box-shadow:0 2px 8px #0004';
      document.body.appendChild(el); }
    el.textContent = text; };
  const flush = async () => { const q = queue(); if (!q.length) return; const left = []; let refused = 0;
    for (const s of q) { try { const r = await real(s.url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: s.body }); if (r.status >= 500) left.push(s); else if (!r.ok) refused = r.status; } catch (e) { left.push(s); } }
    if (refused) say('A Send saved in this tab was refused by the page server (' + refused + '); type it again.');
    keep(left); };
  setInterval(flush, 5000); flush();
  const check = async () => { const q = queue();
    if (q.length) { say('Saved in this tab: ' + q.length + ' Send(s) go out when the page server answers.'); return; }
    try { const r = await real(location.pathname.replace(/\/?$/, '/') + 'state', { cache: 'no-store' }); if (!r.ok) return;
      const st = await r.json(); const d = st.delivered || { seq: 0 };
      if (st.saved > d.seq) say('Your Send ' + st.saved + ' is saved; it goes out within a minute.');
      else if (d.seq) say('Your Send ' + d.seq + ' ' + (WHERE[d.to] || ('went to ' + d.to)) + '.'); } catch (e) {} };
  setInterval(check, 5000); setTimeout(check, 1500);
})();
</script>'''


SSH = ['ssh', '-o', 'ConnectTimeout=8', '-o', 'BatchMode=yes', '-o', 'ControlMaster=auto',
       '-o', 'ControlPath=~/.ssh/cm-factory-%r@%h:%p', '-o', 'ControlPersist=600']
SENDS = Path(os.environ.get('GOD_HOME') or Path.home() / '.orca' / 'bots' / 'god') / 'page-sends.json'
MIRROR = SENDS.parent / 'page-mirror'
JOBS = None
PULLED = {}         # copy folder -> when its last pull was queued (one at a time, at most every 10 seconds)
PENDING = {}        # copy folder -> writes not pushed yet: a pull waits for them, so it never undoes a Send


def _jobs():
    """One background thread does every ssh, in order: a Send's writes reach the session before the next pull reads it back."""
    global JOBS
    if JOBS is None:
        import queue
        import threading
        JOBS = queue.Queue()

        def work():
            while True:
                job = JOBS.get()
                try:
                    job()
                except Exception:   # noqa: BLE001 -- a machine that does not answer is tried again on the next pull
                    pass
        threading.Thread(target=work, daemon=True).start()
    return JOBS


class Session:
    """A grill-with-ui session folder on this Mac (machine 'local') or on another machine. Another machine's session is read from its copy
    on the Mac, which a background thread pulls over ssh, and written there first then pushed: no request waits on ssh (owner, 9 Dec
    2026: requests died in subprocess.TimeoutExpired from ssh to my-pc)."""

    def __init__(self, path, machine: str = 'local', key: str = ''):
        self.path, self.machine, self.key = str(path), machine or 'local', key
        self.name = Path(self.path).name
        self.copy = Path(self.path) if self.local else MIRROR / self.machine / self.path.lstrip('/')

    @property
    def local(self) -> bool:
        return self.machine == 'local'

    def __str__(self) -> str:
        return self.path

    def pull(self) -> None:
        """Queue a fresh copy of the remote session (the page server's minute loop and every read of a stale copy)."""
        if self.local or time.time() - PULLED.get(self.copy, 0) < 10:
            return
        PULLED[self.copy] = time.time()

        def job():
            if PENDING.get(self.copy):
                return
            got = subprocess.run([*SSH, self.machine, 'tar', '-C', self.path, '-cf', '-', '.'], capture_output=True, timeout=60)
            if got.returncode == 0:
                self.copy.mkdir(parents=True, exist_ok=True)
                subprocess.run(['tar', '-C', str(self.copy), '-xf', '-'], input=got.stdout, capture_output=True, timeout=60)
        _jobs().put(job)

    def read(self, name: str) -> Optional[bytes]:
        self.pull()
        try:
            return (self.copy / name).read_bytes()
        except OSError:
            return None

    def exists(self, name: str) -> bool:
        self.pull()
        return (self.copy / name).is_file()

    def append(self, name: str, text: str) -> None:
        with open(self.copy / name, 'a') as f:
            f.write(text)
        self._push(['cat', '>>', f'{self.path}/{name}'], text)

    def write(self, name: str, text: str) -> None:
        (self.copy / name).write_text(text)
        self._push(['cat', '>', f'{self.path}/{name}'], text)

    def _push(self, cmd: list, text: str) -> None:
        if self.local:
            return
        PENDING[self.copy] = PENDING.get(self.copy, 0) + 1

        def job():
            try:
                subprocess.run([*SSH, self.machine, *cmd], input=text.encode(), timeout=30)
            finally:
                PENDING[self.copy] -= 1
        _jobs().put(job)


def _load(session: Session, name: str):
    raw = session.read(name)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


_RECORD_LOCK = threading.Lock()


def record(key: str, rec: Optional[dict] = None) -> dict:
    with _RECORD_LOCK:
        return _record(key, rec)


def _record(key: str, rec: Optional[dict]) -> dict:
    """GOD's view of each page's last Send ({key: {seq, to, said, at, handled}}): the waiting list reads it, so an item clears on a
    page whose session is on another machine too."""
    try:
        data = json.loads(SENDS.read_text())
    except (OSError, ValueError):
        data = {}
    if rec is not None:
        data[key] = {**data.get(key, {}), **rec}
        SENDS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SENDS.with_suffix(f'.{os.getpid()}.{threading.get_ident()}.tmp')     # a delivery and a page's poll write it at once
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
    sent = _load(session, 'forwarded.json')
    if sent and sent.get('seq'):    # where his last Send went, said on the page (KEEPER)
        st['delivered'] = {'seq': sent['seq'], 'to': sent.get('to')}
    st['saved'] = last_seq(session)     # above delivered: a Send saved here that has not gone out yet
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


def save_send(session: Session, actions: list, send_id: str = '') -> int:
    with locked(session, what='save'):
        return _save_send(session, actions, send_id)


def _save_send(session: Session, actions: list, send_id: str) -> int:
    old = next((e for e in events(session) if send_id and e.get('type') == 'send' and e.get('id') == send_id), None)     # a retry
    seq = int(old.get('seq') or 0) if old else last_seq(session) + 1   # keeps its seq (9 Dec 2026: one #1179 Send was saved 7 times)
    line = json.dumps({'type': 'send', 'seq': seq, 'at': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()), 'session': str(session),
                       **({'id': send_id} if send_id else {}), 'actions': actions})
    if not old: session.append('events.jsonl', line + '\n')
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


def deliver(session: Session, task: str = '', orca: str = 'orca', wait: bool = True) -> Optional[dict]:
    """Every saved Send past the last delivered one, in one message: to the session's handler, else its agent, else Factory. One delivery
    of a session at a time (a Send's own request and the minute loop on another thread both deliver): a Send goes out once."""
    with locked(session, wait) as got:
        return _deliver(session, task, orca) if got else None


@contextlib.contextmanager
def locked(session: Session, wait: bool = True, what: str = 'deliver'):
    """One of the session's locks: 'save' (two Sends never get one seq) or 'deliver' (a Send goes out once; held for a whole handler, so
    a Send is saved while another is carried out). Yields False when `wait` is off and another thread or process holds it."""
    import fcntl
    import hashlib
    locks = SENDS.parent / 'page-locks'
    locks.mkdir(parents=True, exist_ok=True)
    with open(locks / (hashlib.sha1(str(session.copy).encode()).hexdigest()[:16] + f'.{what}.lock'), 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True


def _deliver(session: Session, task: str, orca: str) -> Optional[dict]:
    sends = [e for e in events(session) if e.get('type') == 'send' and int(e.get('seq') or 0) > delivered(session)]
    if not sends:
        return None
    seq = int(sends[-1]['seq'])
    argv = hook(session)
    if argv:    # the dispatcher's own page (review, question): its handler runs in this request, so the click is carried out when the
        # page hears back (owner, 9 Dec 2026); this server's own dispatcher runs it, whichever checkout recorded the hook
        argv = [sys.executable, str(Path(__file__).resolve().parent.parent / 'bin' / 'dispatch'), *argv[argv.index('--state'):]] \
            if '--state' in argv else argv
        try:
            ok = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=600,
                                env={**os.environ, 'GRILL_SESSION': str(session)}).returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        if not ok:      # not marked delivered: the minute loop runs the handler again; it acts on each seq once (agent.handled)
            return {'seq': seq, 'to': 'handler-failed'}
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
            try:
                return subprocess.run([orca, 'orchestration', 'send', '--to', to_addr, '--type', 'handoff', '--subject', subject, '--body',
                                       body, *extra], capture_output=True, text=True, timeout=SEND_TIMEOUT).returncode == 0
            except (subprocess.TimeoutExpired, OSError):
                return False        # a hung Orca refused it: his words go on the issue (rule 2)
        to = None
        if address and send(address, [*env, '--from', FALLBACK]):
            to = 'worker'
        elif task and on_issue(task, body):     # no live agent: the issue, which the next worker answers first (owner, 9 Dec 2026)
            to, address = 'the issue', task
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


def on_issue(task: str, body: str) -> bool:
    from .askpage import NEXT_WORKER_FIRST
    repo, _, number = task.partition('#')
    return subprocess.run(['gh', 'issue', 'comment', number, '-R', repo, '--body', f'{NEXT_WORKER_FIRST}\n\n{body}'],
                          capture_output=True, text=True, timeout=60).returncode == 0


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
