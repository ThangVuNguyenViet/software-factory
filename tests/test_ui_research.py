"""procedures/ui-research: its script steps capture each page with headless Chrome into the project's ui.research folder under any
harness, write a references.json the gates accept, refuse one they would refuse, and draw the owner's page. In an AO session the
session browser is a fallback adapter. Fake `chrome` and `ao` binaries write the screenshot the real ones would."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import node_deps

ROOT = Path(__file__).resolve().parent.parent
PROCEDURE = ROOT / 'procedures' / 'ui-research'
GATE = ROOT / 'pi' / 'ao-role-tools' / 'worker-gate.mjs'


class UiResearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node_deps.ensure('pi/ao-role-tools')  # worker-gate.mjs imports shell-quote

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        fake = self.base / 'ao'
        fake.write_text(
            f'#!{sys.executable}\nimport sys, pathlib\n'
            "if sys.argv[1:3] == ['browser', 'screenshot']: pathlib.Path(sys.argv[3]).write_bytes(b'png')\n"
            "if 'fails.example' in ' '.join(sys.argv): sys.exit(1)\n"
        )
        fake.chmod(0o755)
        self.env = {
            **os.environ, 'AO': str(fake), 'AO_SESSION_ID': 'hackathon-138', 'AO_DATA_DIR': str(self.base / 'ao-data'),
            'UI_RESEARCH_CHROME': str(self.base / 'no-chrome'),
        }  # fmt: skip

    def step(self, script, state, ok=True):
        run = subprocess.run(
            [sys.executable, str(PROCEDURE / 'scripts' / script)], input=json.dumps({'state': state}), capture_output=True, text=True,
            cwd=PROCEDURE / 'scripts', env=self.env, check=False,
        )  # fmt: skip
        if ok:
            self.assertEqual(run.returncode, 0, run.stderr)
            return json.loads(run.stdout)
        self.assertNotEqual(run.returncode, 0)
        return run.stderr

    def walked(self, folder, names):
        """A walkthrough.json in which each product did the one job past its sign-in, one screen each; returns it and the screens as
        references for that job."""
        products, studied, matrix = [], [], []
        for name in names:
            slug = name.lower().replace(' ', '-')
            shot = f'shots/{slug}/02-dashboard.png'
            (Path(folder) / shot).parent.mkdir(parents=True, exist_ok=True)
            (Path(folder) / shot).write_bytes(b'png')
            step = {'action': 'Opened the dashboard', 'url': f'https://{slug}.example/app', 'saw': 'A checklist', 'screenshot': shot}
            products.append({'name': name, 'flows': [{'flow': 'Set up', 'job': 'setup', 'status': 'done', 'steps': [step]}]})
            matrix.append({'job': 'setup', 'product': name, 'status': 'done'})
            studied.append({'name': name, 'job': 'setup', 'url': f'https://{slug}.example/app', 'screenshot': shot})
        jobs = [{'id': 'setup', 'job': 'Set up', 'done_when': 'It works'}, {'id': 'report', 'job': 'Report', 'done_when': 'A report'}]
        matrix += [{'job': 'report', 'product': name, 'status': 'blocked'} for name in names]
        path = Path(folder) / 'walkthrough.json'
        path.write_text(json.dumps({'jobs': jobs, 'products': products, 'matrix': matrix}))
        return str(path), studied

    def gate(self, path):
        code = (
            f'import {{ guardWorkerCall }} from {json.dumps(str(GATE))};'
            f"const r = guardWorkerCall({{ toolName: 'write', input: {{ path: {json.dumps(path)} }} }}, {{ cwd: {json.dumps(str(self.base))}, env: process.env }});"
            'console.log(JSON.stringify(r ?? null));'
        )
        return json.loads(
            subprocess.run(['node', '--input-type=module', '-e', code], capture_output=True, text=True, env=self.env, check=True).stdout
        )

    def test_a_run_unblocks_the_gate(self):
        page = str(self.base / 'ao-data/artifacts/hackathon-138/carehub-landing-en.html')
        self.assertTrue(self.gate(page)['block'], 'the replayed page is blocked before research')
        prepared = self.step('prepare.py', {'topic': 'CareHub landing page', 'screen': 'Sells CareHub to shop owners.', 'minimum': 3})
        self.assertTrue(prepared['folder'].endswith('artifacts/hackathon-138/research/carehub-landing-page'))
        candidates = [{'name': f'Product {i}', 'url': f'https://p{i}.example/'} for i in range(3)]
        candidates.append({'name': 'Broken', 'url': 'https://fails.example/'})
        captured = self.step('capture.py', {'folder': prepared['folder'], 'candidates': candidates})['captured']
        self.assertEqual([c['screenshot'] for c in captured[:3]], ['shots/product-0.png', 'shots/product-1.png', 'shots/product-2.png'])
        self.assertIn('error', captured[3])
        landing = [{**c, 'takeaway': 'Price beside the call to action', 'avoid': 'A carousel hero'} for c in captured[:3]]
        walkthrough, screens = self.walked(prepared['folder'], [c['name'] for c in captured[:3]])
        state = {'folder': prepared['folder'], 'topic': 'CareHub landing page', 'walkthrough_file': walkthrough, 'minimum': 3}
        error = self.step('write_references.py', {**state, 'studied': landing}, ok=False)
        self.assertIn(
            'Product 0: shots/product-0.png is not a screen walked past the sign-in for the job None', error, 'a page is no reference'
        )
        record = json.loads(Path(walkthrough).read_text())
        Path(walkthrough).write_text(json.dumps({**record, 'matrix': [{**row, 'status': 'done'} for row in record['matrix']]}))
        error = self.step('write_references.py', {**state, 'studied': [{**s, 'takeaway': 't', 'avoid': 'a'} for s in screens]}, ok=False)
        self.assertIn("the job 'report' has no reference; pick the product that does it best", error, 'every job done gets a reference')
        Path(walkthrough).write_text(json.dumps(record))
        studied = [{**s, 'takeaway': 'Price beside the call to action', 'avoid': 'A carousel hero'} for s in screens]
        state['studied'] = studied
        written = self.step('write_references.py', state)
        self.assertEqual(written['complete'], 3)
        self.assertIsNone(self.gate(page), 'the gate lets the page through once research is done')
        drawn = self.step('page.py', {**state, 'references_file': written['written'], 'direction': 'Follow Product 0.'})
        text = Path(drawn['page']).read_text()
        self.assertIn('https://product-1.example/app', text)
        self.assertIn('Price beside the call to action', text)
        self.assertIsNone(self.gate(drawn['page']), 'the references page itself is exempt')

    def test_the_write_step_refuses_what_the_gate_would(self):
        prepared = self.step('prepare.py', {'topic': 'Landing', 'screen': 'x', 'minimum': 3})
        walkthrough, screens = self.walked(prepared['folder'], ['A'])
        (Path(prepared['folder']) / screens[0]['screenshot']).unlink()
        studied = [{**screens[0], 'takeaway': 't', 'avoid': 'a'}]
        state = {'folder': prepared['folder'], 'topic': 'Landing', 'walkthrough_file': walkthrough, 'studied': studied, 'minimum': 3}
        error = self.step('write_references.py', state, ok=False)
        self.assertIn('the worker gate would refuse', error)
        self.assertIn('0 complete reference(s); at least 3', error)

    def test_without_a_harness_chrome_captures_into_the_project(self):
        """No AO, no session: the folder is the project's ship.json ui.research, Chrome captures, and `ao` is never called."""
        project = self.base / 'project'
        project.mkdir()
        subprocess.run(['git', 'init', '-q', str(project)], check=True)
        (project / 'ship.json').write_text(json.dumps({'ui': {'research': 'design/refs'}}))
        chrome = self.base / 'chrome'
        chrome.write_text(
            f'#!{sys.executable}\nimport sys, pathlib\n'
            "if 'fails.example' in sys.argv[-1]: sys.exit(1)\n"
            "out = next(a for a in sys.argv if a.startswith('--screenshot='))\n"
            "pathlib.Path(out.split('=', 1)[1]).write_bytes(b'png')\n"
        )
        chrome.chmod(0o755)
        calls = self.base / 'ao-calls'
        tripwire = self.base / 'ao-tripwire'
        tripwire.write_text(f'#!{sys.executable}\nimport pathlib; pathlib.Path({str(calls)!r}).write_text("called")\n')
        tripwire.chmod(0o755)
        self.env = {k: v for k, v in self.env.items() if not k.startswith('AO_')}
        self.env.update(AO=str(tripwire), UI_RESEARCH_CHROME=str(chrome), AIP_WORKDIR=str(project / 'sub'))
        (project / 'sub').mkdir()
        prepared = self.step('prepare.py', {'topic': 'Order panel', 'screen': 'Staff see an order.', 'minimum': 3})
        self.assertEqual(Path(prepared['folder']).resolve(), (project / 'design/refs/order-panel').resolve())
        candidates = [{'name': f'Product {i}', 'url': f'https://p{i}.example/'} for i in range(3)]
        candidates.append({'name': 'Broken', 'url': 'https://fails.example/'})
        captured = self.step('capture.py', {'folder': prepared['folder'], 'candidates': candidates})['captured']
        self.assertEqual([c.get('error') for c in captured[:3]], [None, None, None])
        self.assertIn('error', captured[3])
        self.assertFalse(calls.exists(), 'outside an AO session the AO adapter is never called')
        walkthrough, screens = self.walked(prepared['folder'], [c['name'] for c in captured[:3]])
        studied = [{**s, 'takeaway': 'Totals above the line items', 'avoid': 'A modal over the list'} for s in screens]
        state = {'folder': prepared['folder'], 'topic': 'Order panel', 'walkthrough_file': walkthrough, 'studied': studied, 'minimum': 3}
        written = self.step('write_references.py', state)
        self.assertEqual(written['complete'], 3)
        drawn = self.step('page.py', {**state, 'references_file': written['written'], 'direction': 'Follow Product 0.'})
        self.assertIn(
            'src="shots/product-0/02-dashboard.png"',
            Path(drawn['page']).read_text(),
            'screenshots stay relative, so the committed page shows them',
        )

    def test_the_procedure_is_valid_aip_and_needs_no_harness(self):
        text = (PROCEDURE / 'SKILL.md').read_text()
        for script in (
            'prepare.py',
            'capture.py',
            'crawl.py',
            'write_walkthrough.py',
            'write_research.py',
            'write_references.py',
            'page.py',
        ):
            self.assertIn(f'scripts/{script}', text)
        tools = text.split('  tools:\n', 1)[1].split('\n\n', 1)[0]
        self.assertNotIn('- ao', tools, 'the procedure must not require AO')
        self.assertTrue((ROOT / '.claude' / 'skills' / 'ui-research' / 'SKILL.md').exists(), 'Claude Code sees the skill')


if __name__ == '__main__':
    unittest.main()
