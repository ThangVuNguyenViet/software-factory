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

    def test_write_then_check_names_drift_as_a_note_and_never_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = Path(tmp) / 'AGENTS.md'
            agents.write_text('# AGENTS.md\n\nRead CONTEXT.md first.\n')
            missing = sync('check', tmp)
            self.assertEqual(missing.returncode, 0, 'a note, never a failure')
            self.assertIn('no SDLC block', missing.stderr)
            self.assertEqual(sync('write', tmp).returncode, 0)
            text = agents.read_text()
            self.assertTrue(text.startswith('# AGENTS.md\n\n<!-- sdlc:begin'))
            self.assertIn('Read CONTEXT.md first.', text)
            self.assertEqual(sync('check', tmp).stderr, '')
            template = Path(tmp) / '.github' / 'pull_request_template.md'
            self.assertIn('Research:', template.read_text())
            template.write_text('Anything goes\n')
            self.assertIn('pull_request_template', sync('check', tmp).stderr)
            sync('write', tmp)
            self.assertEqual(sync('check', tmp).stderr, '')
            sync('write', tmp)
            self.assertEqual(agents.read_text(), text, 'a second write changes nothing')
            agents.write_text(text.replace('Nothing enforces process', 'Everything enforces process'))
            done = sync('check', tmp)
            self.assertEqual(done.returncode, 0)
            self.assertIn('edited', done.stderr)

    def test_this_repository_carries_the_block(self):
        self.assertEqual(sync('check', str(ROOT)).returncode, 0)


if __name__ == '__main__':
    unittest.main()


class SdlcPage(unittest.TestCase):
    def test_the_page_marks_where_prs_are_stuck(self):
        report = {
            'checked_at': '2026-11-13T09:40:00+00:00',
            'rows': [],
            'summary': {
                'ThangVuNguyenViet/hackathon': {'prs': 2, 'conforming': 0, 'not_in_cycle': 0, 'missing': {'review': 2}, 'at': {'review': 2}}
            },
            'unreadable': {},
        }
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'r.json'
            src.write_text(__import__('json').dumps(report))
            done = subprocess.run(
                [str(ROOT / 'libexec' / 'sdlc-page'), str(src), str(Path(tmp) / 'b.html')], capture_output=True, text=True, check=False
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            text = (Path(tmp) / 'b.html').read_text()
        self.assertIn('Linked ship review page for the head (hackathon 2 stuck)', text)
        self.assertIn('class review bad', text)
        self.assertIn('class ticket good', text)
