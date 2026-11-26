"""pane/batch_page.py (sf#367) draws the batch review page from the PRs' real diffs: a system view of the batch first, then each
PR's diff, collapsed per file, with a one-line verdict. The page is a live file (sf#377); one with no graph runs no script
and loads nothing."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pane'))
import batch_page

CHANGE = """diff --git a/pane/steps/matt-batch b/pane/steps/matt-batch
index 1111111..2222222 100755
--- a/pane/steps/matt-batch
+++ b/pane/steps/matt-batch
@@ -10,3 +10,4 @@ def page():
     keep = 1
-    old = 'x'  # gone
+    new = "<b>"
+    more = 2
diff --git a/pane/batch_page.py b/pane/batch_page.py
new file mode 100644
index 0000000..3333333
--- /dev/null
+++ b/pane/batch_page.py
@@ -0,0 +1,2 @@
+def render():
+    return 1
"""

REMOVAL = """diff --git a/libexec/old-tool b/libexec/old-tool
deleted file mode 100755
index 4444444..0000000
--- a/libexec/old-tool
+++ /dev/null
@@ -1,3 +0,0 @@
-#!/bin/sh
-echo old
-exit 0
diff --git a/README.md b/README.md
index 5555555..6666666 100644
--- a/README.md
+++ b/README.md
@@ -1,2 +1,1 @@
 # Title
-a line about old-tool
"""


def pr(number, diff, **extra):
    return {'number': number, 'url': f'https://github.com/o/r/pull/{number}', 'title': f'Change {number}', 'ref': f'o/r#{number}',
            'head': f'{number}' * 40, 'summary': 'Built it test-first', 'review': '## Spec\n\n- None.', 'diff': diff,
            'conflicts': False, **extra}  # fmt: skip


class ParseDiff(unittest.TestCase):
    def test_each_file_has_its_path_status_and_counts(self):
        files = batch_page.parse_diff(CHANGE + REMOVAL)
        self.assertEqual(
            [(f['path'], f['status'], f['additions'], f['deletions']) for f in files],
            [('pane/steps/matt-batch', 'modified', 2, 1), ('pane/batch_page.py', 'added', 2, 0),
             ('libexec/old-tool', 'deleted', 0, 3), ('README.md', 'modified', 0, 1)],
        )  # fmt: skip

    def test_a_rename_keeps_its_new_path(self):
        diff = 'diff --git a/a/x.py b/b/y.py\nsimilarity index 100%\nrename from a/x.py\nrename to b/y.py\n'
        (file,) = batch_page.parse_diff(diff)
        self.assertEqual((file['path'], file['status'], file['old_path']), ('b/y.py', 'renamed', 'a/x.py'))

    def test_modules_are_the_first_two_folders(self):
        self.assertEqual(batch_page.module('pane/steps/matt-batch'), 'pane/steps')
        self.assertEqual(batch_page.module('pane/batch_page.py'), 'pane')
        self.assertEqual(batch_page.module('README.md'), '(root)')


class Verdict(unittest.TestCase):
    def test_a_review_without_must_fix_is_approved(self):
        self.assertEqual(batch_page.must_fix('## Standards\n\n- None.\n\n## Spec\n\n- Every criterion holds.'), [])

    def test_the_must_fix_items_are_the_verdict(self):
        review = '## Spec\n\n- Must-Fix: a late timeout can answer twice.\n- Nice to have: a log line.\n\n## Standards\n\n* **Must-Fix**: leaks a client'
        self.assertEqual(batch_page.must_fix(review), ['a late timeout can answer twice.', 'leaks a client'])

    def test_must_fix_none_is_approved(self):
        for review in ('- Must-Fix: none', '- **Must-Fix (none)**', '* **Must-Fix:** None.', '- Must-Fix: nothing', '- Must-Fix: n/a',
                       '## Must-Fix\n\nNone.\n\n## Standards\n\n- a judgement call', '## Must-Fix\n\n- None\n', '- Must-Fix: 0',
                       '**Must-Fix**: none found'):  # fmt: skip
            self.assertEqual(batch_page.must_fix(review), [], review)

    def test_must_fix_none_then_the_items_it_resolved_is_approved(self):
        # baron #91: "Must-Fix" said None, then listed what the round resolved; those are not must-fix items.
        for review in (
            '## Must-Fix\n\nNone. Both earlier items are resolved:\n\n- the timeout\n- the leak\n',
            '### Must-Fix\nNone.\n\n- resolved: the timeout\n',
            '**Must-Fix**\n\nNone; resolved since the last round:\n- a\n- b\n',
            '- Must-Fix:\n  - None.\n  - resolved: the leak\n',
        ):
            self.assertEqual(batch_page.must_fix(review), [], review)
        later = '## Must-Fix\n\nNone. Resolved:\n\n- a\n\n## Spec\n\n- Must-Fix: a late timeout answers twice'
        self.assertEqual(batch_page.must_fix(later), ['a late timeout answers twice'], 'a later real item still counts')

    def test_the_list_under_a_must_fix_heading_is_the_verdict(self):
        review = (
            '# Review\n\n## Must-Fix\n\n1. **`must_fix` is wrong** (`pane/batch_page.py`).\n   More about it.\n'
            '   - a sub point\n2. Leaks a client.\n\n## Standards\n\n- **Duplicated Code**: grill-cards.\n'
        )
        self.assertEqual(batch_page.must_fix(review), ['**`must_fix` is wrong** (`pane/batch_page.py`).', 'Leaks a client.'])

    def test_the_list_under_a_must_fix_label_is_the_verdict(self):
        review = '## Spec\n\n- **Must-Fix (2)**:\n  - a late timeout can answer twice\n  - leaks a client\n- Nice to have: a log line.'
        self.assertEqual(batch_page.must_fix(review), ['a late timeout can answer twice', 'leaks a client'])
        bold = '**Must-Fix**\n\n- the timeout\n\n**Nice to have**\n\n- a log line'
        self.assertEqual(batch_page.must_fix(bold), ['the timeout'])

    def test_prose_that_mentions_must_fix_is_not_an_item(self):
        self.assertEqual(batch_page.must_fix('Summary: Spec has 0 Must-Fix items; must-fix: nothing to report.'), [])


class Live(unittest.TestCase):
    """The page is a live file (sf#377): graphs first, then the screens, then the diff collapsed; an updated badge on a revised PR."""

    def setUp(self):
        graphs = [{'title': 'What changes', 'source': 'flowchart TD\n  A --> B'}]
        pairs = [{'screen': 'inbox', 'before': 'data:image/png;base64,AA', 'after': 'data:image/png;base64,BB'}]
        self.page = batch_page.render(
            'b-3', '', [pr(10, CHANGE, graphs=graphs, pairs=pairs, updated=True)], zoom_js='function zoomDiagrams(){}'
        )

    def test_graphs_then_screens_then_the_collapsed_diff(self):
        section = self.page[self.page.index('id="pr-10"') :]
        order = [section.index(x) for x in ('class="graph"', 'class="pairs"', '<details class="diffs">')]
        self.assertEqual(order, sorted(order))
        self.assertNotIn('<details class="diffs" open', self.page)

    def test_a_revised_page_is_badged_and_a_page_with_a_graph_draws_it(self):
        self.assertIn('badge updated', self.page)
        self.assertIn('<pre class="mermaid">flowchart TD', self.page)
        self.assertIn('mermaid', self.page[self.page.index('<script') :])
        self.assertIn('function zoomDiagrams', self.page)

    def test_no_change_tickets_are_listed_and_a_batch_of_only_those_renders(self):
        page = batch_page.render('b-4', '', [], unchanged=[{'ref': 'o/r#5', 'summary': 'already ships in x.ts'}])
        self.assertIn('Already in place', page)
        self.assertIn('already ships in x.ts', page)


class ChangeKey(unittest.TestCase):
    def test_a_rebase_keeps_the_key_and_a_ci_only_file_does_not_change_it(self):
        moved = CHANGE.replace('@@ -10,3 +10,4 @@', '@@ -40,3 +40,4 @@').replace('1111111..2222222', '9999999..8888888')
        ci = 'diff --git a/.github/workflows/x.yml b/.github/workflows/x.yml\n--- a/.github/workflows/x.yml\n+++ b/.github/workflows/x.yml\n@@ -1 +1 @@\n-a\n+b\n'
        self.assertEqual(batch_page.change_key(CHANGE), batch_page.change_key(moved))
        self.assertEqual(batch_page.change_key(CHANGE), batch_page.change_key(CHANGE + ci))

    def test_a_changed_line_changes_the_key(self):
        self.assertNotEqual(batch_page.change_key(CHANGE), batch_page.change_key(CHANGE.replace('more = 2', 'more = 3')))


class Page(unittest.TestCase):
    def setUp(self):
        self.page = batch_page.render(
            'b-1', '#401', [pr(10, CHANGE), pr(11, REMOVAL, conflicts=True, review='- Must-Fix: keep the README line')]
        )

    def test_the_page_runs_no_script_and_loads_nothing(self):
        self.assertNotIn('<script', self.page.lower())
        self.assertIsNone(re.search(r'(src|href)="https?://(?!github\.com/o/r/pull/)', self.page))

    def test_the_system_view_comes_before_the_diffs(self):
        system, diffs = self.page.index('id="system"'), self.page.index('id="pr-10"')
        self.assertLess(system, diffs)
        self.assertIn('<svg', self.page[system:diffs])
        for module in ('pane/steps', 'pane', 'libexec', '(root)'):
            self.assertIn(f'>{module}<', self.page[system:diffs])

    def test_each_pr_shows_its_real_diff_escaped_and_collapsed_per_file(self):
        section = self.page[self.page.index('id="pr-10"') : self.page.index('id="pr-11"')]
        self.assertEqual(section.count('<details class="file"'), 2)
        self.assertIn('pane/steps/matt-batch', section)
        self.assertIn('&lt;b&gt;', section)
        self.assertNotIn('"<b>"', section)
        self.assertRegex(section, r'class="del"[^>]*>.*old')
        self.assertRegex(section, r'class="add"[^>]*>.*more')
        self.assertIn('class="tok-com"', section)

    def test_a_pr_that_only_removes_is_summarised_by_file(self):
        section = self.page[self.page.index('id="pr-11"') :]
        self.assertIn('Only removes', section)
        self.assertIn('libexec/old-tool', section)
        self.assertNotIn('echo old', section)

    def test_the_verdict_is_one_line_per_pr(self):
        self.assertIn('Approved', self.page[self.page.index('id="pr-10"') : self.page.index('id="pr-11"')])
        self.assertIn('Must-Fix: keep the README line', self.page[self.page.index('id="pr-11"') :])

    def test_a_pr_that_conflicts_with_main_says_so(self):
        self.assertIn('Conflicts with main', self.page[self.page.index('id="pr-11"') :])
        self.assertNotIn('Conflicts with main', self.page[self.page.index('id="pr-10"') : self.page.index('id="pr-11"')])

    def test_an_apostrophe_in_prose_is_not_a_string(self):
        self.assertEqual(batch_page.highlight("# the batch's diff", 'a.yaml'), '<span class="tok-com"># the batch&#x27;s diff</span>')
        self.assertEqual(batch_page.highlight("description: the batch's diff", 'a.yaml'), 'description: the batch&#x27;s diff')
        self.assertIn('<span class="tok-str">&#x27;x&#x27;</span>', batch_page.highlight("a = 'x'", 'a.py'))

    def test_a_long_file_is_cut_with_how_much_is_left(self):
        body = ''.join(f'+line {n}\n' for n in range(batch_page.FILE_LINES + 50))
        diff = f'diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -0,0 +1,{batch_page.FILE_LINES + 50} @@\n{body}'
        page = batch_page.render('b-2', '', [pr(12, diff)])
        self.assertIn('51 more lines', page)  # the hunk header is a row too
        self.assertNotIn(f'line {batch_page.FILE_LINES + 49}<', page)


if __name__ == '__main__':
    unittest.main()
