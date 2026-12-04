"""bin/sdlc sync: the managed AGENTS.md block (sdlc/merge-checks.json) in every repository, which cannot drift."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYNC = ROOT / 'libexec' / 'sdlc-sync'


def sync(*args, cwd=None):
    return subprocess.run([str(SYNC), *args], capture_output=True, text=True, cwd=cwd, check=False)


class SdlcSync(unittest.TestCase):
    def test_write_then_check_and_an_edited_block_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = Path(tmp) / 'AGENTS.md'
            agents.write_text('# AGENTS.md\n\nRead CONTEXT.md first.\n')
            self.assertEqual(sync('check', tmp).returncode, 0)  # advisory since 2026-12-03 (owner): warns, exits 0
            self.assertEqual(sync('write', tmp).returncode, 0)
            text = agents.read_text()
            self.assertTrue(text.startswith('# AGENTS.md\n\n<!-- sdlc:begin'))
            self.assertIn('Read CONTEXT.md first.', text)
            self.assertEqual(sync('check', tmp).returncode, 0)
            template = Path(tmp) / '.github' / 'pull_request_template.md'
            self.assertIn('Review page:', template.read_text())
            template.write_text('Anything goes\n')
            self.assertIn('pull_request_template', sync('check', tmp).stderr)
            sync('write', tmp)
            self.assertEqual(sync('check', tmp).returncode, 0)
            sync('write', tmp)
            self.assertEqual(agents.read_text(), text, 'a second write changes nothing')
            self.assertIn('Never run', text)
            agents.write_text(text.replace('Never run', 'You may run'))
            done = sync('check', tmp)
            self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner): warns, exits 0
            self.assertIn('edited', done.stderr)

    def test_this_repository_carries_the_block(self):
        self.assertEqual(sync('check', str(ROOT)).returncode, 0)


def repo(tmp, remote=None):
    """A git checkout at tmp whose origin is `remote` (an OWNER/NAME), or none."""
    subprocess.run(['git', 'init', '-q', tmp], check=True)
    if remote:
        subprocess.run(['git', '-C', tmp, 'remote', 'add', 'origin', f'git@github.com:{remote}.git'], check=True)
    (Path(tmp) / 'AGENTS.md').write_text('# AGENTS.md\n\nRead CONTEXT.md first.\n')
    return Path(tmp) / 'AGENTS.md'


def block_of(text):
    return text[text.index('<!-- sdlc:begin') : text.index('<!-- sdlc:end -->')]


class ReviewMode(unittest.TestCase):
    """Owner, 2026-11-26: every PR on every repo (software-factory has no Merge gate) has a review artifact and a card, and merges only after the
    person's Merge answer. Each repository's block comes from its `review` field in sdlc/merge-checks.json."""

    def test_sdlc_json_gives_every_repo_a_review_mode_and_only_software_factory_is_own_merge(self):
        repos = {r['slug']: r.get('review') for r in json.loads((ROOT / 'sdlc' / 'merge-checks.json').read_text())['repos']}
        self.assertIn('Braise-Lab/nestle-vn', repos)
        self.assertEqual(repos.get('ThangVuNguyenViet/baron'), 'required')
        self.assertEqual({s for s, mode in repos.items() if mode == 'own-merge'}, {'ThangVuNguyenViet/software-factory'})
        self.assertTrue(all(mode in ('required', 'own-merge') for mode in repos.values()), repos)

    def test_a_required_repo_gets_the_review_page_card_and_merge_answer_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = repo(tmp, 'Braise-Lab/nestle-vn')
            self.assertEqual(sync('write', tmp).returncode, 0)
            block = block_of(agents.read_text())
            for words in (
                'review page',
                '/batch-grill-me',
                '/to-spec',
                '/implement',
                '/review-artifact',
                '~/review-staging/<repo>-pr-<n>/',
                'worker_done',
                'Needs-you card',
                'nothing blocks a merge',
                'orca orchestration gate-create',
                '["Merge","Send back","Hold"]',
                "person's Merge",
                'for that head',
                'local/gate',
                'Never run `gh pr merge`',
                'draft',
            ):
                self.assertIn(words, block)
            self.assertNotRegex(block.lower(), r'optional|merge (it )?yourself|the owner merges')
            self.assertNotRegex(
                block,
                r'refuse|sdlc-check|bin/sdlc check',
                'no claimed refusal and no script a repository does not carry (owner, 2026-12-04)',
            )
            self.assertTrue((Path(tmp) / '.github' / 'pull_request_template.md').exists())
            self.assertEqual(sync('check', tmp).returncode, 0)

    def test_an_unlisted_repo_is_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = repo(tmp, 'ThangVuNguyenViet/not-listed')
            sync('write', tmp)
            self.assertIn("person's Merge", block_of(agents.read_text()))

    def test_software_factory_gets_the_own_merge_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = repo(tmp, 'ThangVuNguyenViet/software-factory')
            sync('write', tmp)
            block = block_of(agents.read_text())
            for words in (
                'green test pass',
                'review page',
                '/review-artifact',
                '~/review-staging/<repo>-pr-<n>/',
                'worker_done',
                'STUB',
                'nothing blocks a merge',
            ):
                self.assertIn(words, block)
            self.assertNotIn('merge it yourself', block)
            self.assertNotRegex(block.lower(), r'optional|exempt')
            self.assertEqual(sync('check', tmp).returncode, 0)

    def test_check_names_a_stale_merge_yourself_block_in_a_required_repo(self):
        old = (
            '<!-- sdlc:begin (managed by software-factory bin/sdlc-sync; edit sdlc/merge-checks.json there, never here) -->\n'
            '## The SDLC is optional (owner, 2026-11-20)\n\n'
            'Work on a branch and open a PR, then merge it yourself (`gh pr merge <n> --merge --delete-branch`) once its tests pass.\n'
            '<!-- sdlc:end -->'
        )
        with tempfile.TemporaryDirectory() as tmp:
            agents = repo(tmp, 'ThangVuNguyenViet/hackathon')
            sync('write', tmp)
            agents.write_text(agents.read_text().replace(block_of(agents.read_text()) + '<!-- sdlc:end -->', old))
            done = sync('check', tmp)
            self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner): warns, exits 0
            self.assertIn('sdlc sync write', done.stderr)
            sync('write', tmp)
            self.assertEqual(sync('check', tmp).returncode, 0, 'write replaces the stale block')

    def test_the_software_factory_block_does_not_pass_in_a_required_repo(self):
        with tempfile.TemporaryDirectory() as sf, tempfile.TemporaryDirectory() as hack:
            optional = repo(sf, 'ThangVuNguyenViet/software-factory')
            sync('write', sf)
            agents = repo(hack, 'ThangVuNguyenViet/hackathon')
            sync('write', hack)
            agents.write_text(optional.read_text())
            done = sync('check', hack)
            self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner): warns, exits 0
            self.assertIn('sdlc sync write', done.stderr)


if __name__ == '__main__':
    unittest.main()
