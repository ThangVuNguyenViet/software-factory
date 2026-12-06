"""One style for every owner page (owner, 5 Dec 2026: "CONSOLIDATE BACK TO ALL 1 style. NO MORE CUSTOM CSS"). Colours and fonts live
only in grill.css, grill-with-ui's stylesheet; review/grill.css is this repo's copy of it. Every generator of an owner page is scanned."""

import json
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

    def test_an_ask_is_a_grill_with_ui_session(self):
        # owner, 6 Dec 2026: "does it invent its own template?": one template, grill-with-ui's page, not only its stylesheet
        import tempfile
        from dispatcher import askgrill, askpage
        self.assertFalse(hasattr(askpage, 'render_ask'))
        with tempfile.TemporaryDirectory() as d:
            ask = {'id': 'a1', 'question': 'Merge?', 'context': 'x', 'task': 'o/r#3', 'about': {'title': 'Login'},
                   'options': [{'label': 'Merge', 'detail': 'ships'}, {'label': 'Hold', 'detail': 'later'}], 'recommended': 0}
            st = json.loads((askgrill.create(d, ask) / 'state.json').read_text())
            q = st['questions'][0]
            self.assertEqual((q['title'], q['rec']['option'], q['options'][1]['pickIf']), ('Merge?', 'A', 'later'))
            self.assertIn('Refs: [o/r#3: Login](https://github.com/o/r/issues/3)', q['body'])


class Context(unittest.TestCase):
    """Every question shows its context on the page (owner, 5 Dec 2026), and only the task it is about (6 Dec 2026)."""
    def test_the_prototype_is_the_page_body_beside_the_question(self):
        import tempfile
        from dispatcher import askgrill
        with tempfile.TemporaryDirectory() as d:
            ask = {'id': 'a2', 'question': 'Build it?', 'context': 'x', 'options': [{'label': 'Go', 'detail': ''}, {'label': 'Change', 'detail': 'y'}],
                   'recommended': 0, 'visual_url': 'http://127.0.0.1:5190/', 'about': {'title': 'T', 'body': '```\ntick log\n```'}}
            session = askgrill.create(d, ask)
            self.assertIn('src="http://127.0.0.1:5190/"', (session / 'review' / 'index.html').read_text())
            st = (session / 'state.json').read_text()
            self.assertIn('"review"', st)
            self.assertNotIn('tick log', st)

    def test_every_owner_gate_ask_carries_the_issue(self):
        text = (ROOT / 'bin' / 'dispatch').read_text()
        for key in ("f'gate:prototype:", "f'stopped:", "f'ask:", "f'stuck:"):
            at = text.index(key)
            self.assertIn("askpage.about(task)", text[at:at + 900], key)


if __name__ == '__main__':
    unittest.main()
