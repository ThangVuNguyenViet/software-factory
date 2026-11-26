"""A ticket's Base, its reference artifact and the gate before its review page (owner, 2026-11-26), all code: pane/ticket_base.py
reads them, pane/steps/matt-ticket `base`, `reference` and `gate` run them in a real git repo with runpane and gh as fakes, and
pane/batch_page.py draws the reference beside the built screen and the Reuse section."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import batch_page
import review_assets
import ticket_base

STEP = ROOT / 'pane' / 'steps' / 'matt-ticket'
PROFILE = ROOT / 'pane' / 'profiles' / 'sf-matt-ticket.profile.yaml'
ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
PNG = bytes.fromhex(
    '89504e470d0a1a0a0000000d4948445200000001000000010806000000'
    '1f15c4890000000d49444154789c6360f8cf000000030101005b2d7ad20000000049454e44ae426082'
)


def git(folder, *args):
    return subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True, text=True, env={**os.environ, **ENV}).stdout


class Parse(unittest.TestCase):
    def test_a_base_path_and_a_claude_artifact_link(self):
        found = ticket_base.parse('Build the landing.\n\nBase: `web/src/pages/index.astro`, https://claude.ai/public/artifacts/abc-123\n')
        self.assertEqual([(b['value'], b['kind']) for b in found['base']],
                         [('web/src/pages/index.astro', 'path'), ('https://claude.ai/public/artifacts/abc-123', 'url')])  # fmt: skip
        self.assertEqual([r['value'] for r in found['references']], ['https://claude.ai/public/artifacts/abc-123'])

    def test_an_artifact_link_anywhere_in_the_ticket_is_the_reference(self):
        found = ticket_base.parse('Base: web/src\n\nMatch https://claude.ai/artifacts/xyz exactly.')
        self.assertEqual([r['value'] for r in found['references']], ['https://claude.ai/artifacts/xyz'])

    def test_an_image_path_in_the_body_is_the_reference(self):
        found = ticket_base.parse('Base: web/\n\nThe hero must look like docs/design/hero.png on desktop.')
        self.assertEqual([(r['value'], r['kind']) for r in found['references']], [('docs/design/hero.png', 'image')])

    def test_a_published_page_on_a_reference_line(self):
        found = ticket_base.parse('Base: web/\nReference: https://baron.example.com/menu\n')
        self.assertEqual([r['value'] for r in found['references']], ['https://baron.example.com/menu'])

    def test_no_base_and_no_reference(self):
        found = ticket_base.parse('Fix the timeout in https://github.com/o/r/issues/12.\n')
        self.assertEqual((found['base'], found['references']), ([], []))

    def test_base_none_says_why(self):
        found = ticket_base.parse('Base: none (new: the first service in this repo)\n')
        self.assertEqual(found['base'], [])
        self.assertEqual(found['none'], 'the first service in this repo')

    def test_a_rewrite_reason_line(self):
        self.assertEqual(ticket_base.parse('**Rewrite reason:** the old page was static HTML\n')['rewrite_reason'],
                         'the old page was static HTML')  # fmt: skip


class Fixture(unittest.TestCase):
    """A repo whose main has a small Base: web/page.html (10 lines) and web/site.css (10 lines)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        git(self.repo, 'init', '-q', '-b', 'main')
        self.write('ship.json', json.dumps({'steps': [], 'ui': {'globs': ['web/**']}}))
        self.write('web/page.html', ''.join(f'<p>line {n}</p>\n' for n in range(10)))
        self.write('web/site.css', ''.join(f'.c{n} {{ color: red }}\n' for n in range(10)))
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'base')
        git(self.repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        git(self.repo, 'checkout', '-qb', 'ticket')
        self.base = git(self.repo, 'rev-parse', 'HEAD').strip()
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, message='change'):
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', message)

    def extend(self):
        """Builds on the Base: one line replaced, three added."""
        lines = (self.repo / 'web/page.html').read_text().splitlines(True)
        lines[3] = '<p>changed</p>\n'
        self.write('web/page.html', ''.join(lines) + '<p>a</p>\n<p>b</p>\n<p>c</p>\n')
        self.commit()

    def rewrite(self):
        """Replaces the Base: both files rewritten from scratch."""
        self.write('web/page.html', '<main>new</main>\n')
        self.write('web/site.css', 'main { display: grid }\n')
        self.commit()


class Measure(Fixture):
    def test_a_change_that_builds_on_the_base_keeps_most_of_it(self):
        self.extend()
        found = ticket_base.measure(self.repo, self.base, ['web'])
        self.assertEqual((found['base_lines'], found['deleted'], found['kept'], found['new']), (20, 1, 19, 4))
        self.assertEqual(found['share'], 0.05)

    def test_a_rewrite_deletes_or_replaces_all_of_it(self):
        self.rewrite()
        found = ticket_base.measure(self.repo, self.base, ['web/page.html', 'web/site.css'])
        self.assertEqual((found['base_lines'], found['deleted'], found['share']), (20, 20, 1.0))

    def test_only_source_files_count(self):
        self.write('web/notes.md', 'x\n' * 50)
        self.commit()
        self.assertEqual(ticket_base.measure(self.repo, git(self.repo, 'rev-parse', 'HEAD').strip(), ['web'])['base_lines'], 20)


class Verdict(Fixture):
    def reuse(self, share):
        return {'base_lines': 20, 'deleted': int(20 * share), 'kept': 20 - int(20 * share), 'new': 5, 'share': share}

    def test_a_rewrite_over_the_limit_without_a_reason_fails(self):
        problems = ticket_base.verdict({'base': [{'value': 'web'}]}, self.scratch, self.reuse(0.9), 0.5, '')
        self.assertEqual(len(problems), 1)
        self.assertIn('Rewrite reason:', problems[0])

    def test_a_rewrite_with_a_reason_passes(self):
        self.assertEqual(
            ticket_base.verdict({'base': [{'value': 'web'}]}, self.scratch, self.reuse(0.9), 0.5, 'Astro needs a new shell'), []
        )

    def test_a_change_under_the_limit_passes(self):
        self.assertEqual(ticket_base.verdict({'base': [{'value': 'web'}]}, self.scratch, self.reuse(0.2), 0.5, ''), [])

    def test_no_reference_skips_the_drift_check(self):
        self.assertEqual(ticket_base.verdict({'references': []}, self.scratch), [])

    def side_by_side(self, items):
        (self.scratch / 'reference').mkdir()
        (self.scratch / 'built').mkdir()
        for folder in ('reference', 'built'):
            (self.scratch / folder / 'landing.png').write_bytes(PNG)
        (self.scratch / 'drift.json').write_text(json.dumps({'items': items}))
        return {'references': [{'value': 'https://claude.ai/artifacts/x', 'kind': 'url'}]}

    def test_an_open_drift_item_blocks(self):
        base = self.side_by_side([{'where': 'hero', 'width': 1440, 'what': 'the headline is left-aligned', 'status': 'open'}])
        self.assertEqual(ticket_base.verdict(base, self.scratch), ['drift: hero at 1440: the headline is left-aligned'])

    def test_fixed_drift_passes(self):
        base = self.side_by_side([{'where': 'hero', 'what': 'headline', 'status': 'fixed'}])
        self.assertEqual(ticket_base.verdict(base, self.scratch), [])

    def test_a_missing_drift_list_or_built_screen_blocks(self):
        base = self.side_by_side([])
        (self.scratch / 'drift.json').unlink()
        (self.scratch / 'built' / 'landing.png').unlink()
        problems = ticket_base.verdict(base, self.scratch)
        self.assertTrue(any('no built screen' in p for p in problems), problems)
        self.assertTrue(any('drift.json' in p for p in problems), problems)

    def test_a_change_that_is_not_ui_skips_the_reference(self):
        base = self.side_by_side([{'what': 'x', 'status': 'open'}])
        self.assertEqual(ticket_base.verdict(base, self.scratch, ui=False), [])


class Steps(Fixture):
    """The steps as the profile runs them, with runpane reporting this run's request and gh reading the issue and the PR."""

    def setUp(self):
        super().setUp()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.state = self.root / 'state.json'
        self.set(prompt='web-landing: build it.\nBase: web/page.html, web/site.css')
        for name in ('runpane', 'gh'):
            (self.bin / name).write_text(f'#!{sys.executable}\n' + FAKE[name])
            (self.bin / name).chmod(0o755)
        chrome = self.bin / 'chrome'
        chrome.write_text(f'#!{sys.executable}\nimport sys\nopen(sys.argv[2], "wb").write({PNG!r})\n')
        chrome.chmod(0o755)

    def set(self, **values):
        current = json.loads(self.state.read_text()) if self.state.is_file() else {}
        self.state.write_text(json.dumps({**current, **values}))

    def step(self, name):
        env = {**os.environ, 'PANE_WORKSPACE_PATH': str(self.repo), 'PANE_SCRATCH_DIR': str(self.scratch), 'PANE_SESSION_ID': 'p1',
               'PANE_RUNPANE_BIN': str(self.bin / 'runpane'), 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state),
               'MATT_TICKET_CHROME': str(self.bin / 'chrome'), 'HOME': str(self.root)}  # fmt: skip
        return subprocess.run([str(STEP), name], capture_output=True, text=True, env=env, cwd=self.repo, check=False)

    def test_a_base_in_the_repo_passes_and_is_recorded(self):
        done = self.step('base')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        record = json.loads((self.scratch / 'base.json').read_text())
        self.assertEqual([(b['path'], b['where']) for b in record['base']], [('web/page.html', 'repo'), ('web/site.css', 'repo')])

    def test_a_ticket_without_a_base_is_blocked_with_the_reason(self):
        self.set(prompt='web-landing: build it.')
        done = self.step('base')
        self.assertEqual(done.returncode, 1)
        self.assertIn('no `Base:` line', (self.scratch / 'base.md').read_text())

    def test_the_base_line_of_the_issue_the_request_names_counts(self):
        self.set(prompt='o/r#76: build it.\nBatch: b\nMember: o/r#76', issue={'title': 'Shell', 'body': 'Base: web/site.css\n'})
        done = self.step('base')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_base_path_that_cannot_be_read_is_blocked(self):
        self.set(prompt='t: build it.\nBase: web/gone.html')
        self.assertEqual(self.step('base').returncode, 1)
        self.assertIn('web/gone.html cannot be read', (self.scratch / 'base.md').read_text())

    def test_a_base_outside_the_repo_is_copied_in_and_committed(self):
        outside = self.root / 'baron-work' / 'proto'
        outside.mkdir(parents=True)
        (outside / 'index.html').write_text('<h1>proto</h1>\n')
        self.set(prompt='t: build it.\nBase: ~/baron-work/proto')
        done = self.step('base')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual((self.repo / 'docs/base/proto/index.html').read_text(), '<h1>proto</h1>\n')
        self.assertIn('docs/base/proto/index.html', git(self.repo, 'show', '--name-only', 'HEAD'))
        record = json.loads((self.scratch / 'base.json').read_text())
        self.assertEqual(record['base'][0]['where'], 'copied')
        self.assertIn('copied into the repository', (self.scratch / 'sent-back.md').read_text())

    def test_base_none_with_a_reason_and_a_fix_both_pass(self):
        self.set(prompt='t: build it.\nBase: none (new: the first page of a new app)')
        self.assertEqual(self.step('base').returncode, 0)
        self.set(prompt='t: fix it.\nPR: #12 (check out its branch with gh pr checkout 12)')
        self.assertEqual(self.step('base').returncode, 0)

    def test_no_reference_skips_capture_and_gate_behaves_as_today(self):
        self.step('base')
        self.extend()
        self.assertEqual(self.step('reference').returncode, 0)
        self.assertFalse((self.scratch / 'reference').exists())
        done = self.step('gate')
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(json.loads((self.scratch / 'base.json').read_text())['reuse']['kept'], 19)

    def test_a_rewrite_of_the_base_fails_the_gate_until_the_pr_says_why(self):
        self.step('base')
        self.rewrite()
        done = self.step('gate')
        self.assertEqual(done.returncode, 1)
        self.assertIn('Rewrite reason:', (self.scratch / 'gate.md').read_text())
        self.assertIn('Rewrite reason:', (self.scratch / 'sent-back.md').read_text())
        self.set(pr_body='Closes #76\n\nRewrite reason: the Base was static HTML; the shell is Astro now.')
        self.assertEqual(self.step('gate').returncode, 0)
        self.assertFalse((self.scratch / 'sent-back.md').exists())

    def test_an_artifact_reference_is_captured_at_both_widths_and_open_drift_sends_it_back(self):
        self.set(prompt='t: build it.\nBase: web/page.html, https://claude.ai/public/artifacts/abc')
        self.step('base')
        self.extend()
        done = self.step('reference')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(sorted(p.name for p in (self.scratch / 'reference').iterdir()),
                         ['claude-ai-public-artifacts-abc-phone.png', 'claude-ai-public-artifacts-abc.png'])  # fmt: skip
        (self.scratch / 'built').mkdir()
        for name in ('claude-ai-public-artifacts-abc.png', 'claude-ai-public-artifacts-abc-phone.png'):
            (self.scratch / 'built' / name).write_bytes(PNG)
        (self.scratch / 'drift.json').write_text(json.dumps({'items': [{'where': 'nav', 'width': 390, 'what': 'no burger menu'}]}))
        done = self.step('gate')
        self.assertEqual(done.returncode, 1)
        self.assertIn('drift: nav at 390: no burger menu', (self.scratch / 'sent-back.md').read_text())
        (self.scratch / 'drift.json').write_text(json.dumps({'items': [{'where': 'nav', 'what': 'no burger menu', 'status': 'fixed'}]}))
        self.assertEqual(self.step('gate').returncode, 0)

    def test_a_committed_reference_image_is_copied(self):
        self.write('docs/design/hero.png', '')
        (self.repo / 'docs/design/hero.png').write_bytes(PNG)
        self.set(prompt='t: build it.\nBase: web/page.html\n\nMatch docs/design/hero.png.')
        self.step('base')
        self.assertEqual(self.step('reference').returncode, 0)
        self.assertEqual((self.scratch / 'reference' / 'hero.png').read_bytes(), PNG)


FAKE = {
    'runpane': (
        'import json, os, sys\n'
        "state = json.load(open(os.environ['FAKE_STATE']))\n"
        "if sys.argv[1:3] == ['profiles', 'runs']:\n"
        "    print(json.dumps({'runs': [{'id': 'r1', 'paneId': 'p1', 'state': 'running', 'prompt': state['prompt']}]}))\n"
    ),
    'gh': (
        'import json, os, sys\n'
        "state = json.load(open(os.environ['FAKE_STATE']))\n"
        "if sys.argv[1:3] == ['issue', 'view'] and state.get('issue'):\n"
        "    print(json.dumps(state['issue']))\n"
        "elif sys.argv[1:3] == ['pr', 'view'] and 'pr_body' in state:\n"
        "    print(json.dumps({'body': state['pr_body']}))\n"
        'else:\n'
        '    sys.exit(1)\n'
    ),
}


class Page(unittest.TestCase):
    PR: ClassVar[dict] = {'number': 9, 'url': 'https://github.com/o/r/pull/9', 'title': 'Landing', 'ref': 'o/r#76', 'head': 'a' * 40,
          'review': '## Spec\n\n- None.', 'diff': ''}  # fmt: skip

    def test_the_reference_is_left_the_built_screen_right_and_the_drift_list_under_them(self):
        reference = {'shots': [{'name': 'landing', 'reference': 'data:ref', 'built': 'data:built'}],
                     'drift': [{'where': 'hero', 'width': 1440, 'what': 'serif headline', 'status': 'open'},
                               {'where': 'footer', 'what': 'missing address', 'status': 'fixed'}]}  # fmt: skip
        page = batch_page.render('', '', [dict(self.PR, reference=reference)], title='#9 Landing', lead='')
        self.assertLess(page.index('landing: reference'), page.index('landing: built'))
        self.assertLess(page.index('landing: built'), page.index('serif headline'))
        self.assertIn('Drift: 1 open', page)
        self.assertIn('<li class="fixed">', page)

    def test_the_reuse_section_names_the_base_counts_lines_and_flags_a_rewrite(self):
        reuse = {'base': [{'value': '~/baron-work/proto', 'path': 'docs/base/proto', 'where': 'copied'}], 'max_rewrite': 0.5,
                 'rewrite_reason': '', 'numbers': {'base_lines': 200, 'kept': 20, 'deleted': 180, 'new': 1944, 'share': 0.9}}  # fmt: skip
        page = batch_page.render('', '', [dict(self.PR, reuse=reuse)], title='#9 Landing', lead='')
        self.assertIn('<h3>Reuse</h3>', page)
        self.assertIn('docs/base/proto</code> (copied in)', page)
        self.assertIn('180 (90%)', page)
        self.assertIn('1944', page)
        self.assertIn('No "Rewrite reason:" line', page)
        reuse['rewrite_reason'] = 'new framework'
        self.assertIn('Rewrite reason: new framework', batch_page.render('', '', [dict(self.PR, reuse=reuse)], title='t', lead=''))

    def test_a_pr_with_neither_has_no_reference_or_reuse_section(self):
        page = batch_page.render('', '', [self.PR], title='#9 Landing', lead='')
        self.assertNotIn('Reference beside', page)
        self.assertNotIn('<h3>Reuse</h3>', page)

    def test_review_assets_loads_the_reference_the_built_screen_and_the_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for sub in ('reference', 'built'):
                (folder / sub).mkdir()
                (folder / sub / 'landing.png').write_bytes(PNG)
            (folder / 'drift.json').write_text(json.dumps({'items': [{'what': 'x'}]}))
            (folder / 'base.json').write_text(json.dumps({'base': [{'value': 'web'}], 'reuse': {'base_lines': 3}}))
            loaded = review_assets.load(folder)
        self.assertEqual(loaded['reference']['shots'][0]['name'], 'landing')
        self.assertTrue(loaded['reference']['shots'][0]['built'].startswith('data:image/png'))
        self.assertEqual(loaded['reuse']['numbers'], {'base_lines': 3})


class Profile(unittest.TestCase):
    text = PROFILE.read_text()

    def test_the_run_starts_by_reading_the_base_and_the_gate_stands_before_ready(self):
        flow = self.text.split('\nflow:')[1].split('\nsamples:')[0]
        self.assertIn('start: base', flow)
        # Findings and a failed gate go back to the build through the loop guard (pane/steps/loop-guard, sf#386).
        self.assertIn('outcomes: { approved: gate, findings: again }', flow)
        self.assertIn('outcomes: { passed: ready, failed: again }', flow)
        self.assertIn('outcomes: { next round: build, limit reached: end }', flow)
        self.assertIn('outcomes: { ui: reference, plain: review }', flow)
        self.assertNotIn('approved: ready', flow)

    def test_the_version_is_bumped(self):
        self.assertIn('version: 0.6.0', self.text)


if __name__ == '__main__':
    unittest.main()
