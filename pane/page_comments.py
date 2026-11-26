"""Comments on a review page that reach the worker building that PR (owner, 2026-11-26, fix 7).

Pane has no page-comment or annotation feature (checked on Pane 2.4.253: `runpane agent-context --json`, its 47 bundled docs, and
`runpane browser *`, which refuses file: pages). What it has, and what this uses:

- `runpane panels open --file|--url file://...` shows the page in Pane's browser; its scripts run, and a fetch to 127.0.0.1 reaches
  a local server (checked: a POST from a file: page arrives with no Origin).
- `runpane panels submit --panel <id> --input-file - --as-file-pointer --no-expect-report --yes` types a message into an agent tab.
- `runpane todos comment T-n <text>` posts on a to-do's chat, which reaches its orchestrator.

So a page gets a Comment control on each section (`widget`) that posts {page, token, anchor, quote, text} to `serve`, a 127.0.0.1
server. The token is written into the page and into its sidecar `<page>.comments.json` ({token, pr, head, worktree, scratch, todo});
what the comment is about (PR, head, where it goes) is read from the sidecar, never from the request. Each comment is appended to
`<scratch>/page-comments.jsonl` first, then forwarded as data (anchor, quoted text, the comment) to the PR's latest live builder
tab, else to the to-do's chat. With no server the control copies the same anchored comment as text for the card's reply box; a
reply in that shape is read back by `parse` (the matt-batch decide step does).

    attach(page_path, pr=, head=, worktree=, scratch=, todo=) -> token   write the sidecar; `widget(token, page)` is the HTML
    record(page, token, anchor, quote, text) -> comment                  checked, appended to page-comments.jsonl
    forward(comment, sidecar) -> how                                    'tab <id>' | 'todo T-n' | 'kept'
    message(comment) -> str                                             what the worker reads
    parse(text) -> [comment]                                            anchored comments pasted in a reply
    serve(port)                                                         POST /comment, the server the page posts to

Python's standard library only; parses on Python 3.9.
"""

import html
import json
import os
import re
import secrets
import subprocess
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(os.environ.get('SF_PAGE_COMMENTS_PORT') or 47616)  # the hackathon's verdict server is 47615
TEXT_MAX = 2000  # `runpane todos comment` takes at most 2,000 characters
QUOTE_MAX = 300
ANCHOR = re.compile(r'^[A-Za-z][\w:.-]{0,80}$')
PASTED = re.compile(r'^\[page comment\] #(?P<anchor>[A-Za-z][\w:.-]{0,80})(?: on "(?P<quote>[^"\n]*)")?: (?P<text>.+)$', re.MULTILINE)
BUILD_STEPS = ('build',)  # the profile step whose tab builds the PR


class Refused(Exception):
    pass


def runpane_bin():
    return os.environ.get('PANE_RUNPANE_BIN') or 'runpane'


def sidecar_path(page):
    page = Path(page)
    return page.with_name(page.name + '.comments.json')


def attach(page, *, pr, head, worktree, scratch, todo=None, pane=None):
    """Write the page's sidecar and return its token (a new one each time the page is built, so an old copy cannot comment)."""
    token = secrets.token_urlsafe(18)
    data = {'token': token, 'page': str(Path(page).resolve()), 'pr': pr, 'head': head, 'worktree': str(worktree), 'scratch': str(scratch)}
    if todo:
        data['todo'] = todo
    if pane:
        data['pane'] = pane
    sidecar_path(page).write_text(json.dumps(data, indent=1))
    return token


def load_sidecar(page, token):
    path = Path(str(page)).resolve()
    if path.suffix not in ('.html', '.htm'):
        raise Refused('That is not a review page.')
    try:
        data = json.loads(sidecar_path(path).read_text())
    except (OSError, ValueError):
        raise Refused('That page takes no comments: build it again.') from None
    if not token or not secrets.compare_digest(str(token), str(data.get('token') or '')) or data.get('page') != str(path):
        raise Refused('This page is older than the one on disk: open the page again.')
    return data


def clean(value, limit):
    return ' '.join(str(value or '').split())[:limit]


def record(page, token, anchor, quote, text, now=None):
    data = load_sidecar(page, token)
    anchor, quote, text = str(anchor or ''), clean(quote, QUOTE_MAX), str(text or '').strip()
    if not ANCHOR.match(anchor):
        raise Refused('A comment needs the section it is on.')
    if not text:
        raise Refused('Write the comment first.')
    if len(text) > TEXT_MAX:
        raise Refused(f'A comment is at most {TEXT_MAX} characters.')
    comment = {'pr': data['pr'], 'head': data['head'], 'page': data['page'], 'anchor': anchor, 'quote': quote, 'text': text,
               'at': (now or datetime.now(timezone.utc)).isoformat(timespec='seconds')}  # fmt: skip
    log = Path(data['scratch']) / 'page-comments.jsonl'
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('a') as out:
        out.write(json.dumps(comment) + '\n')
    return comment, data


def message(comment):
    """What the worker reads: the comment as data first (one JSON line), then in words."""
    data = {key: comment.get(key) for key in ('pr', 'head', 'anchor', 'quote', 'text')}
    quoted = f' on "{comment["quote"]}"' if comment.get('quote') else ''
    return (
        f'Page comment from the person on PR #{comment.get("pr")} (review page at head {str(comment.get("head") or "")[:12]}), '
        f'section #{comment["anchor"]}{quoted}:\n\n{comment["text"]}\n\n'
        f'page-comment: {json.dumps(data, ensure_ascii=False)}\n'
        'Act on it in this PR, or say why not in your report. It is also in page-comments.jsonl in the scratch folder.'
    )


def runpane_json(*args, stdin=None):
    done = subprocess.run([runpane_bin(), *args, '--json'], input=stdin, capture_output=True, text=True, check=False, timeout=120)
    try:
        return json.JSONDecoder().raw_decode(done.stdout.lstrip())[0], done
    except ValueError:
        return {}, done


def builder_tab(pane):
    """The panel of the latest build step of the live profile run in this Pane, if Pane still has it."""
    runs, _ = runpane_json('profiles', 'runs')
    live = [r for r in runs.get('runs') or [] if r.get('paneId') == pane and r.get('state') not in ('ended', 'failed')]
    for run in sorted(live, key=lambda r: r.get('updatedAt') or '', reverse=True):
        for entry in reversed(run.get('history') or []):
            if entry.get('step') in BUILD_STEPS and entry.get('panelId'):
                return entry['panelId']
    return None


def forward(comment, sidecar):
    """Into the builder's tab when it is still open, else onto the to-do's chat; the log keeps it either way."""
    text = message(comment)
    panel = builder_tab(sidecar['pane']) if sidecar.get('pane') else None
    if panel:
        result, done = runpane_json(
            'panels', 'submit', '--panel', panel, '--input-file', '-', '--as-file-pointer', '--no-expect-report', '--yes', stdin=text
        )
        if done.returncode == 0 and result.get('ok') is not False:
            return f'tab {panel}'
    if sidecar.get('todo'):
        _, done = runpane_json('todos', 'comment', sidecar['todo'], text[:TEXT_MAX])
        if done.returncode == 0:
            return f'todo {sidecar["todo"]}'
    return 'kept'


def comment_and_forward(page, token, anchor, quote, text):
    comment, sidecar = record(page, token, anchor, quote, text)
    how = forward(comment, sidecar)
    where = {'kept': 'Saved with the PR; the builder reads it on its next round.'}.get(how)
    return where or ('Sent to the builder.' if how.startswith('tab') else f'Sent to {how.split()[1]}.')


def parse(text):
    """Anchored comments the person pasted into a card's reply (the copy the page offers with no server)."""
    return [
        {'anchor': m.group('anchor'), 'quote': m.group('quote') or '', 'text': m.group('text').strip()} for m in PASTED.finditer(text or '')
    ]


def pending(scratch, since=''):
    """The comments logged for this PR since `since` (an ISO time), oldest first."""
    log = Path(scratch) / 'page-comments.jsonl'
    try:
        lines = log.read_text().splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if (item.get('at') or '') >= since:
            found.append(item)
    return found


# The page's control --------------------------------------------------------------------------------------------------------------

STYLE = """
.pc-btn{font:12px system-ui,sans-serif;border:1px solid var(--line,#d1d9e0);background:transparent;color:inherit;border-radius:6px;
padding:1px 8px;margin-left:8px;cursor:pointer;vertical-align:middle}.pc-btn:hover{background:var(--code,#f6f8fa)}
.pc-box{margin:8px 0;padding:8px;border:1px solid var(--line,#d1d9e0);border-radius:6px;font:13px system-ui,sans-serif}
.pc-box textarea{width:100%;min-height:64px;font:inherit;box-sizing:border-box}.pc-box q{color:var(--muted,#59636e)}
.pc-box .pc-row{display:flex;gap:8px;align-items:center;margin-top:6px}.pc-sent{color:var(--muted,#59636e);font-size:12px}
"""

SCRIPT = r"""
(() => {
  const cfg = JSON.parse(document.getElementById('page-comments').textContent);
  const line = (a, q, t) => `[page comment] #${a}${q ? ` on "${q.replace(/"/g, "'")}"` : ''}: ${t.replace(/\s+/g, ' ')}`;
  function open(section) {
    if (section.querySelector(':scope > .pc-box')) return;
    const quote = String(getSelection() || '').trim().slice(0, 300);
    const box = document.createElement('div');
    box.className = 'pc-box';
    box.innerHTML = `<div>Comment on <b>#${section.id}</b>${quote ? ` on <q></q>` : ''}</div><textarea aria-label="Comment"></textarea>
      <div class="pc-row"><button type="button" data-do="send">Send to the builder</button><button type="button" data-do="copy">Copy for the card</button>
      <button type="button" data-do="cancel">Cancel</button><span class="pc-sent" role="status"></span></div>`;
    if (quote) box.querySelector('q').textContent = quote;
    const head = section.querySelector('h2,h3') || section.firstElementChild;
    head.after(box);
    const area = box.querySelector('textarea'), said = box.querySelector('.pc-sent');
    area.focus();
    box.addEventListener('click', async (event) => {
      const what = event.target.dataset && event.target.dataset.do;
      const text = area.value.trim();
      if (what === 'cancel') return box.remove();
      if (!text) { said.textContent = 'Write the comment first.'; return; }
      if (what === 'copy') {
        await navigator.clipboard.writeText(line(section.id, quote, text)).catch(() => {});
        said.textContent = 'Copied. Paste it into the card\u2019s reply box.';
        return;
      }
      if (what === 'send') {
        try {
          const answer = await fetch(`http://127.0.0.1:${cfg.port}/comment`, {method: 'POST', headers: {'Content-Type': 'text/plain'},
            body: JSON.stringify({page: cfg.page, token: cfg.token, anchor: section.id, quote, text})}).then((r) => r.json());
          said.textContent = answer.text;
          if (answer.ok) area.value = '';
        } catch (error) {
          await navigator.clipboard.writeText(line(section.id, quote, text)).catch(() => {});
          said.textContent = 'The comment server is not running here, so the comment was copied: paste it into the card\u2019s reply box.';
        }
      }
    });
  }
  for (const section of document.querySelectorAll('section[id], [data-comment-anchor][id]')) {
    const head = section.querySelector('h2,h3');
    if (!head) continue;
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'pc-btn'; button.textContent = 'Comment';
    button.addEventListener('click', () => open(section));
    head.append(button);
  }
})();
"""


def widget(token, page, port=PORT):
    """The Comment control: a style, the page's own token and path as data, and a script that adds a button to each section."""
    config = json.dumps({'token': token, 'page': str(Path(page).resolve()), 'port': port}).replace('</', '<\\/')
    return (
        f'<style>{STYLE}</style><script type="application/json" id="page-comments">{html.escape(config, quote=False)}</script>'
        f'<script>{SCRIPT}</script>'
    )


# The server ----------------------------------------------------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    def answer(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        # A page opened from disk has the origin `null`; the token in the page and its sidecar proves the request is the page's.
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Private-Network', 'true')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.answer(204, {})

    def do_HEAD(self):
        self.answer(200, {})

    def do_POST(self):
        if self.path != '/comment':
            return self.answer(404, {'ok': False, 'text': 'Unknown request.'})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get('Content-Length') or 0), 65536)) or b'{}')
            said = comment_and_forward(body['page'], body['token'], body.get('anchor'), body.get('quote'), body.get('text'))
            self.answer(200, {'ok': True, 'text': said})
        except Refused as why:
            self.answer(200, {'ok': False, 'text': str(why)})
        except (ValueError, KeyError, TypeError):
            self.answer(400, {'ok': False, 'text': 'That request is not from a review page.'})

    def log_message(self, *args):
        pass


def server(port=PORT):
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def running(port=PORT):
    import socket

    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(('127.0.0.1', port)) == 0


def ensure_running(port=PORT):
    """Start `serve` in the background when nothing answers on the port (it outlives the step that starts it).
    SF_PAGE_COMMENTS_SERVER=off starts none (tests)."""
    if running(port) or os.environ.get('SF_PAGE_COMMENTS_SERVER') == 'off':
        return True
    subprocess.Popen(
        ['/usr/bin/env', 'python3', str(Path(__file__).resolve()), 'serve', str(port)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return False


if __name__ == '__main__':
    import sys

    if sys.argv[1:2] == ['serve']:
        port = int(sys.argv[2]) if len(sys.argv) > 2 else PORT
        print(f'Review page comments answer on http://127.0.0.1:{port}', flush=True)
        server(port).serve_forever()
    else:
        sys.exit('usage: page_comments.py serve [port]')
