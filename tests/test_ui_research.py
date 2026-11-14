"""procedures/ui-research: its script steps capture each page through `ao browser`, write a references.json the worker gate accepts,
refuse one the gate would refuse, and draw the owner's page. A fake `ao` writes the screenshot the real one would."""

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
        studied = [{**c, 'takeaway': 'Price beside the call to action', 'avoid': 'A carousel hero'} for c in captured[:3]]
        state = {'folder': prepared['folder'], 'topic': 'CareHub landing page', 'studied': studied, 'minimum': 3}
        written = self.step('write_references.py', state)
        self.assertEqual(written['complete'], 3)
        self.assertIsNone(self.gate(page), 'the gate lets the page through once research is done')
        drawn = self.step('page.py', {**state, 'references_file': written['written'], 'direction': 'Follow Product 0.'})
        text = Path(drawn['page']).read_text()
        self.assertIn('https://p1.example/', text)
        self.assertIn('Price beside the call to action', text)
        self.assertIsNone(self.gate(drawn['page']), 'the references page itself is exempt')

    def test_the_write_step_refuses_what_the_gate_would(self):
        prepared = self.step('prepare.py', {'topic': 'Landing', 'screen': 'x', 'minimum': 3})
        studied = [{'name': 'A', 'url': 'https://a.example/', 'screenshot': 'shots/missing.png', 'takeaway': 't', 'avoid': 'a'}]
        error = self.step(
            'write_references.py', {'folder': prepared['folder'], 'topic': 'Landing', 'studied': studied, 'minimum': 3}, ok=False
        )
        self.assertIn('the worker gate would refuse', error)
        self.assertIn('0 complete reference(s); at least 3', error)

    def test_the_procedure_is_valid_aip(self):
        text = (PROCEDURE / 'SKILL.md').read_text()
        for script in ('prepare.py', 'capture.py', 'write_references.py', 'page.py'):
            self.assertIn(f'scripts/{script}', text)
        self.assertIn('ao browser screenshot', (PROCEDURE / 'scripts' / 'capture.py').read_text())


if __name__ == '__main__':
    unittest.main()
