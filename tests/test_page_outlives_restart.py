"""Owner pages that died on 9 Dec 2026 ("THE SERVER STOPPED??? WHY?"): paino#164's review page at 127.0.0.1:56293 and the ask server at
localhost:58027.

- The tick moved paino#164 from verify to merge-gate, opened its review page, and at its end stopped that page as "not at the gate",
  because the task list it tidied with was read before the move.
- A merge changed the page code, so the tick replaced the ask server; it deleted the old url before the new server read it, and the new
  one came up on another port and token, so every item link through it went dead.
"""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, reviewsession  # noqa: E402
from tests.test_dispatch_merge import HEAD2, DIFF, block, issue, pr, worker  # noqa: E402
from tests.test_dispatch_tracer import REPO, Dispatch  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class AskServerKeepsItsUrl(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / 'god'
        self.state.mkdir()
        self.argv = [sys.executable, str(ROOT / 'bin' / 'dispatch'), '--state', str(self.state), 'ask-serve']

    def stop_server(self):
        try:
            os.kill(int(json.loads(askpage.info_file(self.state).read_text())['pid']), signal.SIGTERM)
        except (OSError, ValueError, KeyError):
            pass

    def test_a_server_replaced_for_new_page_code_comes_back_on_the_same_url(self):
        self.addCleanup(self.stop_server)
        first = askpage.ensure_server(self.state, self.argv)
        info = json.loads(askpage.info_file(self.state).read_text())
        info['code'] = 'older page code'
        askpage.info_file(self.state).write_text(json.dumps(info))
        second = askpage.ensure_server(self.state, self.argv)
        self.assertEqual(second, first)
        self.assertNotEqual(json.loads(askpage.info_file(self.state).read_text())['pid'], info['pid'])
        self.assertEqual(urllib.request.urlopen(second, timeout=5).status, 200)

    def test_a_server_that_died_comes_back_on_its_last_url(self):
        url = f'http://localhost:{free_port()}/keptToken/'
        askpage.info_file(self.state).write_text(json.dumps({'url': url, 'pid': 999999, 'code': 'x'}))     # its process is gone
        self.addCleanup(self.stop_server)
        self.assertEqual(askpage.ensure_server(self.state, self.argv), url)
        self.assertEqual(urllib.request.urlopen(url, timeout=5).status, 200)


class MovedToTheGateThisTick(Dispatch):
    """The tick that moves a task to merge-gate and opens its page leaves that page up."""
    def tearDown(self):
        for info in (self.home / 'review-serve').glob('*.json'):
            try:
                os.kill(json.loads(info.read_text()).get('server_pid'), signal.SIGTERM)
            except (OSError, TypeError):
                pass

    def run_cli(self, *args, **kw):
        os.environ['GRILL_WITH_UI'] = str(reviewsession.grill_home())
        os.environ['ORCA_CLI_COMMAND'] = str(self.bin / 'orca')
        return super().run_cli(*args, **kw)

    def test_the_page_opened_by_the_move_still_answers_after_the_tick(self):
        if not (reviewsession.grill_home() / 'server.mjs').exists():
            self.skipTest('grill-with-ui is not installed')
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>review of the PR</body></html>')
        patch = subprocess.run(['git', 'patch-id', '--stable'], input=DIFF, capture_output=True, text=True).stdout.split()[0]
        d = self.root / 'godstate'
        d.mkdir(exist_ok=True)
        (d / 'critic-decisions.json').write_text(json.dumps({f'{REPO}#12@{HEAD2}': {
            'pr': f'{REPO}#12', 'head': HEAD2, 'decision': 'big', 'decidedAt': '2026-12-04T10:00:00'}}))
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([worker('build', 'build')],
                  {'pr': '12', 'verified-patch': patch, 'review-page': str(page)})]), prs={'12': pr(head=HEAD2)})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        acts = self.actions(done)
        self.assertIn('merge-gate', [a.get('to') for a in acts])
        opened = [a['url'] for a in acts if a.get('action') == 'gate-open']
        self.assertEqual(len(opened), 1, acts)
        time.sleep(0.3)
        self.assertEqual(urllib.request.urlopen(opened[0], timeout=5).status, 200)
        self.assertTrue(list((self.home / 'review-serve').glob('*.json')), 'the page was stopped by the tick that opened it')


if __name__ == '__main__':
    unittest.main()
