"""pane/batch_page.py (sf#367) draws the batch review page from the PRs' real diffs: a system view of the batch first, then each
PR's diff, collapsed per file, with a one-line verdict. The page is a live file (sf#377); one with no graph runs no script
and loads nothing."""

import re
import sys
import unittest
import unittest.mock
from pathlib import Path
from typing import ClassVar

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
        order = [section.index(x) for x in ('class="graph"', 'class="pairs"', '<details class="diffs"')]
        self.assertEqual(order, sorted(order))
        self.assertIn('<details class="diffs" id="pr-10-diff"><summary>', self.page)  # a UI PR's diff stays collapsed

    def test_a_revised_page_is_badged_and_a_page_with_a_graph_draws_it(self):
        self.assertIn('badge updated', self.page)
        self.assertIn('<pre class="mermaid">flowchart TD', self.page)
        self.assertIn('mermaid', self.page[self.page.index('<script') :])
        self.assertIn('function zoomDiagrams', self.page)

    def test_no_change_tickets_are_listed_and_a_batch_of_only_those_renders(self):
        page = batch_page.render('b-4', '', [], unchanged=[{'ref': 'o/r#5', 'summary': 'already ships in x.ts'}])
        self.assertIn('Already in place', page)
        self.assertIn('already ships in x.ts', page)


class OnePr(unittest.TestCase):
    """The page of ONE PR (owner, 2026-11-26: one page and one decision per PR): its own heading and line, no batch system view or contents."""

    def test_a_single_pr_page_has_its_own_heading_and_no_batch_parts(self):
        page = batch_page.render('', '', [pr(10, CHANGE)], title='#10 Export CSV', lead='Ticket o/r#5. This page shows head abc.')
        self.assertIn('<h1>#10 Export CSV</h1><p class="muted">Ticket o/r#5. This page shows head abc.</p>', page)
        self.assertNotIn('id="system"', page)
        self.assertNotIn('<nav>', page)
        self.assertNotIn('Batch', page)
        self.assertIn('id="pr-10"', page)

    def test_measured_tables_come_after_the_graphs_and_before_the_diff(self):
        graphs = [{'title': 'Flow', 'source': 'flowchart TD\n  a --> b', 'animated': ''}]
        tables = [{'title': 'Cards per PR', 'head': ['PR', 'Before', 'After'], 'rows': [['#383', 2, 1]], 'note': 'Replayed <live>'}]
        pairs = [{'screen': 'inbox', 'before': 'data:image/png;base64,AA', 'after': 'data:image/png;base64,BB'}]
        page = batch_page.render('', '', [pr(10, CHANGE, graphs=graphs, tables=tables, pairs=pairs)], title='#10 X', lead='')
        self.assertIn('<h3>Cards per PR</h3><table><thead><tr><th>PR</th><th>Before</th><th>After</th></tr></thead>', page)
        self.assertIn('<td>#383</td><td>2</td><td>1</td>', page)
        self.assertIn('Replayed &lt;live&gt;', page)
        self.assertLess(page.index('Flow'), page.index('Cards per PR'))
        self.assertLess(page.index('Cards per PR'), page.index('class="diffs"'))


class TextOrUi(unittest.TestCase):
    """Owner, 2026-11-26 (hackathon #1035, an AGENTS.md change): "Screens before and after" and the Now/After slider are only for
    a UI change; a text change shows its diff like a pull request's, open, right after the summary."""

    AGENTS = (
        'diff --git a/AGENTS.md b/AGENTS.md\nindex 1111111..2222222 100644\n--- a/AGENTS.md\n+++ b/AGENTS.md\n'
        '@@ -3,2 +3,2 @@ ## Rules\n keep this\n-Nothing enforces process\n+Review, not gates\n'
    )
    PAIRS: ClassVar[list[dict[str, str]]] = [{'screen': 'inbox', 'before': 'data:image/png;base64,AA', 'after': 'data:image/png;base64,BB'}]

    def test_a_text_only_pr_gets_its_diff_open_after_the_summary_and_no_slider(self):
        graphs = [{'title': 'Flow', 'source': 'flowchart TD\n  a --> b'}]
        page = batch_page.render('', '', [pr(10, self.AGENTS, graphs=graphs)], title='#10 Docs', lead='')
        self.assertIn('data-change="text"', page)
        self.assertIn('<details class="diffs" id="pr-10-diff" open>', page)
        self.assertIn('<details class="file" open><summary><code>AGENTS.md</code>', page)  # the file header, open
        self.assertRegex(page, r'<tr class="del"><td class="ln">4</td><td class="ln"></td><td class="sg">−</td><td>Nothing enforces')
        self.assertRegex(page, r'<tr class="add"><td class="ln"></td><td class="ln">4</td><td class="sg">\+</td><td>Review, not gates')
        self.assertLess(page.index('class="verdict'), page.index('class="diffs"'))
        self.assertLess(page.index('class="diffs"'), page.index('class="graph"'), 'the diff comes before the graphs')
        for ui in ('Screens before and after', 'type="range"', 'class="compare"', 'class="pairs"'):
            self.assertNotIn(ui, page)
        self.assertIsNone(
            batch_page.problem(
                page.replace('<main>', '<main>' + batch_page.sha_line('a' * 40)).replace(
                    '<head>', '<head><meta name="review-key" content="patch=1 inputs=2">'
                ),
                'a' * 40,
            )
        )

    def test_a_large_text_file_still_opens(self):
        big = 'diff --git a/README.md b/README.md\n--- a/README.md\n+++ b/README.md\n@@ -1,0 +1,80 @@\n' + ''.join(
            f'+line {k}\n' for k in range(80)
        )
        page = batch_page.render('', '', [pr(10, big)], title='#10', lead='')
        self.assertIn('<details class="file" open><summary><code>README.md</code>', page)

    def test_a_ui_pr_keeps_its_slider_and_its_collapsed_diff_at_the_end(self):
        page = batch_page.render('', '', [pr(10, CHANGE, pairs=self.PAIRS)], title='#10 UI', lead='')
        self.assertIn('data-change="ui"', page)
        self.assertIn('<h3>Screens before and after</h3>', page)
        self.assertIn('type="range"', page)
        self.assertIn('<details class="diffs" id="pr-10-diff"><summary>', page)
        self.assertLess(page.index('class="pairs"'), page.index('class="diffs"'))

    def test_the_check_accepts_a_text_page_without_a_slider_and_refuses_a_ui_page_without_one(self):
        text = batch_page.render('', '', [pr(10, self.AGENTS)], title='#10', lead='')
        self.assertEqual(batch_page.shape_problems(text), [])
        self.assertEqual(batch_page.missing_sliders(text), [])
        ui = batch_page.render('', '', [pr(11, CHANGE, pairs=self.PAIRS)], title='#11', lead='')
        self.assertEqual(batch_page.shape_problems(ui), [])
        no_slider = ui.replace('type="range"', 'type="hidden"')
        self.assertEqual(batch_page.shape_problems(no_slider), ['#11 changes UI but shows no before/after slider'])
        closed = text.replace('id="pr-10-diff" open>', 'id="pr-10-diff">')
        self.assertEqual(batch_page.shape_problems(closed), ['#10 is a text change but its diff is not open'])

    def test_render_refuses_a_ui_section_without_a_slider(self):
        with (
            unittest.mock.patch.object(batch_page, 'pairs_html', lambda pr: '<div class="pairs"><h3>Screens</h3></div>'),
            self.assertRaises(batch_page.MissingSlider) as raised,
        ):
            batch_page.render('', '', [pr(11, CHANGE, pairs=self.PAIRS)], title='#11', lead='')
        self.assertIn('#11 changes UI but shows no before/after slider', str(raised.exception))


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


REBASED = CHANGE.replace('@@ -10,3 +10,4 @@ def page():', '@@ -42,3 +42,4 @@ def other():').replace(
    'index 1111111..2222222', 'index 5555555..6666666'
)
PNG = bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010806000000') + b'\0' * 16


class BuildOnce(unittest.TestCase):
    """Token retro 2: a page is keyed by the patch-id of its diff and a hash of its inputs, never by its commit. A rebase with the
    same diff reuses it and rewrites only its sha line; a changed diff or changed inputs draw it again."""

    def setUp(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / 'assets'
        (self.folder / 'pairs').mkdir(parents=True)
        (self.folder / 'review.md').write_text('## Spec\n\n- None.\n')
        (self.folder / 'system.md').write_text('## Flow\n\n```mermaid\nflowchart TD\n  A --> B\n```\n')
        (self.folder / 'pairs' / 'home-before.png').write_bytes(PNG)
        (self.folder / 'pairs' / 'home-after.png').write_bytes(PNG + b'after')
        self.out = self.root / 'review.html'
        self.draws = 0

    def build(self, diff=CHANGE, head='a' * 40):
        entry = pr(10, diff, updated=False)
        pairs = [{'screen': 'home', 'before': 'data:image/png;base64,AA', 'after': 'data:image/png;base64,BB'}]

        def draw(stamp):
            self.draws += 1
            return batch_page.render('', '', [dict(entry, pairs=pairs)], title='#10 Export CSV', lead='Ticket o/r#5.', stamp=stamp)

        return batch_page.build_once(self.out, dict(entry, head=head), self.folder, head, draw, {'review': entry['review']})

    def test_a_rebase_with_the_same_diff_reuses_the_page_and_rewrites_only_the_sha_line(self):
        first = self.build()
        before = self.out.read_text()
        again = self.build(REBASED, head='b' * 40)
        after = self.out.read_text()
        self.assertEqual((first['reused'], again['reused'], self.draws), (False, True, 1))
        self.assertEqual(first['patch'], again['patch'], 'line numbers and index lines are not the diff')
        changed = [(x, y) for x, y in zip(before.split('</p>'), after.split('</p>')) if x != y]
        self.assertEqual(len(changed), 1, 'only the sha line moved')
        self.assertIn('data-head="' + 'b' * 40, changed[0][1])
        self.assertEqual(before.replace('a' * 40, 'b' * 40).replace('aaaaaaaaaaaa', 'bbbbbbbbbbbb'), after)
        self.assertIn(f'patch={first["patch"]}', after, 'the patch-id stays in the stamp')
        self.assertEqual(batch_page.stamp_of(after)['head'], 'b' * 40)

    def test_a_changed_diff_draws_the_page_again(self):
        self.build()
        changed = self.build(CHANGE.replace('+    more = 2', '+    more = 3'), head='b' * 40)
        self.assertEqual((changed['reused'], self.draws), (False, 2))
        self.assertIn('<span class="tok-num">3</span>', self.out.read_text())

    def test_changed_inputs_draw_the_page_again(self):
        self.build()
        (self.folder / 'review.md').write_text('## Spec\n\n- Must-Fix: one more.\n')
        self.assertFalse(self.build(head='b' * 40)['reused'], 'review.md changed')
        (self.folder / 'pairs' / 'home-after.png').write_bytes(PNG + b'recaptured')
        self.assertFalse(self.build(head='c' * 40)['reused'], 'a captured image changed')
        (self.folder / 'screens.yaml').write_text('home: /\n')
        self.assertFalse(self.build(head='d' * 40)['reused'], 'screens.yaml changed')
        (self.folder / 'base.json').write_text('{"base": [{"path": "web/"}]}')
        self.assertFalse(self.build(head='e' * 40)['reused'], 'the base reference changed')
        self.assertTrue(self.build(head='f' * 40)['reused'])
        self.assertEqual(self.draws, 5)

    def test_verify_and_the_slider_check_hold_on_a_reused_page(self):
        self.build()
        self.build(REBASED, head='b' * 40)
        page = self.out.read_text()
        self.assertIsNone(batch_page.problem(page, 'b' * 40))
        self.assertIn('type="range"', page)
        self.assertIn('the page shows head aaaaaaaaaaaa, not bbbbbbbbbbbb', batch_page.problem(page.replace('b' * 40, 'a' * 40), 'b' * 40))
        self.assertIn('no review-key stamp', batch_page.problem('<p>by hand</p>'))
        broken = page.replace('type="range"', 'type="text"')
        self.assertIn('no slider: home', batch_page.problem(broken))
        self.out.write_text(broken)
        self.assertFalse(self.build(REBASED, head='c' * 40)['reused'], 'a page that fails the slider check is never reused')
