"""libexec/archify_graph.py (fix 13, owner 2026-11-26): a review page's graph is archify's animated lifecycle, authored by code from the
same Mermaid the static box is drawn from, styled as the person's model (signal-flow, trace, showcase) and passed through
`archify finalize`; without archify the page keeps Mermaid. The pages themselves: pane/batch_page.py embeds the finalized page,
and every screen with a before and an after gets the Now/After slider, or the page is not built."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'libexec'))
import archify_graph
import batch_page
import review_assets

FLOW = 'flowchart TD\n  A[Ticket]:::context --> B{Base named?}\n  B -->|yes| C[Measure reuse]:::changed\n  B -- no --> D[Block]\n  C --> E[Page]\n  E -.-> A'
STATES = 'stateDiagram-v2\n  [*] --> Open\n  Open --> Review : push\n  Review --> Open : changes\n  Review --> Merged : approve\n  Merged --> [*]'
MODEL = Path.home() / 'Workspace/hackathon/docs/ui/flow-drawings/first-run.lifecycle.json'
PR = {'number': 9, 'url': 'https://github.com/o/r/pull/9', 'title': 'Landing', 'ref': 'o/r#76', 'head': 'a' * 40,
      'review': '## Spec\n\n- None.', 'diff': ''}  # fmt: skip


class Author(unittest.TestCase):
    def test_a_flowchart_becomes_a_lifecycle_styled_as_the_model(self):
        found = archify_graph.lifecycle(FLOW, 'Ticket base')
        self.assertEqual(found['diagram_type'], 'lifecycle')
        self.assertEqual(found['schema_version'], 3)
        meta = found['meta']
        self.assertEqual((meta['visual_preset'], meta['animation'], meta['quality_profile']), ('signal-flow', 'trace', 'showcase'))
        labels = {s['id']: s for s in found['states']}
        self.assertEqual([labels[i]['label'] for i in found['mainPath']], ['Ticket', 'Base named?', 'Measure reuse', 'Page'])
        self.assertEqual(labels['s1']['type'], 'decision')
        self.assertEqual(labels['s0']['type'], 'neutral')  # :::context
        self.assertEqual(labels['s2'].get('tag'), 'changed')
        self.assertIn({'id': 't1', 'from': 's1', 'to': 's2', 'label': 'yes'}, found['transitions'])
        self.assertIn({'id': 't2', 'from': 's1', 'to': 's3', 'label': 'no'}, found['transitions'])
        self.assertTrue(any(t['from'] == 's4' and t['to'] == 's0' for t in found['transitions']), 'the loop back stays')

    @unittest.skipUnless(MODEL.is_file(), 'the hackathon model drawing is not on this Mac')
    def test_the_model_drawing_uses_the_same_preset_animation_and_quality(self):
        import json

        meta = json.loads(MODEL.read_text())['meta']
        ours = archify_graph.lifecycle(FLOW, 't')['meta']
        for key in ('visual_preset', 'animation', 'quality_profile'):
            self.assertEqual(ours[key], meta[key])

    def test_a_state_diagram_keeps_its_start_end_and_labels(self):
        found = archify_graph.lifecycle(STATES, 'PR')
        types = {s['label']: s['type'] for s in found['states']}
        self.assertEqual(types['Start'], 'start')
        self.assertEqual(types['Done'], 'success')
        self.assertIn('approve', [t.get('label') for t in found['transitions']])

    def test_other_diagrams_and_no_archify_keep_mermaid(self):
        self.assertIsNone(archify_graph.lifecycle('sequenceDiagram\n  A->>B: hi', 't'))
        with mock.patch.dict(os.environ, {'ARCHIFY_BIN': 'none'}):
            self.assertIsNone(archify_graph.find())
            self.assertEqual(archify_graph.animate({'title': 't', 'source': FLOW}), '')


DRAWS = archify_graph.find() and shutil.which('node') and archify_graph.chrome_path()
NO_DRAW = "archify is not installed, or no Chrome or Chromium was found for its browser-check (CHROME_PATH, a system one, Playwright's)"


@unittest.skipUnless(DRAWS, NO_DRAW)
class Finalized(unittest.TestCase):
    """With archify on the Mac, the page carries archify's finalized output, not Mermaid."""

    def test_a_page_built_with_archify_embeds_the_finalized_animated_graph(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'system.md').write_text(f'## Ticket base\n\n```mermaid\n{FLOW}\n```\n')
            assets = review_assets.load(tmp)
        drawn = assets['graphs'][0]['animated']
        self.assertIn('<meta name="generator" content="archify', drawn)
        self.assertIn('signal-flow', drawn)
        page = batch_page.render('', '', [dict(PR, graphs=assets['graphs'])], title='#9', lead='')
        self.assertIn(batch_page.ARCHIFY_MARKER, page)
        self.assertIn('srcdoc="&lt;!DOCTYPE html&gt;', page.replace('&lt;!doctype', '&lt;!DOCTYPE'))
        self.assertNotIn('<pre class="mermaid">', page)
        self.assertNotIn('cdn.jsdelivr.net/npm/mermaid', page, 'no Mermaid is loaded when archify drew every graph')


SEQ = 'sequenceDiagram\n  participant S as Run step\n  participant P as Pane\n  S->>P: post the card\n  P-->>S: card id\n  S-)P: watch'


class Sequence(unittest.TestCase):
    """T-5: a sequenceDiagram is drawn as archify's sequence, not left as a Mermaid box."""

    def test_a_sequence_diagram_becomes_an_archify_sequence(self):
        found = archify_graph.candidate(SEQ, 'Posting')
        self.assertEqual(found['diagram_type'], 'sequence')
        self.assertEqual([p['label'] for p in found['participants']], ['Run step', 'Pane'])
        self.assertEqual([m['label'] for m in found['messages']], ['post the card', 'card id', 'watch'])
        self.assertEqual(found['messages'][1]['variant'], 'return')
        ys = [m['y'] for m in found['messages']]
        self.assertEqual(ys, sorted(ys))
        self.assertGreaterEqual(ys[0], 160)

    def test_a_flowchart_is_still_a_lifecycle(self):
        self.assertEqual(archify_graph.candidate(FLOW, 't')['diagram_type'], 'lifecycle')

    @unittest.skipUnless(DRAWS, NO_DRAW)
    def test_a_sequence_diagram_is_finalized(self):
        self.assertIn('A sequence diagram generated by Archify', archify_graph.animate({'title': 'Posting', 'source': SEQ}))


class Fallback(unittest.TestCase):
    def test_without_archify_the_page_draws_mermaid(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'ARCHIFY_BIN': 'none'}):
            (Path(tmp) / 'system.md').write_text(f'## Ticket base\n\n```mermaid\n{FLOW}\n```\n')
            assets = review_assets.load(tmp)
        self.assertEqual(assets['graphs'][0]['animated'], '')
        page = batch_page.render('', '', [dict(PR, graphs=assets['graphs'])], title='#9', lead='')
        self.assertIn('<div class="zoombox"><pre class="mermaid">flowchart TD', page)
        self.assertNotIn(batch_page.ARCHIFY_MARKER, page)
        self.assertIn('cdn.jsdelivr.net/npm/mermaid', page)


class Slider(unittest.TestCase):
    """Every screen with a before and an after has the Now/After slider of the hackathon review page."""

    def test_each_pair_is_one_now_after_slider_with_its_script(self):
        pairs = [{'screen': 'inbox', 'before': 'data:b', 'after': 'data:a'}, {'screen': 'export', 'before': 'data:c', 'after': 'data:d'}]
        page = batch_page.render('', '', [dict(PR, pairs=pairs)], title='#9', lead='')
        self.assertEqual(page.count('<input type="range" min="0" max="100" value="50"'), 2)
        self.assertIn('<div class="compare" style="--at:50%"><img src="data:b" alt="inbox: now"><img class="top" src="data:a"', page)
        self.assertIn('<span class="tag">Now</span>', page)
        self.assertIn("compare.style.setProperty('--at', event.target.value + '%')", page)
        self.assertNotIn('cdn.jsdelivr.net/npm/mermaid', page, 'a page with no graph loads no Mermaid')

    def test_a_page_with_a_before_and_after_but_no_slider_is_not_built(self):
        flat = '<div class="pairs"><div class="pair"><h4>inbox</h4><img src="a"><img src="b"></div></div>'
        with mock.patch.object(batch_page, 'pairs_html', lambda pr: flat), self.assertRaises(batch_page.MissingSlider) as raised:
            batch_page.render('', '', [dict(PR, pairs=[{'screen': 'inbox', 'before': 'a', 'after': 'b'}])], title='#9', lead='')
        self.assertIn('inbox', str(raised.exception))

    def test_a_base_with_no_built_screen_is_one_image_and_passes(self):
        reference = {'shots': [{'name': 'landing', 'reference': 'data:ref', 'built': ''}]}
        page = batch_page.render('', '', [dict(PR, reference=reference)], title='#9', lead='')
        self.assertIn('No built screen captured for landing', page)
        self.assertEqual(batch_page.missing_sliders(page), [])


if __name__ == '__main__':
    unittest.main()
