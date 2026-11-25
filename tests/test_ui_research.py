"""procedures/ui-research: its script steps capture each page with headless Chrome into the project's ui.research folder under any
harness, write a references.json the gates accept, refuse one they would refuse, and draw the owner's page. In an AO session the
session browser is a fallback adapter. Fake `chrome` and `ao` binaries write the screenshot the real ones would."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import node_deps


def load_tool(name):
    """A script in bin/ with no .py suffix, loaded as a module."""
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader(name.replace('-', '_'), str(ROOT / 'libexec' / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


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

    def test_each_reference_is_labelled_a_product_screen_or_a_docs_page(self):
        """sf#307: the four references of hackathon PR #950 were docs and help pages. The write step labels them `docs`, a walked
        app screen `product`, and a docs page cropped to the product screenshot it embeds `product` by its screenshot_source."""
        prepared = self.step('prepare.py', {'topic': 'Undo one change', 'screen': 'x', 'minimum': 3})
        folder = Path(prepared['folder'])
        pages = {
            'Langfuse': 'https://langfuse.com/docs/prompt-management/features/prompt-version-control',
            'Vercel': 'https://vercel.com/docs/instant-rollback',
            'GitHub': 'https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/'
            'incorporating-changes-from-a-pull-request/reverting-a-pull-request',
            'Google Docs': 'https://support.google.com/docs/answer/190843',
            'Linear': 'https://linear.app/acme/issue/ENG-12/history',
            'Notion': 'https://www.notion.so/help/duplicate-delete-and-restore-content',
        }
        products, studied = [], []
        for name, url in pages.items():
            shot = f'shots/{name.lower()}/01-screen.png'
            (folder / shot).parent.mkdir(parents=True, exist_ok=True)
            (folder / shot).write_bytes(b'png')
            step = {'action': 'Opened the version history', 'url': url, 'saw': 'Versions', 'screenshot': shot}
            products.append({'name': name, 'flows': [{'flow': 'Undo', 'job': 'undo', 'status': 'done', 'steps': [step]}]})
            studied.append({'name': name, 'job': 'undo', 'url': url, 'screenshot': shot, 'takeaway': 't', 'avoid': 'a'})
        studied[-1]['screenshot_source'] = 'https://www.notion.so/images/help/page-history.png'
        walkthrough = folder / 'walkthrough.json'
        walkthrough.write_text(json.dumps({
            'jobs': [{'id': 'undo', 'job': 'Undo one change', 'done_when': 'It is undone'}], 'products': products,
            'matrix': [{'job': 'undo', 'product': name, 'status': 'done'} for name in pages],
        }))  # fmt: skip
        state = {'folder': str(folder), 'topic': 'Undo one change', 'walkthrough_file': str(walkthrough), 'studied': studied, 'minimum': 3}
        run = subprocess.run(
            [sys.executable, str(PROCEDURE / 'scripts' / 'write_references.py')], input=json.dumps({'state': state}),
            capture_output=True, text=True, cwd=PROCEDURE / 'scripts', env=self.env, check=False,
        )  # fmt: skip
        self.assertEqual(run.returncode, 0, run.stderr)
        written = json.loads(run.stdout)['written']
        kinds = {ref['name']: ref['kind'] for ref in json.loads(Path(written).read_text())['references']}
        self.assertEqual(
            kinds,
            {'Langfuse': 'docs', 'Vercel': 'docs', 'GitHub': 'docs', 'Google Docs': 'docs', 'Linear': 'product', 'Notion': 'product'},
        )
        for name in ('Langfuse', 'Vercel', 'GitHub', 'Google Docs'):
            self.assertIn(f'{name} (undo): {pages[name]}', run.stderr, 'each docs page is named for the study step to replace')
        self.assertNotIn('Linear (undo)', run.stderr)

        drawn = self.step('page.py', {**state, 'references_file': written, 'direction': 'Follow Linear.'})
        text = Path(drawn['page']).read_text()
        self.assertEqual(text.count('docs page, not a product screen'), 4)
        self.assertEqual(text.count('>product screen<'), 2)
        self.assertLess(text.index('linear.app'), text.index('langfuse.com'), 'product screens come first')

    def test_a_docs_host_or_path_marks_a_docs_page(self):
        sys.path.insert(0, str(PROCEDURE / 'scripts'))
        import common

        self.assertEqual(common.screen_kind({'url': 'https://docs.google.com/document/d/abc/edit'}), 'product')
        self.assertEqual(common.screen_kind({'url': 'https://help.shopify.com/en/manual/orders'}), 'docs')
        self.assertEqual(common.screen_kind({'url': 'https://admin.shopify.com/store/x/orders'}), 'product')
        self.assertEqual(common.screen_kind({'url': 'https://admin.shopify.com/x'}, 'https://shopify.dev/docs/apps'), 'docs')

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
        candidates = [{'name': f'Product {i}', 'url': f'https://p{i}.example/', 'fit': 2 - i // 2} for i in range(3)]
        candidates.append({'name': 'Broken', 'url': 'https://fails.example/'})
        captured = self.step('capture.py', {'folder': prepared['folder'], 'candidates': candidates})['captured']
        self.assertEqual(
            [c.get('phone') for c in captured],
            ['shots/product-0-phone.png', 'shots/product-1-phone.png', 'shots/product-2-phone.png', None],
        )
        self.assertEqual([c.get('error') for c in captured[:3]], [None, None, None])
        self.assertIn('error', captured[3])
        self.assertFalse(calls.exists(), 'outside an AO session the AO adapter is never called')
        walkthrough, screens = self.walked(prepared['folder'], [c['name'] for c in captured[:3]])
        shot = {c['name']: {'phone': c['phone'], 'fit': c['fit']} for c in captured[:3]}
        studied = [{**s, **shot[s['name']], 'takeaway': 'Totals above the line items', 'avoid': 'A modal over the list'} for s in screens]
        state = {'folder': prepared['folder'], 'topic': 'Order panel', 'walkthrough_file': walkthrough, 'studied': studied, 'minimum': 3}
        written = self.step('write_references.py', state)
        self.assertEqual(written['complete'], 3)
        drawn = self.step('page.py', {**state, 'references_file': written['written'], 'direction': 'Follow Product 0.'})
        text = Path(drawn['page']).read_text()
        self.assertIn('src="shots/product-0/02-dashboard.png"', text, 'screenshots stay relative, so the committed page shows them')
        # sf#221: the owner's page shows desktop and phone shots, best fit first.
        self.assertIn('src="shots/product-0-phone.png"', text)
        self.assertLess(text.index('data-id="product-2-setup"'), text.index('data-id="product-0-setup"'), 'the closest fit comes first')
        self.assertEqual(drawn['files']['shots/product-1-phone.png'], str(Path(prepared['folder']) / 'shots/product-1-phone.png'))
        # sf#346: the page is read-only: no claude.ai code, no capabilities, no script; the verdicts are given on Pane cards.
        self.assertNotIn('capabilities', drawn)
        self.assertNotIn('window.claude', text)
        self.assertNotIn('<script', text)
        self.assertNotIn('localStorage', text, 'verdicts are never kept in browser storage')
        self.verdicts_reach_the_ticket(Path(written['written']))

    def verdicts_reach_the_ticket(self, references):
        """bin/sdlc reference-verdicts writes the page's verdicts into references.json and the ticket's description, never a comment."""
        log = self.base / 'gh-log'
        gh = self.base / 'gh'
        gh.write_text(
            f'#!{sys.executable}\nimport json, sys\nopen({str(log)!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n'
            "print(json.dumps({'body': 'Build the order panel.'}) if 'GET' in sys.argv else '{}')\n"
        )
        gh.chmod(0o755)
        saved = self.base / 'verdicts.json'
        tool = [str(ROOT / 'libexec' / 'reference-verdicts'), '--references', str(references), '--verdicts', str(saved)]
        tool += ['--page', 'https://claude.ai/artifact/refs1', '--repo', 'o/r', '--ticket', '7']
        env = {**self.env, 'SDLC_GH': str(gh)}
        saved.mkdir()  # the folder ArtifactData `list` writes with `out_dir`: verdicts/<id>.json
        (saved / 'verdicts').mkdir()
        (saved / 'verdicts' / 'product-0-setup.json').write_text(json.dumps({'verdict': 'good', 'note': 'the totals'}))
        run = subprocess.run(tool, capture_output=True, text=True, env=env, check=False)
        self.assertEqual(run.returncode, 1, 'two references are still pending')
        self.assertIn('| pending | [Product 1](https://product-1.example/app) |', run.stdout)
        saved = self.base / 'verdicts-list.json'
        tool[tool.index('--verdicts') + 1] = str(saved)
        saved.write_text(
            json.dumps(
                {
                    'product-0-setup': {'verdict': 'good'},
                    'product-1-setup': {'verdict': 'bad', 'note': 'a modal'},
                    'product-2-setup': {'verdict': 'neutral'},
                }
            )
        )
        run = subprocess.run(tool, capture_output=True, text=True, env=env, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('<!-- ui-reference-verdicts -->\nReferences page: https://claude.ai/artifact/refs1', run.stdout)
        data = json.loads(references.read_text())
        self.assertEqual(
            [(r.get('verdict'), r.get('note')) for r in data['references']], [('good', None), ('bad', 'a modal'), ('neutral', None)]
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertFalse([c for c in calls if 'POST' in c or any('/comments' in w for w in c)], 'no comment is read or posted')
        edits = [c for c in calls if 'PATCH' in c]
        self.assertEqual([c[3] for c in edits], ['repos/o/r/issues/7', 'repos/o/r/issues/7'])
        body = edits[-1][-1].removeprefix('body=')
        self.assertTrue(body.startswith('Build the order panel.\n\n<!-- ui-reference-verdicts -->\nReferences page:'), body)
        self.assertTrue(body.endswith('<!-- /ui-reference-verdicts -->\n'), body)
        verdicts = load_tool('reference-verdicts')
        again = verdicts.with_block(body, '<!-- ui-reference-verdicts -->\nnew\n')
        self.assertEqual(again, 'Build the order panel.\n\n<!-- ui-reference-verdicts -->\nnew\n<!-- /ui-reference-verdicts -->\n')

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


class ChromeTimeout(unittest.TestCase):
    def test_a_screenshot_that_times_out_is_a_page_not_captured_not_a_crash(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'procedures' / 'ui-research' / 'scripts'))
        import common

        with tempfile.TemporaryDirectory() as base:
            slow = Path(base) / 'chrome'
            slow.write_text('#!/bin/sh\nsleep 5\n')
            slow.chmod(0o755)
            old = (os.environ.get('UI_RESEARCH_CHROME'), common.CHROME_SECONDS)
            os.environ['UI_RESEARCH_CHROME'], common.CHROME_SECONDS = str(slow), 1
            try:
                why = common.chrome('https://example.com/', Path(base) / 'shot.png')
            finally:
                common.CHROME_SECONDS = old[1]
                if old[0] is None:
                    os.environ.pop('UI_RESEARCH_CHROME')
                else:
                    os.environ['UI_RESEARCH_CHROME'] = old[0]
        self.assertIn('longer than 1 seconds', why)


class Templates(unittest.TestCase):
    """aip renders a client_task's template with str.format over the run's state, so a literal brace in an asset must be doubled
    (sf#146). With the durable worker unloaded every run is plain aip, and a single brace stopped every run at its candidates step."""

    def test_every_template_renders_over_its_step_inputs(self):
        text = (PROCEDURE / 'SKILL.md').read_text()
        for asset in sorted((PROCEDURE / 'assets').glob('*.md')):
            names = set(re.findall(r'(?<!\{)\{(\w+)\}(?!\})', asset.read_text()))
            rendered = asset.read_text().format(**{name: f'<{name}>' for name in names})
            self.assertNotIn('{{', rendered, asset.name)
            self.assertIn(f'template: assets/{asset.name}', text)

    @unittest.skipUnless(shutil.which('aip'), 'aip is not installed')
    def test_a_plain_aip_run_reaches_the_candidates_and_jobs_steps(self):
        base = Path(tempfile.mkdtemp())
        project = base / 'project'
        project.mkdir()
        subprocess.run(['git', 'init', '-q', str(project)], check=True)
        env = {**os.environ, 'AIP_HOME': str(base / 'aip')}

        def aip(*args):
            run = subprocess.run(['aip', *args], capture_output=True, text=True, env=env, cwd=project, check=False)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            return json.loads(run.stdout)

        start = base / 'start.json'
        start.write_text(json.dumps({'topic': 'Order panel', 'screen': 'Where a seller sees a new order.', 'minimum': 3}))
        paused = aip('run', str(PROCEDURE), '--input', str(start), '--workdir', str(project))
        self.assertEqual((paused.get('paused'), paused.get('step')), ('client_task', 'candidates'), paused)
        self.assertIn('{"name": "<product>", "url": "<https page>"', paused['task'])

        answer = base / 'candidates.json'
        answer.write_text(json.dumps({'candidates': [{'name': 'Shopify', 'url': 'https://admin.shopify.com/orders', 'fit': 1}]}))
        paused = aip('resume', paused['run_id'], '--input', str(answer))
        self.assertEqual((paused.get('paused'), paused.get('step')), ('client_task', 'jobs'), paused)
        self.assertIn('{"id": "<short kebab-case id>"', paused['task'])


if __name__ == '__main__':
    unittest.main()


FAKE_NOTIFY = """#!/usr/bin/env python3
import json, os, sys
state_path = os.environ['FAKE_STATE']
state = json.load(open(state_path))
args = [a for a in sys.argv[1:] if a != '--json']
assert args[0] == 'notify', args
state['cards'].append(args[1:])
answers = state['answers']
result = answers.pop(0) if answers else {'unavailable': True, 'next': 'Pane is not running'}
json.dump(state, open(state_path, 'w'))
print(json.dumps(result))
"""


class AskVerdicts(unittest.TestCase):
    """sf#346: the owner judges the references on Approvals cards, 4 to a card, and the answers are the `verdicts` folder
    bin/sdlc reference-verdicts reads. runpane is a fake that records each card and answers from a script."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        fake = self.base / 'runpane'
        fake.write_text(FAKE_NOTIFY)
        fake.chmod(0o755)
        self.state = self.base / 'state.json'
        self.refs = self.base / 'references.json'
        names = ['Alpha', 'Beta', 'Gamma', 'Delta', 'Epsilon', 'Zeta']
        self.refs.write_text(
            json.dumps(
                {
                    'topic': 't',
                    'references': [{'name': n, 'url': f'https://{n.lower()}.example/app', 'takeaway': f'{n} takeaway'} for n in names],
                }
            )
        )

    def ask(self, answers, *extra):
        self.state.write_text(json.dumps({'cards': [], 'answers': answers}))
        env = {**os.environ, 'PANE_RUNPANE_BIN': str(self.base / 'runpane'), 'FAKE_STATE': str(self.state)}
        out = self.base / 'out'
        done = subprocess.run(
            [sys.executable, str(PROCEDURE / 'scripts' / 'ask_verdicts.py'), '--references', str(self.refs), '--out', str(out), '--page', str(self.base / 'references.html'), *extra],
            capture_output=True, text=True, env=env, cwd=PROCEDURE / 'scripts', check=False,
        )  # fmt: skip
        return done, json.loads(self.state.read_text()), out / 'verdicts'

    def test_six_references_are_two_cards_of_three_with_no_recommendation(self):
        answers = [
            {'answers': ['Good', 'Bad', 'Neutral'], 'note': '2: a modal over the list\nkeep it simple'},
            {'answers': ['Good', 'Good', 'Bad']},
        ]
        done, state, folder = self.ask(answers)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(state['cards']), 2)
        for card in state['cards']:
            questions = json.loads(card[card.index('--questions') + 1])
            self.assertEqual(len(questions), 3)
            for question in questions:
                self.assertEqual([c['label'] for c in question['choices']], ['Good', 'Bad', 'Neutral'])
                self.assertFalse(any(c.get('recommended') for c in question['choices']), 'the verdict is the owner taste')
            links = json.loads(card[card.index('--links') + 1])
            self.assertIn({'label': 'References page', 'path': str(self.base / 'references.html')}, links)
            self.assertTrue(any(link.get('url', '').endswith('.example/app') for link in links))
        beta = json.loads((folder / 'beta.json').read_text())
        self.assertEqual(beta, {'verdict': 'bad', 'note': 'keep it simple a modal over the list'})
        self.assertEqual(json.loads((folder / 'alpha.json').read_text()), {'verdict': 'good', 'note': 'keep it simple'})
        self.assertEqual(json.loads((folder / 'zeta.json').read_text())['verdict'], 'bad')

    def test_the_folder_feeds_reference_verdicts_and_the_ticket_block(self):
        self.ask([{'answers': ['Good', 'Bad', 'Neutral'], 'note': ''}, {'answers': ['Good', 'Good', 'Bad']}])
        tool = [str(ROOT / 'libexec' / 'reference-verdicts'), '--references', str(self.refs), '--verdicts', str(self.base / 'out')]
        done = subprocess.run([*tool, '--page', 'file:///work/references.html'], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('References page: file:///work/references.html', done.stdout)
        self.assertIn('| good | [Alpha](https://alpha.example/app)', done.stdout)

    def test_unavailable_approvals_keeps_the_cards_answered_and_names_the_rest(self):
        done, _, folder = self.ask([{'answers': ['Good', 'Good', 'Good']}])
        self.assertEqual(done.returncode, 1)
        self.assertIn('not judged yet: Delta, Epsilon, Zeta', done.stderr)
        self.assertEqual(len(list(folder.glob('*.json'))), 3)
        again, state, folder = self.ask([{'answers': ['Bad', 'Bad', 'Bad']}])
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(len(state['cards']), 1, 'a rerun asks only what is left')
        self.assertEqual(json.loads((folder / 'alpha.json').read_text())['verdict'], 'good', 'an earlier answer is kept')

    def test_the_page_has_nothing_of_claude_ai(self):
        for path in (PROCEDURE).rglob('*'):
            if path.is_file() and path.suffix in {'.py', '.md'} and 'source' not in path.parts:
                text = path.read_text()
                for banned in ('window.claude', 'ArtifactData', 'hosted page'):
                    self.assertNotIn(banned, text, f'{path.relative_to(ROOT)} still says {banned}')
