"""Anything the person reads is HTML, never raw Markdown (owner, 2026-11-26: a decision card linked a .md and Pane showed it raw).

pane/readable.py renders a .md, .markdown or .txt with review/markdown-page.mjs (node) before a card or a panel shows it, and a
render that fails stops the card or the panel instead of falling back to the raw file. runpane is a fake that logs its calls."""

import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import cards
import page_opened
import readable
import review_card

FAKE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    args = [a for a in sys.argv[1:] if a != '--json']
    with open(os.environ['FAKE_LOG'], 'a') as out:
        out.write(json.dumps(args) + '\\n')
    if args[:2] == ['panels', 'open']:
        print(json.dumps({'ok': True, 'panelId': 'panel-1', 'type': 'editor', 'filePath': args[3]}))
    elif args[:1] == ['notify']:
        print(json.dumps({'answer': 'Merge it'}))
    else:
        sys.exit(f'fake runpane: {args}')
""")
NOTE = '# Remains\n\n| Ticket | Outcome |\n| --- | --- |\n| o/r#1 | ready |\n'
TAB = ('PANE_PANEL_ID', 'PANE_SESSION_DIR', 'PANE_ORCHESTRATION_SESSION_ID', 'PANE_SCRATCH_DIR')
CHOICES = [{'label': 'Merge it', 'recommended': True}, {'label': 'Send it back'}, {'label': 'Hold: leave the PR open'}]


@unittest.skipUnless(shutil.which('node'), 'node renders the page')
class Readable(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'runpane'
        self.bin.write_text(FAKE)
        self.bin.chmod(0o755)
        self.log = self.root / 'log'
        clean = {k: v for k, v in os.environ.items() if k not in TAB and k != 'SF_MARKDOWN_PAGE'}
        env = mock.patch.dict(os.environ, {**clean, 'FAKE_LOG': str(self.log), 'PANE_RUNPANE_BIN': str(self.bin)}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.note = self.root / 'remains.md'
        self.note.write_text(NOTE)

    def calls(self, kind):
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [c for c in map(json.loads, lines) if c[: len(kind)] == kind]

    def broken_renderer(self):
        bad = self.root / 'broken.mjs'
        bad.write_text("console.error('the renderer broke'); process.exit(1)\n")
        os.environ['SF_MARKDOWN_PAGE'] = str(bad)

    def test_a_markdown_file_becomes_its_html_page_and_html_stays_as_it_is(self):
        page = readable.page(self.note)
        self.assertEqual(page, self.root / 'remains.html')
        html = page.read_text()
        self.assertIn('<html', html.lower())
        self.assertIn('<table', html)
        self.assertNotIn('| --- |', html)
        other = self.root / 'page.html'
        other.write_text('<html></html>')
        self.assertEqual(readable.page(other), other)

    def test_a_text_file_is_rendered_as_written(self):
        log = self.root / 'build.txt'
        log.write_text('line one\n  line two\n')
        page = readable.page(log)
        self.assertEqual(page.name, 'build.txt.html')
        self.assertIn('line two', page.read_text())

    def test_a_card_linking_a_md_links_its_html(self):
        args = ['--ui', 'options', '--title', 'Are these changes good?', '--choices', json.dumps(CHOICES),
                '--links', json.dumps([{'label': 'remains.md', 'path': str(self.note)}, {'label': 'PR', 'url': 'https://x/pull/3'}])]  # fmt: skip
        self.assertEqual(cards.ask(args), {'answer': 'Merge it'})
        (notify,) = self.calls(['notify'])
        links = json.loads(notify[notify.index('--links') + 1])
        self.assertEqual(links[0], {'label': 'remains.html', 'path': str(self.root / 'remains.html')})
        self.assertEqual(links[1], {'label': 'PR', 'url': 'https://x/pull/3'})

    def test_a_review_card_on_a_md_artifact_posts_the_html(self):
        the_card = review_card.card(
            'review', ('merge', 'merge it'), [('send', 'Send it back', ''), ('hold', 'Hold: leave the PR open', '')]
        )
        review_card.post(the_card, self.root / 'cards', self.note)
        (notify,) = self.calls(['notify'])
        links = json.loads(notify[notify.index('--links') + 1])
        self.assertEqual([link.get('path') for link in links], [str(self.root / 'remains.html')])
        self.assertTrue(all(not str(c).endswith('.md') for c in notify), notify)

    def test_a_render_that_fails_blocks_the_card_and_never_shows_the_raw_file(self):
        self.broken_renderer()
        args = ['--ui', 'options', '--title', 'T', '--choices', json.dumps(CHOICES), '--links', json.dumps([{'path': str(self.note)}])]
        with self.assertRaisesRegex(cards.Refused, 'not posted.*the renderer broke'):
            cards.ask(args)
        self.assertEqual(self.calls(['notify']), [], 'no card at all, rather than the raw file')
        with self.assertRaisesRegex(cards.Refused, 'not posted'):
            cards.relay('T', status_path=self.root / 's.json', choices=CHOICES, files=[self.note])
        self.assertFalse((self.root / 's.json').exists())

    def test_panels_open_with_a_md_opens_its_html_and_the_gate_accepts_it(self):
        scratch = self.root / 'scratch'
        record = page_opened.open_page(lambda *a: self.run_fake(*a), self.note, scratch, title='Remains')
        (opened,) = self.calls(['panels', 'open'])
        self.assertEqual(opened[opened.index('--file') + 1], str(self.root / 'remains.html'))
        self.assertEqual(record['page'], str(self.root / 'remains.html'))
        self.assertEqual(page_opened.check(scratch, self.note)['panelId'], 'panel-1')

    def test_panels_open_refuses_a_md_it_cannot_render(self):
        self.broken_renderer()
        with self.assertRaisesRegex(page_opened.NotOpened, 'the renderer broke'):
            page_opened.open_page(lambda *a: self.run_fake(*a), self.note, self.root / 'scratch')
        self.assertEqual(self.calls(['panels', 'open']), [])

    def run_fake(self, *args):
        import subprocess

        done = subprocess.run([str(self.bin), *args, '--json'], capture_output=True, text=True, check=False)
        return json.loads(done.stdout or '{}'), done


if __name__ == '__main__':
    unittest.main()
