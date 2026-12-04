"""libexec/archify_graph.py reads every Mermaid link form into an edge, so no node is dropped from the drawing."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'libexec'))
import archify_graph


class Links(unittest.TestCase):
    def edges(self, body):
        parsed = archify_graph.parse('flowchart LR\n' + body)
        self.assertIsNotNone(parsed)
        return parsed

    def test_a_labelled_dotted_link_keeps_both_nodes(self):
        nodes, edges = self.edges('  old["ship-check"]:::changed -. removed .-> none["no gate"]:::context')
        self.assertEqual(list(nodes), ['old', 'none'])
        self.assertEqual(nodes['old']['cls'], 'changed')
        self.assertEqual(edges, [('old', 'none', 'removed')])
        self.assertEqual(archify_graph.node_ids('flowchart LR\n  old -. removed .-> none'), {'s0': 'old', 's1': 'none'})

    def test_a_dotted_link_without_a_label(self):
        self.assertEqual(self.edges('  a -.-> b')[1], [('a', 'b', '')])

    def test_a_labelled_thick_link(self):
        self.assertEqual(self.edges('  a == go ==> b')[1], [('a', 'b', 'go')])

    def test_a_link_back_to_an_earlier_node(self):
        nodes, edges = self.edges('  b["B"] --> c\n  c --> a["A"]\n  a --> b')
        self.assertEqual(list(nodes), ['b', 'c', 'a'])
        self.assertEqual(edges, [('b', 'c', ''), ('c', 'a', ''), ('a', 'b', '')])

    def test_links_both_ways_are_read_in_the_order_written(self):
        self.assertEqual(self.edges('  a <-.-> b\n  c <==> d\n  e <--> f')[1], [('a', 'b', ''), ('c', 'd', ''), ('e', 'f', '')])

    def test_the_earlier_forms_still_read(self):
        self.assertEqual(self.edges('  a -- yes --> b\n  b -->|no| c\n  c --- d')[1], [('a', 'b', 'yes'), ('b', 'c', 'no'), ('c', 'd', '')])

    def test_the_lifecycle_draws_every_node(self):
        candidate = archify_graph.lifecycle('flowchart LR\n  a["A"] --> b["B"]\n  old["Old"] -. removed .-> b', 'T')
        self.assertEqual([s['label'] for s in candidate['states']], ['A', 'B', 'Old'])
        self.assertIn({'id': 't1', 'from': 's2', 'to': 's1', 'label': 'removed'}, candidate['transitions'])


if __name__ == '__main__':
    unittest.main()
