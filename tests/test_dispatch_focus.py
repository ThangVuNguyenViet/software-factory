"""#551: a ready design session or review page opens on the Mac at once (`open <url>`, ADR 0021); a grill page on another machine
opens at the Mac page server's address, never through a tunnel (ADR 0046)."""
import os
import tempfile

from tests.test_dispatch_tracer import FAKE_TOOL, REPO, Dispatch, issue
from tests.test_dispatch_merge import pr

URL = 'http://localhost:4317/?t=abc'


class Focus(Dispatch):
    def setUp(self):
        super().setUp()
        self._tdir = tempfile.TemporaryDirectory(prefix='t', dir='/tmp')
        os.environ['DISPATCH_TUNNEL_DIR'] = self._tdir.name
        self.addCleanup(self._tdir.cleanup)
        self.addCleanup(os.environ.pop, 'DISPATCH_TUNNEL_DIR', None)

    def ready(self, labels=(), machine='local'):
        self.seed(issue(labels=[*labels, f'on:{machine}']))
        self.run_cli('tick')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', URL, '--session', self.grill_session())

    def test_a_ready_grill_page_opens_once(self):
        self.ready()
        done = self.run_cli('tick')
        self.assertIn('gate-open', [a['action'] for a in self.actions(done)])
        self.assertEqual(self.calls('open'), [['open', '-g', '-a', 'Google Chrome', URL]])
        self.assertEqual([c for c in self.calls('ssh') if 'wt-cap' not in c[2] and 'libexec/contain' not in c[-1] and 'reap-holds' not in c[-1] and c[-1] != 'true'], [])
        again = self.run_cli('tick')
        self.assertEqual(len(self.calls('open')), 1)
        self.assertNotIn('gate-open', [a['action'] for a in self.actions(again)])     # the gate's line is written once, when its page opens

    def test_a_vm_grill_page_opens_at_the_mac_page_server_with_no_tunnel(self):
        # owner, 9 Dec 2026: a page tunnel bound [::1]:8765 next to the page server and Chrome's localhost:8765 reached my-pc
        self.ready(machine='brother-vm')
        self.run_cli('tick')
        self.assertEqual([c for c in self.calls('ssh') if '-L' in c or '-M' in c], [])
        self.assertEqual(self.calls('open'), [['open', '-g', '-a', 'Google Chrome', f'http://localhost:8765/w/{REPO}/7/grill/']])

    def test_chrome_missing_falls_back_to_plain_open(self):
        self.ready()
        (self.bin / 'open').write_text(FAKE_TOOL.replace('import json, os, sys\n', 'import json, os, sys\nif "Google Chrome" in sys.argv: sys.exit(1)\n', 1))
        done = self.run_cli('tick')
        self.assertIn('gate-open', [a['action'] for a in self.actions(done)])
        self.assertEqual(self.calls('open')[-1], ['open', '-g', URL])

    def test_a_failed_open_is_said_and_tried_again(self):
        self.ready()
        (self.bin / 'open').write_text('#!/bin/sh\nexit 1\n')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('focus-failed', done.stdout)
        (self.bin / 'open').write_text(FAKE_TOOL)
        done = self.run_cli('tick')
        self.assertIn('gate-open', [a['action'] for a in self.actions(done)])


import tests.test_dispatch_merge as _m  # noqa: E402


class ReviewPage(Dispatch):
    gate_issue = _m.MergeGate.gate_issue

    def test_the_review_page_opens_after_it_is_copied_to_the_mac(self):
        self.seed(self.gate_issue(artifacts={'review-page': '/home/azuraith/review-staging/app-pr-12', 'review-page-on': 'brother-vm'}),
                  prs={'12': pr()})
        self.run_cli('tick')
        mac = self.root / 'review-staging' / 'app-pr-12' / 'index.html'
        self.assertEqual(self.calls('open'), [['open', '-g', '-a', 'Google Chrome', mac.resolve().as_uri()]])
        self.assertEqual([c for c in self.calls('ssh') if 'wt-cap' not in c[2] and 'libexec/contain' not in c[-1] and 'reap-holds' not in c[-1] and c[-1] != 'true'], [])
        self.run_cli('tick')
        self.assertEqual(len(self.calls('open')), 1)
