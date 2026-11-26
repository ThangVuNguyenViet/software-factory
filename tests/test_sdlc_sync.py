"""bin/sdlc sync: one generated SDLC page, and a managed AGENTS.md block in every repository that points at it and cannot drift."""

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
    def test_the_committed_workflow_page_matches_sdlc_json(self):
        done = sync('workflow', '--check')
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_every_stage_is_on_the_page_and_in_the_chart(self):
        text = (ROOT / 'sdlc' / 'WORKFLOW.md').read_text()
        for stage in (
            'research',
            'explainer',
            'grill',
            'ticket',
            'wayfinder',
            'trace',
            'start',
            'build',
            'gate',
            'review',
            'ship_command',
            'reviewed',
            'ship',
            'startable',
        ):
            self.assertIn(f'`{stage}`', text)
            self.assertIn(f'  {stage}: ', text)

    def test_the_owner_stops_the_cycle_at_start_and_ship_only(self):
        # Owner, 2026-11-15: two gates, `start <n>` after the research and the ship command after the visual review page.
        cycle = json.loads((ROOT / 'sdlc' / 'sdlc.json').read_text())
        stages = {s['id']: s for s in cycle['stages']}
        self.assertEqual([s['id'] for s in cycle['stages'] if s.get('gate') == 'owner'], ['start', 'ship'])
        self.assertEqual([i for i, s in stages.items() if 'owner' in s['who']], ['start', 'ship'])
        for edge in cycle['transitions']:
            if len(edge) > 2 and 'owner' in edge[2]:
                self.assertIn(edge[0], ('start', 'ship'), edge)
        order = list(stages)
        self.assertLess(order.index('research'), order.index('start'))
        self.assertLess(order.index('review'), order.index('ship'))
        self.assertEqual(
            cycle['paths']['idea']['stages'][:8],
            ['research', 'references', 'explainer', 'grill', 'ticket', 'wayfinder', 'trace', 'start'],
        )
        # The owner's verdicts on a UI ticket's references are given at owner gate 1, not at a third gate (sf#221).
        self.assertEqual((stages['references']['applies'], stages['references']['who']), ('ui', 'agent'))
        self.assertEqual(cycle['paths']['bug']['stages'][0], 'ticket')
        self.assertEqual(set(cycle['gate_start']), {'research', 'references', 'explainer', 'grill', 'wayfinder', 'trace'})
        for gate in ('gate_ready', 'gate_merge'):
            self.assertFalse(set(cycle[gate]) & set(cycle['gate_start']), f'{gate} never asks for a start item')
        text = (ROOT / 'sdlc' / 'WORKFLOW.md').read_text()
        self.assertIn('class start,ship owner', text)
        self.assertIn('start: Owner gate 1, ', text)
        self.assertIn('ship: Owner gate 2, ', text)

    def test_the_review_page_shows_both_diffs_and_the_ship_command(self):
        review = next(s for s in json.loads((ROOT / 'sdlc' / 'sdlc.json').read_text())['stages'] if s['id'] == 'review')
        for words in ('system diff', 'workflow diff', 'statechart', 'terminal ship command'):
            self.assertIn(words, review['artifact'])

    def test_the_rules_say_every_ticket_or_pr_is_a_link(self):
        text = (ROOT / 'sdlc' / 'WORKFLOW.md').read_text()
        self.assertIn('Every ticket or PR an agent mentions is its GitHub link', text)

    def test_write_then_check_and_an_edited_block_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = Path(tmp) / 'AGENTS.md'
            agents.write_text('# AGENTS.md\n\nRead CONTEXT.md first.\n')
            self.assertEqual(sync('check', tmp).returncode, 1)
            self.assertEqual(sync('write', tmp).returncode, 0)
            text = agents.read_text()
            self.assertTrue(text.startswith('# AGENTS.md\n\n<!-- sdlc:begin'))
            self.assertIn('Read CONTEXT.md first.', text)
            self.assertEqual(sync('check', tmp).returncode, 0)
            template = Path(tmp) / '.github' / 'pull_request_template.md'
            self.assertIn('Research:', template.read_text())
            template.write_text('Anything goes\n')
            self.assertIn('pull_request_template', sync('check', tmp).stderr)
            sync('write', tmp)
            self.assertEqual(sync('check', tmp).returncode, 0)
            sync('write', tmp)
            self.assertEqual(agents.read_text(), text, 'a second write changes nothing')
            self.assertIn('Never run', text)
            agents.write_text(text.replace('Never run', 'You may run'))
            done = sync('check', tmp)
            self.assertEqual(done.returncode, 1)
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
    """Owner, 2026-11-26: every PR on every repo (software-factory exempt) has a review artifact and a card, and merges only after the
    person's Merge answer. Each repository's block comes from its `review` field in sdlc/sdlc.json."""

    def test_sdlc_json_gives_every_repo_a_review_mode_and_only_software_factory_is_optional(self):
        repos = {r['slug']: r.get('review') for r in json.loads((ROOT / 'sdlc' / 'sdlc.json').read_text())['repos']}
        self.assertIn('Braise-Lab/nestle-vn', repos)
        self.assertEqual({s for s, mode in repos.items() if mode == 'optional'}, {'ThangVuNguyenViet/software-factory'})
        self.assertTrue(all(mode in ('required', 'optional') for mode in repos.values()), repos)

    def test_a_required_repo_gets_the_review_page_card_and_merge_answer_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = repo(tmp, 'Braise-Lab/nestle-vn')
            self.assertEqual(sync('write', tmp).returncode, 0)
            block = block_of(agents.read_text())
            for words in (
                'review page',
                'before/after slider',
                'archify lifecycle graph',
                'Built on top of',
                'Reuse',
                'three answers',
                'Merge / Send back / Hold',
                "person's Merge answer",
                'reviewed head',
                'Never run `gh pr merge`',
                'draft',
            ):
                self.assertIn(words, block)
            self.assertNotRegex(block.lower(), r'optional|merge (it )?yourself|the owner merges')
            self.assertTrue((Path(tmp) / '.github' / 'pull_request_template.md').exists())
            self.assertEqual(sync('check', tmp).returncode, 0)

    def test_an_unlisted_repo_is_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = repo(tmp, 'ThangVuNguyenViet/baron')
            sync('write', tmp)
            self.assertIn("person's Merge answer", block_of(agents.read_text()))

    def test_software_factory_gets_the_optional_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = repo(tmp, 'ThangVuNguyenViet/software-factory')
            sync('write', tmp)
            block = block_of(agents.read_text())
            for words in ('green test pass', 'review artifact is optional', 'card is still raised'):
                self.assertIn(words, block)
            self.assertNotIn('merge it yourself', block)
            self.assertEqual(sync('check', tmp).returncode, 0)

    def test_check_names_a_stale_merge_yourself_block_in_a_required_repo(self):
        old = (
            '<!-- sdlc:begin (managed by software-factory bin/sdlc-sync; edit sdlc/sdlc.json there, never here) -->\n'
            '## The SDLC is optional (owner, 2026-11-20)\n\n'
            'Work on a branch and open a PR, then merge it yourself (`gh pr merge <n> --merge --delete-branch`) once its tests pass.\n'
            '<!-- sdlc:end -->'
        )
        with tempfile.TemporaryDirectory() as tmp:
            agents = repo(tmp, 'ThangVuNguyenViet/hackathon')
            sync('write', tmp)
            agents.write_text(agents.read_text().replace(block_of(agents.read_text()) + '<!-- sdlc:end -->', old))
            done = sync('check', tmp)
            self.assertEqual(done.returncode, 1)
            self.assertIn('review: required', done.stderr)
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
            self.assertEqual(done.returncode, 1)
            self.assertIn('review: required', done.stderr)


if __name__ == '__main__':
    unittest.main()
