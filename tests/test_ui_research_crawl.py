"""procedures/ui-research crawl and write-up: the crawl reads every page of a product's site reachable from its sitemap, nav, footer, body and
docs links, lists every page it could not read with the reason, screenshots one page per layout, and the write-up refuses a claim citing
a page the crawl never read. A local HTTP server is the product's site and a fake `chrome` screenshots and renders, so nothing leaves the
machine."""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'procedures' / 'ui-research' / 'scripts'
sys.path.insert(0, str(SCRIPTS))

import crawl

NAV = '<nav><a href="/">Home</a><a href="/pricing">Pricing</a><a href="/blog/post-one">Post</a></nav>'
FOOTER = '<footer><a href="/about#team">About</a><a href="/secret">Secret</a><a href="/brochure.pdf">Brochure</a></footer>'
PAGES = {
    '/': '<title>Acme</title>' + NAV + '<main><a href="/docs/guide/install?utm_source=x">Install</a><a href="/missing">Gone</a>'
    '<a href="/go-away">Moved</a><a href="http://localhost:{port}/elsewhere">Partner</a><a href="/app">App</a>'
    '<a href="mailto:hi@acme.example">Mail</a></main>' + FOOTER,
    '/pricing': '<title>Pricing</title>' + NAV + '<main>Plans</main>' + FOOTER,
    '/blog/post-one': '<title>Post one</title>' + NAV + '<a href="/blog/post-two">Next</a>' + FOOTER,
    '/blog/post-two': '<title>Post two</title>' + NAV + FOOTER,
    '/about': '<title>About</title>' + NAV + FOOTER,
    '/docs/guide/install': '<title>Install</title>' + NAV + '<a href="/docs/guide/configure">Configure</a>' + FOOTER,
    '/docs/guide/configure': '<title>Configure</title>' + NAV + FOOTER,
    '/only-in-sitemap': '<title>Hidden</title>' + NAV + FOOTER,
    '/app': '<title>App</title><div id="root"></div>',
    '/app/rendered-only': '<title>Rendered</title>' + NAV + FOOTER,
    '/secret': '<title>Secret</title>',
}


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        port = self.server.server_address[1]
        if path == '/robots.txt':
            return self.send(200, f'User-agent: *\nDisallow: /secret\nSitemap: http://127.0.0.1:{port}/sitemap.xml\n', 'text/plain')
        if path == '/sitemap.xml':
            xml = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>http://127.0.0.1:{port}/only-in-sitemap</loc></url></urlset>'
            return self.send(200, xml, 'application/xml')
        if path == '/go-away':
            self.send_response(302)
            self.send_header('Location', f'http://localhost:{port}/elsewhere')
            return self.end_headers()
        if path == '/brochure.pdf':
            return self.send(200, '%PDF', 'application/pdf')
        if path in PAGES:
            return self.send(200, PAGES[path].replace('{port}', str(port)), 'text/html; charset=utf-8')
        return self.send(404, 'no', 'text/html')

    def send(self, code, body, kind):
        data = body.encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Crawl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        chrome = self.dir / 'chrome'
        chrome.write_text(
            f'#!{sys.executable}\nimport sys, pathlib\n'
            'url = sys.argv[-1]\n'
            "if '--dump-dom' in sys.argv:\n"
            "    if url.endswith('/app'): print('<title>App</title><a href=\"/app/rendered-only\">In</a>')\n"
            '    sys.exit(0)\n'
            "out = next(a for a in sys.argv if a.startswith('--screenshot='))\n"
            "pathlib.Path(out.split('=', 1)[1]).write_bytes(b'png')\n"
        )
        chrome.chmod(0o755)
        project = self.dir / 'project'
        project.mkdir()
        subprocess.run(['git', 'init', '-q', str(project)], check=True)
        self.folder = project / 'docs' / 'research' / 'ui' / 'acme'
        self.folder.mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('AO_')}
        self.env.update(UI_RESEARCH_CHROME=str(chrome), UI_RESEARCH_DELAY='0', AIP_WORKDIR=str(project), no_proxy='*', NO_PROXY='*')

    def step(self, script, state, ok=True, **env):
        run = subprocess.run(
            [sys.executable, str(SCRIPTS / script)], input=json.dumps({'state': state}), capture_output=True, text=True,
            cwd=SCRIPTS, env={**self.env, **env}, check=False, timeout=120,
        )  # fmt: skip
        if ok:
            self.assertEqual(run.returncode, 0, run.stderr)
            return json.loads(run.stdout)
        self.assertNotEqual(run.returncode, 0)
        return run.stderr

    def crawl(self, **env):
        out = self.step('crawl.py', {'folder': str(self.folder), 'candidates': [{'name': 'Acme', 'url': self.base + '/'}]}, **env)
        return out, json.loads(Path(out['crawl_file']).read_text())['products'][0]

    def test_every_reachable_page_is_read_and_every_other_is_listed_with_why(self):
        out, product = self.crawl()
        read = {page['url'].removeprefix(self.base) for page in product['visited']}
        self.assertEqual(
            read,
            {'/', '/pricing', '/blog/post-one', '/blog/post-two', '/about', '/docs/guide/install', '/docs/guide/configure',
             '/only-in-sitemap', '/app', '/app/rendered-only'},
            'nav, footer, body, docs, the sitemap and links only a rendered page has are all read; fragments and tracking are one page',
        )  # fmt: skip
        failed = {entry['url'].removeprefix(self.base): entry['reason'] for entry in product['failed']}
        self.assertEqual(failed['/missing'], 'HTTP 404')
        self.assertEqual(failed['/secret'], 'robots.txt disallows it')
        self.assertTrue(failed['/go-away'].startswith('redirects off the site to http://localhost:'))
        self.assertEqual(len(failed), 3, failed)
        self.assertEqual([entry['reason'] for entry in product['skipped']], ['not a page (pdf)'])
        self.assertFalse(any('localhost' in page['url'] for page in product['visited']), 'another site is never crawled')
        self.assertEqual(out['crawled'][0]['visited'], 10)

    def test_one_screenshot_per_layout(self):
        out, product = self.crawl()
        groups = {group['pattern'].split('/', 1)[1]: group for group in product['layouts']}
        self.assertEqual(groups['blog/*']['pages'], 2, 'two posts are one layout')
        self.assertEqual(groups['docs/guide/*']['pages'], 2)
        for group in product['layouts']:
            self.assertNotIn('error', group)
            self.assertTrue((self.folder / group['screenshot']).exists(), group)
        self.assertEqual(out['crawled'][0]['layouts'], product['layouts'])

    def test_the_caps_are_reported_never_silent(self):
        _, product = self.crawl(UI_RESEARCH_MAX_PAGES='3', UI_RESEARCH_MAX_SHOTS='1')
        self.assertEqual(len(product['visited']), 3)
        self.assertNotIn(self.base + '/only-in-sitemap', [page['url'] for page in product['visited']], 'linked pages come first')
        capped = [entry for entry in product['failed'] if 'cap of 3 pages' in entry['reason']]
        self.assertGreaterEqual(len(capped), 5, product['failed'])
        self.assertTrue(all('cap of 1 screenshots' in group['error'] for group in product['layouts'][1:]))
        _, product = self.crawl(UI_RESEARCH_MAX_MINUTES='0')
        self.assertEqual(len(product['visited']), 0)
        self.assertTrue(all('minutes of crawling were up' in entry['reason'] for entry in product['failed'][:2]), product['failed'])

    def walk(self, crawl_file, flows):
        return self.step(
            'write_walkthrough.py', {'folder': str(self.folder), 'crawl_file': crawl_file, 'walks': [{'name': 'Acme', 'flows': flows}]}
        )

    def shot(self, name):
        path = self.folder / 'shots' / 'acme' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'png')
        return f'shots/acme/{name}'

    def test_every_product_is_used_and_an_account_stops_for_the_owner(self):
        out, _ = self.crawl()
        state = {'folder': str(self.folder), 'crawl_file': out['crawl_file']}
        error = self.step('write_walkthrough.py', {**state, 'walks': []}, ok=False)
        self.assertIn('Acme: not walked; use the product, not only its pages', error)
        step = {'action': 'Clicked Start free', 'url': self.base + '/', 'saw': 'An email field', 'screenshot': 'shots/acme/01-start.png'}
        error = self.step(
            'write_walkthrough.py',
            {**state, 'walks': [{'name': 'Acme', 'flows': [{'flow': 'Sign up', 'status': 'done', 'steps': [step]}]}]},
            ok=False,
        )
        self.assertIn('Acme, Sign up, step 1: shots/acme/01-start.png does not exist', error)
        signup = {'flow': 'Sign up', 'status': 'done', 'steps': [{**step, 'screenshot': self.shot('01-start.png')}]}
        locked = {'flow': 'First project', 'status': 'needs-account', 'account': 'a free Acme workspace', 'steps': [
            {'action': 'Opened the app', 'url': self.base + '/app', 'saw': 'A login form', 'screenshot': self.shot('02-login.png')}]}  # fmt: skip
        error = self.step('write_walkthrough.py', {**state, 'walks': [{'name': 'Acme', 'flows': [signup, locked]}]}, ok=False)
        self.assertIn('stop and ask the owner for these accounts', error)
        self.assertIn('Acme, First project: needs a free Acme workspace', error)
        declined = {**locked, 'status': 'declined'}
        error = self.step('write_walkthrough.py', {**state, 'walks': [{'name': 'Acme', 'flows': [signup, declined]}]}, ok=False)
        self.assertIn("declined without the owner's answer", error)
        done = self.walk(out['crawl_file'], [signup, {**declined, 'owner': 'no paid trials'}])
        self.assertEqual(done['flows'], 2)
        self.assertTrue(Path(done['walkthrough_file']).is_file())

    def test_a_trial_goes_past_the_login_and_names_its_screens_in_order(self):
        out, _ = self.crawl()
        state = {'folder': str(self.folder), 'crawl_file': out['crawl_file']}
        login = {'action': 'Signed in with Google (owner)', 'url': self.base + '/app', 'saw': 'Google consent', 'gate': True}
        flows = [{'flow': 'Onboarding', 'status': 'done', 'steps': [{**login, 'screenshot': self.shot('01-sign-in.png')}]}]
        error = self.step('write_walkthrough.py', {**state, 'walks': [{'name': 'Acme', 'flows': flows}]}, ok=False)
        self.assertIn('Acme: only sign-in screens were walked; walk the product past its login', error)
        loose = {'action': 'Opened the dashboard', 'url': self.base + '/app', 'saw': 'A checklist', 'screenshot': 'dashboard.png'}
        flows[0]['steps'].append(loose)
        error = self.step('write_walkthrough.py', {**state, 'walks': [{'name': 'Acme', 'flows': flows}]}, ok=False)
        self.assertIn('dashboard.png is not shots/<product>/NN-<what>.jpg or .png', error)

    def test_the_write_up_cites_only_pages_the_crawl_read(self):
        out, _ = self.crawl()
        used = {'flow': 'Sign up', 'status': 'done', 'steps': [
            {'action': 'Clicked Start free', 'url': self.base + '/', 'saw': 'Asks for an email | then a code', 'screenshot': self.shot('01-start.png')}]}  # fmt: skip
        walked = self.walk(out['crawl_file'], [used])
        state = {
            'folder': str(self.folder),
            'topic': 'Acme pricing',
            'screen': 'How Acme sells its plans.',
            'crawl_file': out['crawl_file'],
            'walkthrough_file': walked['walkthrough_file'],
        }
        bad = [{'name': 'Acme', 'summary': 'Sells plans.', 'points': [{'text': 'Has a secret plan', 'source': self.base + '/secret'}]}]
        error = self.step('write_research.py', {**state, 'findings': bad}, ok=False)
        self.assertIn('/secret is on its site but the crawl never read it', error)
        good = [{'name': 'Acme', 'summary': 'Sells three plans.', 'points': [
            {'text': 'Plans are on one page', 'source': self.base + '/pricing/'},
            {'text': 'Reviewers like it', 'source': 'https://reviews.example.org/acme'},
            {'text': 'Plans suit small teams', 'source': self.base + '/pricing', 'kind': 'inferred'},
        ]}]  # fmt: skip
        done = self.step('write_research.py', {**state, 'findings': good})
        text = Path(done['research_file']).read_text()
        self.assertIn('Plans are on one page', text)
        self.assertIn('(off the site)', text)
        self.assertIn('- Inferred: Plans suit small teams', text)
        self.assertIn('[crawl.json](crawl.json)', text)
        self.assertIn('/missing: HTTP 404', text)
        self.assertIn('### Trying it', text)
        self.assertIn(
            f'| 1 | [Clicked Start free]({self.base}/) | Asks for an email \\| then a code | ![Sign up 1](shots/acme/01-start.png) |', text
        )
        self.assertEqual(
            done['research_line'],
            'Research: docs/research/ui/acme/research.md (1 products, 10 pages read, 1 flows used; visited-url list '
            'docs/research/ui/acme/crawl.json, walkthrough docs/research/ui/acme/walkthrough.json)',
        )

    def test_the_site_is_the_registrable_domain(self):
        self.assertEqual(crawl.site_of('https://www.acme.com/x'), 'acme.com')
        self.assertTrue(crawl.on_site('https://docs.acme.com/start', 'acme.com'), 'docs. and help. are the same product')
        self.assertFalse(crawl.on_site('https://acme.com.evil.net/', 'acme.com'))
        self.assertEqual(crawl.site_of('https://shop.acme.co.uk/'), 'acme.co.uk')
        self.assertEqual(crawl.site_of('http://127.0.0.1:8000/'), '127.0.0.1')
        self.assertEqual(crawl.normal('HTTPS://Acme.com/a/?utm_source=x&page=2#top'), 'https://acme.com/a?page=2')
        self.assertEqual(crawl.pattern('https://acme.com/orders/12345'), 'acme.com/orders/:id')


if __name__ == '__main__':
    unittest.main()
