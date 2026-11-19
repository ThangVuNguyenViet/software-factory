#!/usr/bin/env python3
"""Crawls every page of each product's site and screenshots one page per layout, so the research reads all of a product, not its home page.

stdin:  {"state": {"folder": str, "candidates": [{"name": str, "url": str}]}}
stdout: {"crawled": [{"name", "url", "visited", "failed", "skipped", "layouts": [{"pattern", "url", "pages", "screenshot", "error"?}]}],
         "crawl_file": str}

For each product it starts at its url and at every page its sitemaps list (robots.txt Sitemap lines, else /sitemap.xml), then follows
every link on every page it reads (nav, footer, body, docs) that stays on the same site: the url's registrable domain and its
subdomains, so docs.<site> and help.<site> are read too. A page whose plain HTML has almost no links is read again rendered by headless
Chrome, for sites that build their nav with scripts. Linked pages are read before the pages only a sitemap lists, so a cap reached
on a large site leaves out the least linked pages. crawl.json, beside references.json, lists per product every visited url with its
title and layout, and every url that was not read with the reason: an HTTP status, a timeout, a redirect off the site, robots.txt, or
the page cap. Files that are not pages (a PDF, an image) are listed as skipped. Nothing is dropped without a line saying why.

Visited pages are grouped by their path pattern (numbers, ids and the last segment of a deep path collapsed), and one page of each
group is screenshotted into shots/<product>/; the agent decides which groups are distinct layouts. Limits, each reported when reached:
UI_RESEARCH_MAX_PAGES pages per product (500), UI_RESEARCH_MAX_MINUTES minutes of crawling per product (30), UI_RESEARCH_MAX_SHOTS
screenshots per product (40). UI_RESEARCH_DELAY seconds between requests (0.2). Progress goes to stderr every 25 pages. Only the standard library and headless Chrome are used, under any harness.
"""

import html as entities
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from collections import deque
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from common import chrome, finish, rendered, slug, state

AGENT = 'Mozilla/5.0 (compatible; ui-research crawler; +https://github.com/ThangVuNguyenViet/software-factory)'
NOT_PAGES = re.compile(
    r'\.(pdf|png|jpe?g|gif|webp|svg|ico|css|js|mjs|json|xml|txt|zip|gz|tgz|dmg|exe|pkg|mp4|webm|mov|mp3|wav|woff2?|ttf|eot|csv|xlsx?|docx?|pptx?)$',
    re.IGNORECASE,
)
TRACKING = re.compile(r'^(utm_|gclid$|fbclid$|mc_|ref$|_hs)', re.IGNORECASE)
SECOND_LEVEL = {'co', 'com', 'org', 'net', 'gov', 'ac', 'edu'}
FEW_LINKS = 3


def number(name, default):
    try:
        return type(default)(os.environ.get(name, default))
    except ValueError:
        return default


MAX_PAGES = number('UI_RESEARCH_MAX_PAGES', 500)
MAX_SHOTS = number('UI_RESEARCH_MAX_SHOTS', 40)
DELAY = number('UI_RESEARCH_DELAY', 0.2)
MINUTES = number('UI_RESEARCH_MAX_MINUTES', 30.0)


def site_of(url):
    """The registrable domain: example.com for www.example.com and docs.example.com, example.co.uk for shop.example.co.uk."""
    host = (urlsplit(url).hostname or '').lower()
    labels = host.split('.')
    if re.fullmatch(r'[\d.]+|\[?[0-9a-f:]+\]?', host):
        return host
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL:
        return '.'.join(labels[-3:])
    return '.'.join(labels[-2:]) if len(labels) >= 2 else host


def on_site(url, site):
    host = (urlsplit(url).hostname or '').lower()
    return host == site or host.endswith('.' + site)


def normal(url):
    """One spelling per page: no fragment, no tracking parameters, no trailing slash but the root's, a lowercase host."""
    parts = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING.match(k)])
    path = parts.path or '/'
    if len(path) > 1:
        path = path.rstrip('/') or '/'
    host = (parts.hostname or '').lower() + (f':{parts.port}' if parts.port else '')
    return urlunsplit((parts.scheme.lower(), host, path, query, ''))


def pattern(url):
    """The page's layout group: its host and path, with numbers and ids as :id and the last segment of a path three deep or more as *."""
    parts = urlsplit(url)
    segments = [s for s in parts.path.split('/') if s]
    out = []
    for at, segment in enumerate(segments):
        if re.search(r'\d', segment) and not re.fullmatch(r'v\d+', segment):
            out.append(':id')
        elif at == len(segments) - 1 and at >= 1 and (len(segments) >= 3 or '-' in segment):
            out.append('*')
        else:
            out.append(segment.lower())
    return (parts.hostname or '') + '/' + '/'.join(out)


class Page(HTMLParser):
    """A page's links and title."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.title, self.in_title = [], '', False

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            href = dict(attrs).get('href')
            if href:
                self.links.append(href.strip())
        elif tag == 'title':
            self.in_title = True

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def parse(html):
    page = Page()
    try:
        page.feed(html)
    except (AssertionError, ValueError):
        pass
    return page


class OffSite(Exception):
    """A redirect to another site, stopped before it is followed."""


class StayOnSite(urllib.request.HTTPRedirectHandler):
    def __init__(self, site):
        super().__init__()
        self.site = site

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urljoin(req.full_url, newurl)
        if self.site and not on_site(target, self.site):
            raise OffSite(normal(target))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, site=None):
    """(final url, content type, text) or raises the error that says why the page was not read; with site, a redirect off it raises
    OffSite instead of being followed."""
    request = urllib.request.Request(url, headers={'User-Agent': AGENT, 'Accept': 'text/html,application/xhtml+xml,*/*;q=0.5'})
    with urllib.request.build_opener(StayOnSite(site)).open(request, timeout=20) as response:
        kind = response.headers.get('Content-Type', '')
        body = response.read(5_000_000) if not kind or any(text in kind for text in ('html', 'xml', 'text')) else b''
        charset = response.headers.get_content_charset() or 'utf-8'
        return response.geturl(), kind, body.decode(charset, errors='replace')


def reason(error):
    if isinstance(error, OffSite):
        return f'redirects off the site to {error}'
    if isinstance(error, urllib.error.HTTPError):
        return f'HTTP {error.code}'
    if isinstance(error, urllib.error.URLError):
        return f'unreachable: {error.reason}'
    if isinstance(error, TimeoutError):
        return 'timed out after 20 s'
    return f'{type(error).__name__}: {error}'


class Robots:
    """robots.txt per host, read once; a host whose robots.txt cannot be read allows everything."""

    def __init__(self):
        self.hosts = {}

    def parser(self, url):
        parts = urlsplit(url)
        key = f'{parts.scheme}://{parts.netloc}'
        if key not in self.hosts:
            robots = urllib.robotparser.RobotFileParser()
            try:
                _, _, text = fetch(key + '/robots.txt')
                robots.parse(text.splitlines())
            except Exception:  # noqa: BLE001 - an unreadable robots.txt allows everything
                robots.parse([])
            self.hosts[key] = robots
        return self.hosts[key]

    def allows(self, url):
        return self.parser(url).can_fetch(AGENT, url)

    def sitemaps(self, url):
        parts = urlsplit(url)
        return self.parser(url).site_maps() or [f'{parts.scheme}://{parts.netloc}/sitemap.xml']


def sitemap_urls(sitemaps, site, limit):
    """Page urls from sitemaps and the sitemap indexes they name, at most limit, on the site only."""
    found, seen, queue = [], set(), deque(sitemaps)
    while queue and len(found) < limit and len(seen) < 50:
        where = queue.popleft()
        if where in seen:
            continue
        seen.add(where)
        try:
            _, _, text = fetch(where)
        except Exception:  # noqa: BLE001, S112 - no sitemap is normal; the links are crawled anyway
            continue
        # A regex, not an XML parser: a sitemap is flat, and some Python builds ship without a working expat.
        index = re.search(r'<(?:\w+:)?sitemapindex\b', text) is not None
        for loc in re.findall(r'<(?:\w+:)?loc>\s*(.*?)\s*</(?:\w+:)?loc>', text, re.DOTALL):
            url = entities.unescape(loc)
            if index:
                queue.append(url)
            elif on_site(url, site):
                found.append(url)
    return found[:limit]


def crawl(start, robots):
    site = site_of(start)
    visited, failed, skipped, queued = [], [], [], set()
    # Linked pages first (the nav, footer and body say what matters), then what only the sitemaps list.
    linked, listed = deque(), deque()

    def add(url, source):
        url = normal(url)
        if url in queued or urlsplit(url).scheme not in ('http', 'https') or not on_site(url, site):
            return
        queued.add(url)
        if NOT_PAGES.search(urlsplit(url).path):
            skipped.append({'url': url, 'reason': f'not a page ({urlsplit(url).path.rsplit(".", 1)[-1].lower()})', 'from': source})
        else:
            (listed if source == 'sitemap' else linked).append((url, source))

    add(start, 'start')
    for url in sitemap_urls(robots.sitemaps(start), site, MAX_PAGES):
        add(url, 'sitemap')
    read = set()
    deadline = time.monotonic() + MINUTES * 60
    while linked or listed:
        url, source = (linked or listed).popleft()
        if len(visited) >= MAX_PAGES:
            failed.append(
                {'url': url, 'reason': f'not read: the cap of {MAX_PAGES} pages was reached (UI_RESEARCH_MAX_PAGES)', 'from': source}
            )
            continue
        if time.monotonic() > deadline:
            failed.append(
                {'url': url, 'reason': f'not read: {MINUTES:g} minutes of crawling were up (UI_RESEARCH_MAX_MINUTES)', 'from': source}
            )
            continue
        if not robots.allows(url):
            failed.append({'url': url, 'reason': 'robots.txt disallows it', 'from': source})
            continue
        if DELAY:
            time.sleep(DELAY)
        try:
            final, kind, html = fetch(url, site)
        except Exception as error:  # noqa: BLE001 - every failure is listed with its reason
            blocked = isinstance(error, urllib.error.HTTPError) and error.code in (401, 403, 429)
            html = rendered(url) if blocked else None
            if not html:
                failed.append({'url': url, 'reason': reason(error), 'from': source})
                continue
            final, kind = url, 'text/html'
        final = normal(final)
        if not on_site(final, site):
            failed.append({'url': url, 'reason': f'redirects off the site to {final}', 'from': source})
            continue
        if kind and 'html' not in kind:
            skipped.append({'url': url, 'reason': f'not a page ({kind.split(";")[0]})', 'from': source})
            continue
        if final in read:
            continue
        read.add(final)
        queued.add(final)
        page = parse(html)
        if sum(on_site(urljoin(final, href), site) for href in page.links) < FEW_LINKS:
            again = rendered(final)
            if again:
                page = parse(again)
        visited.append({'url': final, 'title': ' '.join(page.title.split()), 'layout': pattern(final), 'from': source})
        if len(visited) % 25 == 0:
            print(
                f'crawl {site}: {len(visited)} read, {len(linked) + len(listed)} queued, {len(failed)} not read',
                file=sys.stderr,
                flush=True,
            )
        for href in page.links:
            if not href.startswith(('mailto:', 'tel:', 'javascript:', '#')):
                add(urljoin(final, href), final)
    return visited, failed, skipped


def layouts(visited):
    groups = {}
    for page in visited:
        groups.setdefault(page['layout'], []).append(page['url'])
    return [{'pattern': key, 'url': urls[0], 'pages': len(urls)} for key, urls in groups.items()]


def shoot(folder, name, groups):
    for at, group in enumerate(groups):
        path = folder / 'shots' / slug(name) / f'{slug(group["pattern"]) or "home"}.png'
        group['screenshot'] = str(path.relative_to(folder))
        if at >= MAX_SHOTS:
            group['error'] = f'not captured: the cap of {MAX_SHOTS} screenshots was reached (UI_RESEARCH_MAX_SHOTS)'
            continue
        try:
            error = chrome(group['url'], path)
        except (OSError, TimeoutError) as failure:
            error = str(failure)
        if error:
            group['error'] = error


def main():
    current = state()
    folder = Path(current['folder'])
    robots = Robots()
    products, summary = [], []
    for candidate in current['candidates']:
        visited, failed, skipped = crawl(candidate['url'], robots)
        groups = layouts(visited)
        shoot(folder, candidate['name'], groups)
        products.append({'name': candidate['name'], 'url': candidate['url'], 'site': site_of(candidate['url']), 'visited': visited,
                         'failed': failed, 'skipped': skipped, 'layouts': groups})  # fmt: skip
        summary.append({'name': candidate['name'], 'url': candidate['url'], 'visited': len(visited), 'failed': len(failed),
                        'skipped': len(skipped), 'layouts': groups})  # fmt: skip
    path = folder / 'crawl.json'
    path.write_text(
        json.dumps({'limits': {'pages': MAX_PAGES, 'shots': MAX_SHOTS}, 'products': products}, indent=1, ensure_ascii=False) + '\n'
    )
    finish(crawled=summary, crawl_file=str(path))


if __name__ == '__main__':
    main()
