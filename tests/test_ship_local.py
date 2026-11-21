"""libexec/ship-local: the one command a worker runs at the end. It runs with the network off, writes the signed receipt
software-factory-71's Merge button reads, and posts the page to the thread before the gate and again when it ends."""

import hashlib
import hmac
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIP_LOCAL = ROOT / 'libexec' / 'ship-local'
SANDBOX = shutil.which('sandbox-exec')
# macOS sandbox profile: everything allowed except the network. A GitHub call would fail, so the command must make none.
NO_NETWORK = '(version 1)(allow default)(deny network*)(allow network* (local unix))'


def load():
    loader = importlib.machinery.SourceFileLoader('ship_local', str(SHIP_LOCAL))
    spec = importlib.util.spec_from_loader('ship_local', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ShipLocal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo = root / 'repo'
        self.repo.mkdir()
        self.state = root / 'state'
        self.ao_log = root / 'ao.log'
        ao = root / 'ao'
        ao.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {self.ao_log}\n')
        ao.chmod(0o755)
        self.gh_log = root / 'gh.log'
        gh = root / 'bin' / 'gh'
        gh.parent.mkdir()
        gh.write_text(f'#!/bin/sh\necho "$*" >> {self.gh_log}\nexit 1\n')
        gh.chmod(0o755)
        self.env = {
            **os.environ,
            'PATH': f'{gh.parent}:{os.environ["PATH"]}',
            'LOCAL_CI_POST': '0',
            'SHIP_AO': str(ao),
            'SHIP_GH': str(gh),
            'AO_SESSION_ID': 'acme-4',
            'SHIP_PAGE_KEY': str(self.state / 'key'),
            'SHIP_LEDGER_DIR': str(self.state / 'ledger'),
            'SHIP_GATE_LOCK': str(self.state / 'gate.lock'),
            'PANE_SESSION_ID': '',
            'SHIP_SYSCTL': 'true',
            'MERGE_BUTTON_PORT': '1',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }
        self.git('init', '-q', '-b', 'main')
        self.git('remote', 'add', 'origin', 'git@github.com:acme/widgets.git')
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': 'tests', 'run': 'true'}]}))
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('switch', '-qc', 'work')
        (self.repo / 'a.txt').write_text('a\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'change')
        self.head = self.git('rev-parse', 'HEAD')
        self.page = root / 'artifacts' / 'review.html'
        self.page.parent.mkdir()
        self.page.write_text('<html><head></head><body><h1>Adds a</h1></body></html>')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def run_local(self, *extra, sandbox=True):
        command = [sys.executable, str(SHIP_LOCAL), '--pr', '7', '--page', str(self.page), '--base', 'main', *extra]
        if sandbox and SANDBOX:
            command = [SANDBOX, '-p', NO_NETWORK, *command]
        return subprocess.run(command, cwd=self.repo, env=self.env, capture_output=True, text=True, check=False)

    def receipt(self):
        return json.loads((self.state / 'ledger' / 'receipts' / f'acme__widgets#7@{self.head}.json').read_text())

    @unittest.skipUnless(SANDBOX, 'needs macOS sandbox-exec to turn the network off')
    def test_it_runs_with_the_network_off_and_makes_no_github_call(self):
        done = self.run_local()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse(self.gh_log.exists(), 'ship-local called gh')
        self.assertEqual(self.receipt()['gate']['state'], 'passed')

    def test_the_receipt_is_signed_as_agreed_and_written_to_the_three_places(self):
        done = self.run_local(sandbox=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        receipt = self.receipt()
        self.assertEqual(receipt['schema'], 'ship-local-receipt/1')
        self.assertEqual([receipt['repo'], receipt['pr'], receipt['head']], ['acme/widgets', 7, self.head])
        self.assertEqual([receipt['gate']['state'], receipt['gate']['commit']], ['passed', self.head])
        self.assertEqual(receipt['pageSha256'], hashlib.sha256(self.page.read_bytes()).hexdigest())
        self.assertIn(f'sha={self.head}', receipt['merge'])
        self.assertNotIn('checkout=', receipt['merge'], 'the link must not name a worktree that is removed before the owner clicks')
        self.assertEqual(receipt['session'], 'acme-4')
        self.assertTrue(receipt['reported'])
        key = (self.state / 'key').read_text().strip().encode()
        body = json.dumps({k: v for k, v in receipt.items() if k != 'sig'}, sort_keys=True, separators=(',', ':')).encode()
        self.assertEqual(receipt['sig'], hmac.new(key, body, hashlib.sha256).hexdigest())
        same = (self.state / 'ledger' / 'receipts' / f'acme__widgets#7@{self.head}.json').read_bytes()
        self.assertEqual(Path(f'{self.page}.receipt.json').read_bytes(), same)
        report = Path(self.git('rev-parse', '--absolute-git-dir')) / 'ship-report-files'
        self.assertEqual((report / 'review-receipt.json').read_bytes(), same)

    def test_under_a_harness_that_is_not_ao_nothing_calls_ao_and_the_receipt_says_so(self):
        # A Claude Code Project worker (or none): no session to post to and no reviewer, so the page stays where it was built, the
        # receipt names no session, the review is skipped with its reason, and the stand-in `ao` is never called.
        self.env.pop('AO_SESSION_ID')
        self.env['SF_HARNESS'] = 'claude-project'
        (self.repo / 'b.py').write_text('b = 1\n')  # code, so the review is not skipped for docs only
        self.git('add', '.')
        self.git('commit', '-qm', 'code')
        self.head = self.git('rev-parse', 'HEAD')
        done = self.run_local(sandbox=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse(self.ao_log.exists(), 'ship-local called ao under claude-project')
        receipt = self.receipt()
        self.assertEqual((receipt['session'], receipt['reported'], receipt['gate']['state']), (None, None, 'passed'))
        self.assertEqual(receipt['review']['state'], 'skipped')
        self.assertIn('the claude-project harness has no code reviewer', receipt['review']['reason'])
        self.assertIn('has no worker thread to post the page to', done.stderr)

    def test_the_page_is_posted_while_the_gate_is_queued_and_again_when_it_ends(self):
        self.assertEqual(self.run_local(sandbox=False).returncode, 0)
        reports = [line for line in self.ao_log.read_text().splitlines() if line.startswith('report ')]
        self.assertEqual(len(reports), 2, reports)
        self.assertIn('gate starting', reports[0])
        self.assertIn('gate passed', reports[1])
        for line in reports:
            self.assertIn(f'--artifact {self.page.resolve()}', line)
            self.assertIn(f'Merge this commit: http://127.0.0.1:1/merge?repo=acme%2Fwidgets&pr=7&sha={self.head}', line)
        self.assertIn('data-gate="passed"', self.page.read_text())

    def test_the_queued_page_is_posted_before_the_gates_first_step_starts(self):
        # A gate that is still queued must never leave the owner without a page (hackathon #703: 7th in the queue at merge time).
        started = Path(self.tmp.name) / 'first-step-started'
        (self.repo / 'ship.json').write_text(
            json.dumps(
                {
                    'steps': [
                        {
                            'name': 'first',
                            'run': f'{sys.executable} -c "import time; open({str(started)!r}, \'w\').write(repr(time.time()))"',
                        }
                    ]
                }
            )
        )
        self.git('commit', '-qam', 'a gate step that records when it starts')
        self.head = self.git('rev-parse', 'HEAD')
        ao = Path(self.env['SHIP_AO'])
        ao.write_text(
            f'#!{sys.executable}\nimport sys, time\nopen({str(self.ao_log)!r}, "a").write(repr(time.time()) + " " + " ".join(sys.argv[1:]) + "\\n")\n'
        )
        self.assertEqual(self.run_local(sandbox=False).returncode, 0)
        reports = [line.split(' ', 1) for line in self.ao_log.read_text().splitlines() if line.split(' ', 2)[1] == 'report']
        queued = [float(at) for at, text in reports if 'gate starting' in text]
        self.assertEqual(len(queued), 1, reports)
        self.assertTrue(started.exists(), 'the gate step never ran')
        self.assertLess(queued[0], float(started.read_text()), 'the queued page was posted after the gate had started')

    def test_the_js_checks_accept_the_receipt_and_refuse_an_edited_page(self):
        self.assertEqual(self.run_local(sandbox=False).returncode, 0)
        check = f"import('{ROOT / 'ship' / 'receipt.mjs'}').then((m) => console.log(JSON.stringify(m.receiptProblem('acme/widgets', 7, '{self.head}'))))"
        ok = subprocess.run(['node', '-e', check], env=self.env, capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(ok, 'null')
        self.page.write_text(self.page.read_text() + '<!-- edited -->')
        edited = json.loads(subprocess.run(['node', '-e', check], env=self.env, capture_output=True, text=True, check=True).stdout)
        self.assertIn('changed after its receipt was written', edited)

    def test_a_failing_gate_gives_a_failed_receipt_the_button_refuses(self):
        (self.repo / 'ship.json').write_text(json.dumps({'steps': [{'name': 'tests', 'run': 'false'}]}))
        self.git('commit', '-qam', 'a failing check')
        self.head = self.git('rev-parse', 'HEAD')
        done = self.run_local(sandbox=False)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(self.receipt()['gate']['state'], 'failed')
        self.assertIn('data-gate="failed"', self.page.read_text())

    def test_uncommitted_work_gets_no_receipt(self):
        (self.repo / 'b.txt').write_text('b\n')
        done = self.run_local(sandbox=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('uncommitted', done.stderr)
        self.assertFalse((self.state / 'ledger' / 'receipts').exists())

    def test_js_and_python_sign_non_ascii_values_the_same(self):
        # Python's json.dumps escapes non-ASCII as \\uXXXX (ensure_ascii); JSON.stringify would not, so ship/receipt.mjs escapes it too.
        module = load()
        receipt = {'schema': 'ship-local-receipt/1', 'page': '/tmp/trang-đánh-giá/review.html', 'gate': {'steps': [{'step': 'kiểm tra'}]}}
        script = f"import('{ROOT / 'ship' / 'receipt.mjs'}').then((m) => process.stdout.write(m.canonical(JSON.parse(process.argv[1]))))"
        js = subprocess.run(['node', '-e', script, json.dumps(receipt)], capture_output=True, text=True, check=True).stdout
        self.assertEqual(js.encode(), module.canonical(receipt))
        self.assertIn('\\u0111', js)

    def test_python_verify_refuses_a_tampered_receipt(self):
        module = load()
        key = b'k' * 64
        signed = module.sign({'schema': 'ship-local-receipt/1', 'head': 'a' * 40, 'gate': {'state': 'passed'}}, key)
        self.assertIsNone(module.verify(signed, key))
        self.assertIn('signature', module.verify({**signed, 'gate': {'state': 'failed'}}, key))
        self.assertIn('schema', module.verify({**signed, 'schema': 'x'}, key))


if __name__ == '__main__':
    unittest.main()
