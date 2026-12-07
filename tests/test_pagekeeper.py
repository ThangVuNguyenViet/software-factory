"""#700 (sf#691 ticket 1, ADR 0030): each fast tick the page keeper probes every grill and session page on the waiting list from the Mac,
serves a dead one again on the same port and reopens a dropped tunnel to brother-vm.

The pages are real HTTP servers on this machine, the probes are real HTTP requests, and the commands the keeper runs (`ssh`, `node`) are
fake programs on PATH. A page "answers" while its flag file exists; the fake `node ... serve --port P`, `ssh ... -L P:localhost:P` and
`ssh ... serve --port P` create that flag, standing in for a page server that came back and a tunnel that forwards again."""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatcher import askpage, pagekeeper  # noqa: E402

# Records every call; `-O check` answers 0 only while the page's tunnel flag exists; `-L P:localhost:P` (the tunnel) and a remote
# `serve --port P` raise page P; node `serve --port P` raises page P.
FAKE = r'''#!/usr/bin/env python3
import json, os, re, sys
flags = os.environ['KEEPER_FLAGS']
name = os.path.basename(sys.argv[0])
with open(os.path.join(flags, 'calls.jsonl'), 'a') as f:
    f.write(json.dumps([name] + sys.argv[1:]) + '\n')
line = ' '.join(sys.argv[1:])
if name == 'ssh' and '-O' in sys.argv:
    sys.exit(0 if os.path.exists(os.path.join(flags, 'tunnel')) else 255)
for port in re.findall(r'-L (\d+):localhost:\d+', line) + re.findall(r'serve .*--port (\d+)', line):
    open(os.path.join(flags, f'up-{port}'), 'w').close()
if 'serve' in line:
    print(json.dumps({'type': 'ready', 'url': 'http://127.0.0.1/'}))
'''


class Page:
    """A grill page server: /listener answers with its session while flags/up-<port> exists (it is serving and reachable)."""

    def __init__(self, flags: Path, session: str, up: bool):
        page = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith('/listener') and (flags / f'up-{page.port}').exists():
                    body = json.dumps({'listening': True, 'session': page.session}).encode()
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(502)
                    self.end_headers()

            def log_message(self, *a):
                pass

        self.session = session
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_address[1]
        self.url = f'http://localhost:{self.port}/'
        if up:
            (flags / f'up-{self.port}').touch()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Keeper(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='pk', dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.flags = self.root / 'flags'
        self.flags.mkdir()
        self.state = self.root / 'state'
        self.state.mkdir()
        bin_ = self.root / 'bin'
        bin_.mkdir()
        for name in ('ssh', 'node'):
            (bin_ / name).write_text(FAKE)
            (bin_ / name).chmod(0o755)
        env = {'PATH': f'{bin_}:{os.environ["PATH"]}', 'KEEPER_FLAGS': str(self.flags), 'DISPATCH_NODE': str(bin_ / 'node'),
               'GRILL_WITH_UI': str(self.root / 'grill-with-ui'), 'DISPATCH_TUNNEL_DIR': str(self.root / 'tunnels')}
        for k, v in env.items():
            self.addCleanup(os.environ.__setitem__, k, os.environ[k]) if k in os.environ else self.addCleanup(os.environ.pop, k, None)
            os.environ[k] = v

    def page(self, session, up):
        p = Page(self.flags, session, up)
        self.addCleanup(p.close)
        return p

    def calls(self):
        f = self.flags / 'calls.jsonl'
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def grill(self, number, page, machine, since=0):
        return {'key': f'grill:o/r#{number}', 'task': f'o/r#{number}', 'title': f'Task {number}', 'url': page.url, 'what': 'the design session',
                'session': page.session, 'machine': machine, 'since': since}

    def test_up_page_is_left_alone_dead_server_is_served_again_dropped_tunnel_is_reopened(self):
        up = self.page('/s/a', up=True)
        mac = self.page('/s/b', up=False)          # a Mac page whose worker ended: its server is gone
        vm = self.page('/s/c', up=False)           # a VM page whose server runs but whose tunnel dropped
        sock_dir = self.root / 'tunnels'
        sock_dir.mkdir()
        from types import SimpleNamespace
        from dispatcher import focus
        focus._socket(self.state, SimpleNamespace(repo='o/r', number=3)).write_text('')     # ssh died and left its control socket
        waiting = [self.grill(1, up, 'local'), self.grill(2, mac, 'local'), self.grill(3, vm, 'brother-vm')]

        done = pagekeeper.keep(self.state, None, waiting, {'o/r#1', 'o/r#2', 'o/r#3'})

        self.assertEqual(sorted((r['key'], r['did'], r['up']) for r in done), [('grill:o/r#2', 'serve', True), ('grill:o/r#3', 'tunnel', True)])
        serves = [c for c in self.calls() if c[0] == 'node']
        self.assertEqual(len(serves), 1)
        self.assertEqual(serves[0][1:], [str(self.root / 'grill-with-ui' / 'server.mjs'), 'serve', '--session', '/s/b', '--port', str(mac.port), '--detach'])
        ssh = [c for c in self.calls() if c[0] == 'ssh']
        self.assertIn('-O', ssh[0])                                     # the stale socket was checked, then cleared and the tunnel opened
        self.assertIn(f'{vm.port}:localhost:{vm.port}', ssh[1])
        self.assertEqual(ssh[1][-1], 'brother-vm')
        self.assertFalse(any('serve' in ' '.join(c) for c in ssh))      # its server was up: nothing is served again on the VM

    def test_a_vm_page_whose_server_died_is_served_again_on_the_vm_outside_any_terminal(self):
        vm = self.page('/s/d', up=False)
        (self.flags / 'tunnel').touch()                 # the tunnel holds; the server behind it is gone
        from types import SimpleNamespace
        from dispatcher import focus
        sock = focus._socket(self.state, SimpleNamespace(repo='o/r', number=4))
        sock.parent.mkdir(parents=True, exist_ok=True)
        sock.write_text('')

        done = pagekeeper.keep(self.state, None, [self.grill(4, vm, 'brother-vm')], {'o/r#4'})

        self.assertEqual([(r['did'], r['up']) for r in done], [('serve', True)])
        remote = [c for c in self.calls() if c[0] == 'ssh' and 'serve' in ' '.join(c)]
        self.assertEqual(len(remote), 1)
        self.assertEqual(remote[0][-2], 'brother-vm')
        self.assertTrue(remote[0][-1].startswith('setsid '))
        self.assertIn(f'--session /s/d --port {vm.port} --detach', remote[0][-1])
        self.assertEqual([c for c in self.calls() if c[0] == 'node'], [])

    def test_a_closed_tasks_page_is_skipped(self):
        dead = self.page('/s/e', up=False)
        self.assertEqual(pagekeeper.keep(self.state, None, [self.grill(5, dead, 'local')], {'o/r#1'}), [])
        self.assertEqual(self.calls(), [])

    def test_a_port_answering_for_another_session_is_not_taken_over(self):
        other = self.page('/s/someone-else', up=True)
        item = {**self.grill(6, other, 'local'), 'session': '/s/f'}
        done = pagekeeper.keep(self.state, None, [item], {'o/r#6'})
        self.assertEqual([r['did'] for r in done], ['wrong-page'])
        self.assertEqual(self.calls(), [])

    def test_a_session_page_registered_by_a_session_is_kept_too(self):
        folder = self.root / 'session-g'
        folder.mkdir()
        (folder / 'state.json').write_text('{"questions": []}')
        dead = self.page(str(folder), up=False)
        askpage.add_page(self.state, 'audit', 'Rule audit', 'your answers', dead.url, str(folder), now=1.0)   # listed a while ago
        done = pagekeeper.keep(self.state, None, [], set())
        self.assertEqual([(r['key'], r['did'], r['up']) for r in done], [('audit', 'serve', True)])

    def test_a_page_first_listed_this_minute_gets_its_first_minute(self):
        import time
        dead = self.page('/s/h', up=False)
        self.assertEqual(pagekeeper.keep(self.state, None, [self.grill(8, dead, 'local', since=time.time())], {'o/r#8'}), [])
        self.assertEqual(self.calls(), [])


if __name__ == '__main__':
    unittest.main()
