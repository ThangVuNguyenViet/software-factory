"""Labels are not facts (owner, 5 Dec 2026: "decided by code, not by a label"). ledger.parse_task may read only the labels in
ledger.TRIGGER_LABELS: step:, on:, approved: (each checked against its answer comment), pin, fix, separate and needs:owner. Whether a task has
screens comes from dispatcher/ui.py. A new `'x' in labels` or `startswith('x')` trigger fails here; add a fact instead."""

import ast
import inspect
import textwrap
import unittest

from dispatcher import ledger


def label_reads(fn) -> list:
    """Every label name or prefix `fn` reads: 'x' in labels, NAME in labels, l.startswith('x'), and any call that is handed `labels`."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    consts = {n.targets[0].id: n.value.value for n in ast.parse(inspect.getsource(ledger)).body
              if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant)}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops) \
                and any(isinstance(c, ast.Name) and c.id == 'labels' for c in node.comparators):
            left = node.left
            found.append(left.value if isinstance(left, ast.Constant) else consts.get(getattr(left, 'id', ''), f'<{ast.unparse(left)}>'))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'startswith' and node.args:
            arg = node.args[0]
            found.append(arg.value if isinstance(arg, ast.Constant) else f'<{ast.unparse(arg)}>')
        if isinstance(node, ast.Call) and any(isinstance(a, ast.Name) and a.id == 'labels' for a in node.args) \
                and not (isinstance(node.func, ast.Name) and node.func.id in ('tuple', 'list', 'frozenset', 'set', 'len', 'sorted')):
            found.append(f'<labels passed to {ast.unparse(node.func)}>')
    return found


class TriggerLabels(unittest.TestCase):
    def test_parse_task_reads_only_the_allowed_labels(self):
        reads = label_reads(ledger.parse_task)
        self.assertTrue(reads)
        extra = [r for r in reads if r not in ledger.TRIGGER_LABELS]
        self.assertEqual(extra, [], f'parse_task reads labels outside TRIGGER_LABELS: {extra}. Decide it from a fact the code can read '
                                    '(the diff, files, git, Orca state, the design session), never a label someone has to remember.')

    def test_the_allowlist_is_the_agreed_one(self):
        self.assertEqual(set(ledger.TRIGGER_LABELS), {'step:', 'on:', 'approved:', 'pin', 'fix', 'separate', 'friction', 'retro', 'needs:owner',
                                                        # the night watch's signal ticket, labels code writes (carehub ADR-0020, sf#830)
                                                        'night-watch', 'signal',
                                                        # the night watch's: a signal fix not on production (carehub#1238 Q5, sf#898)
                                                        'release-stalled'})

    def test_the_guard_catches_a_new_trigger(self):
        def parse_task(labels):
            return 'ui' in labels, any(l.startswith('prio:') for l in labels)
        self.assertEqual(label_reads(parse_task), ['ui', 'prio:'])

    def test_the_ui_label_decides_nothing(self):
        task = ledger.parse_task('a/b', {'number': 1, 'labels': [{'name': 'step:build'}, {'name': 'ui'}], 'comments': []})
        self.assertFalse(task.ui)


if __name__ == '__main__':
    unittest.main()
