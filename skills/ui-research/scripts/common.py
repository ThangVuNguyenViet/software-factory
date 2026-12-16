"""What every step of the ui-research procedure shares: its input and output, and where the research folder is."""

import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

MAC_CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'


def state():
    return json.load(sys.stdin)['state']


def finish(**outputs):
    json.dump(outputs, sys.stdout)


def project():
    """The project checkout the screen belongs to: aip's --workdir (a step itself runs from this scripts folder), at its git root."""
    workdir = Path(os.environ.get('AIP_WORKDIR') or os.getcwd())
    top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=workdir, capture_output=True, text=True, check=False)
    return Path(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else workdir


def research_root():
    """Where the topic folders go: UI_RESEARCH_HOME when set, else docs/research/ui in the project, so the research is committed with it."""
    if os.environ.get('UI_RESEARCH_HOME'):
        return Path(os.environ['UI_RESEARCH_HOME'])
    return project() / 'docs' / 'research' / 'ui'


def slug(text):
    keep = ''.join(c if c.isalnum() else '-' for c in text.lower())
    return '-'.join(part for part in keep.split('-') if part)[:60] or 'ui'


def reference_id(ref):
    """One reference's key on the references page and on the references page: its product,
    and its job when it has one, since a product gives one reference per job it did best."""
    # The page's database takes ASCII letters, digits and `_ - . ~ : @ +` in a path: "Delirium Café" is `delirium-cafe`.
    key = ' '.join(filter(None, (ref.get('name') or ref.get('url') or '', ref.get('job') or '')))
    return slug(unicodedata.normalize('NFKD', key).encode('ascii', 'ignore').decode())


# A docs, help or support page explains a product; it is not the product's screen (sf#307). Hosts and path segments that mark one.
DOCS_HOSTS = ('docs.', 'doc.', 'help.', 'support.', 'developer.', 'developers.', 'learn.', 'kb.', 'knowledge.', 'guides.', 'community.')
DOCS_PATHS = {'docs', 'doc', 'documentation', 'help', 'support', 'answer', 'hc', 'kb', 'knowledge-base', 'guides', 'guide', 'articles',
              'manual', 'tutorials', 'tutorial', 'learn'}  # fmt: skip
PRODUCT_HOSTS = {'docs.google.com'}  # products whose own name starts like a docs host


def docs_page(url):
    """True when url is a docs, help or support page rather than a screen of the product."""
    parts = urlparse(url or '')
    host = (parts.hostname or '').removeprefix('www.')
    if not host or host in PRODUCT_HOSTS:
        return False
    return host.startswith(DOCS_HOSTS) or any(segment.lower() in DOCS_PATHS for segment in parts.path.split('/') if segment)


def screen_kind(ref, step_url=None):
    """`product` when the reference shows the product's own screen, `docs` when it shows a docs or help page. A `screenshot_source` (the
    app url, or the url of the product screenshot a docs page embeds, which the screenshot is cropped to) makes it the product's screen."""
    source = ref.get('screenshot_source')
    if source:
        return 'docs' if docs_page(source) and not is_image(source) else 'product'
    return 'docs' if any(docs_page(url) for url in (ref.get('url'), step_url) if url) else 'product'


def is_image(url):
    return Path(urlparse(url).path).suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.avif', '.svg'}


def check(path, minimum):
    """Reads references.json: at least `minimum` references, each with an http(s) url, an existing screenshot and a one-line takeaway and avoid."""
    path = Path(path)
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        return {'complete': 0, 'problems': [f'{path} is not valid JSON ({error})']}
    items = data if isinstance(data, list) else data.get('references')
    if not isinstance(items, list):
        return {'complete': 0, 'problems': [f'{path} has no "references" list']}
    problems, complete = [], 0
    for index, ref in enumerate(items, 1):
        missing = []
        if not re.fullmatch(r'https?://\S+', str(ref.get('url') or '')):
            missing.append('a source url (http or https)')
        shot = path.parent / ref['screenshot'] if ref.get('screenshot') else None
        if not shot or not shot.exists() or shot.stat().st_size == 0:
            missing.append(f'a screenshot file that exists ({shot} is missing)')
        for key in ('takeaway', 'avoid'):
            value = ref.get(key)
            if not isinstance(value, str) or not value.strip() or '\n' in value:
                missing.append(f'a one-line "{key}"')
        if missing:
            problems.append(f'{path} reference {index} needs ' + ', '.join(missing))
        else:
            complete += 1
    if complete < minimum:
        problems.insert(0, f'{path} has {complete} complete reference(s); at least {minimum} are needed')
        return {'complete': complete, 'problems': problems}
    return {'complete': complete, 'problems': []}


def chrome_binary():
    """Headless Chrome: UI_RESEARCH_CHROME, else the macOS Google Chrome, else chromium or google-chrome on PATH."""
    if os.environ.get('UI_RESEARCH_CHROME'):
        return os.environ['UI_RESEARCH_CHROME']
    if Path(MAC_CHROME).exists():
        return MAC_CHROME
    return next(filter(None, map(shutil.which, ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable'))), MAC_CHROME)


def captured(path):
    return path.exists() and path.stat().st_size > 0


PHONE_AGENT = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'


# How long one headless Chrome screenshot may take.
CHROME_SECONDS = 90


def chrome(url, path, phone=False):
    """Screenshots url into path at 1440x900, or at phone width (390x844, an iPhone user agent); None when it did, else why not."""
    binary = chrome_binary()
    if not Path(binary).exists():
        return f'no headless Chrome at {binary} (set UI_RESEARCH_CHROME)'
    path.parent.mkdir(parents=True, exist_ok=True)
    size = ['--window-size=390,844', f'--user-agent={PHONE_AGENT}'] if phone else ['--window-size=1440,900']
    try:
        run = subprocess.run(
            [binary, '--headless=new', '--disable-gpu', '--no-first-run', '--hide-scrollbars', *size,
             '--virtual-time-budget=10000', f'--screenshot={path}', url],
            capture_output=True, text=True, timeout=CHROME_SECONDS, check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        # One slow page is a page not captured, never the end of a crawl of thousands.
        return f'headless Chrome took longer than {CHROME_SECONDS} seconds'
    return None if captured(path) else (run.stderr.strip()[-200:] or 'headless Chrome wrote nothing')


def rendered(url):
    """The page's DOM after its scripts ran (headless Chrome --dump-dom), for sites whose links only exist once rendered; None when
    Chrome is missing or printed nothing."""
    binary = chrome_binary()
    if not Path(binary).exists():
        return None
    try:
        run = subprocess.run(
            [binary, '--headless=new', '--disable-gpu', '--no-first-run', '--virtual-time-budget=10000', '--dump-dom', url],
            capture_output=True, text=True, timeout=90, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    return run.stdout if run.returncode == 0 and run.stdout.strip() else None
