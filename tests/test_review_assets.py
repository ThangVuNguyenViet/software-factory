"""libexec/review_assets.py (sf#377): graphs and screens for the review page come from the repository's own scripts, called by command line."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'libexec'))
import review_assets

SYSTEM = '# Inbox\n\n## Export flow\n\n```mermaid\nflowchart TD\n  A --> B\n```\n\n## States\n\n```mermaid\nstateDiagram-v2\n  [*] --> Open\n```\n'


class ReviewAssets(unittest.TestCase):
    def test_each_mermaid_fence_is_a_graph_titled_by_its_heading(self):
        self.assertEqual(
            review_assets.graphs(SYSTEM),
            [
                {'title': 'Export flow', 'source': 'flowchart TD\n  A --> B'},
                {'title': 'States', 'source': 'stateDiagram-v2\n  [*] --> Open'},
            ],
        )

    def test_pairs_need_both_sides_and_come_as_data_uris(self):
        with tempfile.TemporaryDirectory() as tmp:
            shots = Path(tmp) / 'pairs'
            shots.mkdir()
            for name in ('inbox-before.png', 'inbox-after.png', 'lonely-before.png'):
                (shots / name).write_bytes(b'png')
            (Path(tmp) / 'system.md').write_text(SYSTEM)
            found = review_assets.load(tmp, animate=lambda graph: '<html>drawn</html>' if graph['source'].startswith('flowchart') else '')
        self.assertEqual([p['screen'] for p in found['pairs']], ['inbox'])
        self.assertTrue(found['pairs'][0]['after'].startswith('data:image/png;base64,'))
        # T-5 (owner, 2026-11-27): with archify on the Mac a graph it refuses keeps its place with archify's reason, never a raw
        # Mermaid box; without archify each graph keeps its Mermaid and says why.
        self.assertEqual([g['animated'] for g in found['graphs']], ['<html>drawn</html>', ''])
        second = found['graphs'][1]
        if review_assets.archify_graph.find():
            self.assertIn('archify could not draw this graph', second['not_drawn'])
        else:
            self.assertIn('archify is not installed', second['fallback'])

    def test_nothing_recorded_is_empty_not_an_error(self):
        self.assertEqual(review_assets.load(None), {'graphs': [], 'pairs': [], 'reference': {}, 'reuse': {}})
        self.assertEqual(review_assets.load('/no/such/folder'), {'graphs': [], 'pairs': [], 'reference': {}, 'reuse': {}})

    def test_a_repository_without_the_capture_script_captures_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok, said = review_assets.capture(tmp, Path(tmp) / 'screens.yaml', Path(tmp) / 'out', 'abc')
        self.assertFalse(ok)
        self.assertIn('capture-pairs.mjs', said)


if __name__ == '__main__':
    unittest.main()
