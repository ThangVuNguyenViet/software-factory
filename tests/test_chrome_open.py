"""libexec/chrome-open: a page that waits on the owner opens once, in the pages Chrome (the session apart from his main Chrome), in the
background (owner, 10 Dec 2026, sf#997: review pages opened in two Chrome windows). A fake DevTools server stands in for the pages
Chrome and fakes stand in for `open` and `osascript`: a test never touches the owner's Chromes."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'libexec' / 'chrome-open'
RECORD = '#!/bin/sh\necho "$(basename "$0") $*" >> "{log}"\n'


class FakeChrome(BaseHTTPRequestHandler):
    """The pages Chrome's DevTools: /json/version, /json/list, PUT /json/new?<url>, /json/close/<id>, /json/activate/<id>. It also
    serves plain pages (any other path answers 200), so the ticker's answer check passes for pages on it."""
    tabs: list = []
    hits: list = []

    def do_GET(self):
        self.reply()

    def do_PUT(self):
        self.reply()

    def reply(self):
        path, _, query = self.path.partition('?')
        FakeChrome.hits.append((self.command, path))
        body = b'{}'
        if path == '/json/list':
            body = json.dumps(FakeChrome.tabs).encode()
        elif path == '/json/new':
            url = urllib.parse.unquote(query)
            FakeChrome.tabs.append({'id': f't{len(FakeChrome.hits)}', 'type': 'page', 'url': url})
            body = json.dumps(FakeChrome.tabs[-1]).encode()
        elif path.startswith('/json/close/'):
            FakeChrome.tabs[:] = [t for t in FakeChrome.tabs if t['id'] != path.rsplit('/', 1)[1]]
            body = b'Target is closing'
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class ChromeOpen(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.log = self.tmp / 'log'
        self.log.write_text('')
        bin_ = self.tmp / 'bin'
        bin_.mkdir()
        for tool in ('open', 'osascript'):
            (bin_ / tool).write_text(RECORD.format(log=self.log))
            (bin_ / tool).chmod(0o755)
        FakeChrome.tabs, FakeChrome.hits = [], []
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), FakeChrome)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.devtools = f'http://127.0.0.1:{self.server.server_port}'
        self.env = dict(os.environ, PATH=f'{bin_}:{os.environ["PATH"]}', OWNER_CHROME_DEVTOOLS=self.devtools,
                        OWNER_CHROME_OPEN=str(bin_ / 'open'), OWNER_CHROME_APP=str(self.tmp), OWNER_CHROME_PROFILE=str(self.tmp / 'profile'),
                        OWNER_CHROME_OPENED=str(self.tmp / 'opened.json'))

    def chrome_open(self, url, **env):
        done = subprocess.run([str(SCRIPT), url], env={**self.env, **env}, capture_output=True, text=True, check=False)
        return done.returncode, done.stdout.strip(), done.stderr.strip()

    def tools(self):
        return [l for l in self.log.read_text().splitlines() if l]

    def urls(self):
        return [t['url'] for t in FakeChrome.tabs]

    def assert_never_main_chrome(self):
        # the main Chrome is reached by AppleScript or by `open -a 'Google Chrome' <url>` without a profile of its own: neither happens
        for line in self.tools():
            self.assertFalse(line.startswith('osascript'), line)
            self.assertIn(f'--user-data-dir={self.tmp / "profile"}', line)
            self.assertIn(' -g ', f' {line} ')
        self.assertNotIn('/json/activate', [p.rsplit('/', 1)[0] for _, p in FakeChrome.hits])

    def test_a_page_opens_once_in_the_pages_chrome(self):
        url = 'http://localhost:8765/page/sf-pr-12/'
        self.assertEqual(self.chrome_open(url), (0, 'opened', ''))
        self.assertEqual(self.chrome_open(url), (0, 'already', ''))
        self.assertEqual(self.urls(), [url])
        self.assertEqual(self.tools(), [])          # the session was up: nothing but DevTools, no `open`
        self.assert_never_main_chrome()

    def test_a_grill_page_with_a_new_token_replaces_its_tab(self):
        FakeChrome.tabs.append({'id': 'old', 'type': 'page', 'url': 'http://127.0.0.1:52530/?t=old'})
        self.assertEqual(self.chrome_open('http://localhost:52530/?t=new')[1], 'replaced')
        self.assertEqual(self.urls(), ['http://localhost:52530/?t=new'])
        self.assert_never_main_chrome()

    def test_each_ask_page_on_the_shared_server_keeps_its_own_tab(self):
        FakeChrome.tabs.append({'id': 'a', 'type': 'page', 'url': 'http://127.0.0.1:8765/k/ask/gate-1'})
        self.assertEqual(self.chrome_open('http://127.0.0.1:8765/k/ask/gate-2')[1], 'opened')
        self.assertEqual(len(self.urls()), 2)

    def test_a_longer_port_with_the_same_prefix_is_not_the_same_page(self):
        FakeChrome.tabs.append({'id': 'a', 'type': 'page', 'url': 'http://127.0.0.1:41730/'})
        self.assertEqual(self.chrome_open('http://127.0.0.1:4173/')[1], 'opened')

    def test_a_pages_chrome_that_is_down_starts_on_the_page_in_the_background(self):
        self.server.shutdown()
        self.server.server_close()
        code, out, _ = self.chrome_open('http://127.0.0.1:8765/page/x/')
        self.assertEqual((code, out), (0, 'started'))
        port = self.server.server_port
        self.assertEqual(self.tools(), [f'open -g -n -a Google Chrome --args --user-data-dir={self.tmp / "profile"} --remote-debugging-port={port} '
                                        '--no-first-run --no-default-browser-check http://127.0.0.1:8765/page/x/'])
        self.assert_never_main_chrome()

    def test_without_chrome_nothing_opens_in_another_browser(self):
        self.server.shutdown()
        self.server.server_close()
        code, _, err = self.chrome_open('http://127.0.0.1:8765/page/x/', OWNER_CHROME_APP=str(self.tmp / 'missing'), HOME=str(self.tmp))
        self.assertEqual(code, 1)
        self.assertIn('not installed', err)
        self.assertEqual(self.tools(), [])

    def test_the_ticker_keeps_the_tab_until_an_orca_item_takes_the_page(self):
        # bin/needs-you-tabs closes tabs no Needs-you item links; the page chrome-open opened must not be closed in the seconds before
        # its item links it, and once linked the tab follows the item (so one page is one tab, never opened by both)
        page = f'{self.devtools}/page/sf-pr-12/'
        self.chrome_open(page)
        os.environ.update({k: v for k, v in self.env.items() if k.startswith('OWNER_CHROME_')})
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in list(os.environ) if k.startswith('OWNER_CHROME_')])
        loader = importlib.machinery.SourceFileLoader('needs_you_tabs', str(ROOT / 'bin' / 'needs-you-tabs'))
        spec = importlib.util.spec_from_loader('needs_you_tabs', loader)
        tabs = importlib.util.module_from_spec(spec)
        loader.exec_module(tabs)
        tabs.owner_chrome.OPENED = self.tmp / 'opened.json'
        key = tabs.norm(page)
        pages = {}
        tabs.opened_by_chrome_open(pages)
        self.assertEqual(list(pages), [key])                       # not linked yet: kept
        linked = {key: {'url': page, 'item': 7, 'bot': 'GOD', 'prs': []}}
        tabs.opened_by_chrome_open(linked)
        self.assertEqual(linked[key]['item'], 7)
        self.assertEqual(tabs.owner_chrome.opened(), {})           # handed to the item
        tabs.owner_chrome.remember(page, now=0)
        stale = {}
        tabs.opened_by_chrome_open(stale)
        self.assertEqual(stale, {})                                 # a day old: dropped


if __name__ == '__main__':
    unittest.main()
