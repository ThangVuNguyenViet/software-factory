"""One style for every owner page (owner, 5 Dec 2026: "CONSOLIDATE BACK TO ALL 1 style. NO MORE CUSTOM CSS"). Colours and fonts live
only in grill.css, grill-with-ui's stylesheet; review/grill.css is this repo's copy of it. Every generator of an owner page is scanned."""

import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GENERATORS = ['dispatcher/askpage.py', 'review/review-page.css', 'review/review-page.mjs', 'review/pr-page.mjs',
              'review/markdown-page.mjs', 'review/ui-review.mjs']
COLOUR = re.compile(r'(?<![\w&-])#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab)\(|\bcolor\s*:\s*(?:black|white|red|blue|green|gray|grey)\b')
FONT = re.compile(r'font-family\s*:\s*(?!var\(|inherit)|\bfont\s*:\s*[^;}"\']*?(?:system-ui|sans-serif|serif|monospace|Helvetica|Arial)')


def strip(text: str) -> str:
    text = re.sub(r'/\*[\s\S]*?\*/', '', text)
    return '\n'.join(l for l in text.splitlines() if not l.lstrip().startswith(('//', '#')))


class OneStyle(unittest.TestCase):
    def test_no_generator_writes_a_colour_or_a_font_of_its_own(self):
        found = []
        for rel in GENERATORS:
            text = strip((ROOT / rel).read_text())
            for n, line in enumerate(text.splitlines(), 1):
                if 'shiki' in line.lower() or 'mask-image' in line or 'mask:' in line:
                    continue            # Shiki's syntax colours arrive as data; a mask is not a colour anyone sees
                if COLOUR.search(line) or FONT.search(line):
                    found.append(f'{rel}: {line.strip()[:120]}')
        self.assertEqual(found, [], 'colours and fonts belong in grill.css only')

    def test_the_repo_copy_is_grill_with_ui_s_stylesheet(self):
        skill = Path(os.environ.get('GRILL_WITH_UI') or '~/.agents/skills/grill-with-ui').expanduser() / 'grill.css'
        if not skill.exists():
            self.skipTest('grill-with-ui is not installed on this machine')
        self.assertEqual((ROOT / 'review' / 'grill.css').read_text(), skill.read_text(),
                         'review/grill.css differs from grill-with-ui; copy it over (sf-install does)')

    def test_ask_pages_carry_grill_css(self):
        from dispatcher import askpage
        page = askpage.render_ask({'question': 'Merge?', 'context': 'x', 'options': [{'label': 'Merge', 'detail': 'ships'},
                                   {'label': 'Hold', 'detail': 'later'}], 'recommended': 0})
        self.assertIn('--bg:', page)
        self.assertIn('Pick this if:', page)
        self.assertIn('class="opt rec"', page)


class Context(unittest.TestCase):
    """Every question shows its context on the page, never only a link to it (owner, 5 Dec 2026)."""
    def test_the_prototype_and_the_issue_are_on_the_page(self):
        from dispatcher import askpage
        page = askpage.render_ask({'question': 'Build it?', 'context': 'x', 'options': [{'label': 'Go', 'detail': ''}], 'recommended': 0,
                                   'visual_url': 'http://127.0.0.1:5190/',
                                   'about': {'title': 'T', 'step': 'prototype-gate', 'body': '## Scope\n\n- **one** `thing`\n- two'}})
        self.assertIn('<iframe class="visual" src="http://127.0.0.1:5190/"', page)
        self.assertIn('<h3>Scope</h3><ul><li><b>one</b> <code>thing</code></li><li>two</li></ul>', page)

    def test_every_owner_gate_ask_carries_the_issue(self):
        text = (ROOT / 'bin' / 'dispatch').read_text()
        for key in ("f'gate:prototype:", "f'stopped:", "f'ask:", "f'stuck:"):
            at = text.index(key)
            self.assertIn("askpage.about(task)", text[at:at + 900], key)


if __name__ == '__main__':
    unittest.main()
