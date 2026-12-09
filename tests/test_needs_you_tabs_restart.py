"""needs-you-tabs restarts the one page server only when the server itself is down, never because one of its pages fails: a restart
cut every other page off ("Server gone") and was launchd's -15 exits (item 478, 10 Dec 2026)."""
import importlib.machinery
import importlib.util
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load_tabs():
    loader = importlib.machinery.SourceFileLoader('needs_you_tabs', str(ROOT / 'bin' / 'needs-you-tabs'))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class Pages(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(500 if self.path.startswith('/broken') else 404)
        self.end_headers()

    def log_message(self, *a):
        pass


class Restart(unittest.TestCase):
    def setUp(self):
        self.tabs = load_tabs()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tabs.LOG = Path(tmp.name) / 'log.jsonl'
        self.tabs.time = mock.Mock(sleep=lambda s: None, strftime=lambda *a: 'now')
        self.ran = []
        self.tabs.run = lambda cmd, timeout=20: self.ran.append(cmd) or ''

    def test_a_broken_page_on_a_live_server_does_not_restart_it(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Pages)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.tabs.PAGES_PORT = server.server_address[1]
        self.assertFalse(self.tabs.revive(f'http://127.0.0.1:{self.tabs.PAGES_PORT}/broken/page/'))
        self.assertFalse([c for c in self.ran if 'kickstart' in c])

    def test_a_server_that_does_not_answer_is_restarted(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Pages)
        port = server.server_address[1]
        server.server_close()           # nothing listens there now
        self.tabs.PAGES_PORT = port
        self.tabs.revive(f'http://127.0.0.1:{port}/w/a/b/1/')
        self.assertTrue([c for c in self.ran if 'kickstart' in c])


if __name__ == '__main__':
    sys.exit(unittest.main())
