"""bin/sdlc-sync: one generated SDLC page, and a managed AGENTS.md block in every repository that points at it and cannot drift."""

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYNC = ROOT / 'bin' / 'sdlc-sync'


def sync(*args, cwd=None):
    return subprocess.run([str(SYNC), *args], capture_output=True, text=True, cwd=cwd, check=False)


class SdlcSync(unittest.TestCase):
    def test_the_committed_workflow_page_matches_sdlc_json(self):
        done = sync('workflow', '--check')
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_every_stage_is_on_the_page_and_in_the_chart(self):
        text = (ROOT / 'sdlc' / 'WORKFLOW.md').read_text()
        for stage in (
            'ticket',
            'explainer',
            'research',
            'wayfinder',
            'grill',
            'build',
            'gate',
            'review',
            'ship_command',
            'reviewed',
            'merge',
            'startable',
        ):
            self.assertIn(f'`{stage}`', text)
            self.assertIn(f'  {stage}: ', text)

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
            agents.write_text(text.replace('never skip a stage', 'may skip the review page'))
            done = sync('check', tmp)
            self.assertEqual(done.returncode, 1)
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
                [str(ROOT / 'bin' / 'sdlc-page'), str(src), str(Path(tmp) / 'b.html')], capture_output=True, text=True, check=False
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            text = (Path(tmp) / 'b.html').read_text()
        self.assertIn('Linked ship review page for the head (hackathon 2 stuck)', text)
        self.assertIn('class review bad', text)
        self.assertIn('class ticket good', text)
