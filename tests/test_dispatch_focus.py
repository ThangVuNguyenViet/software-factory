"""#551: a ready design session or review page opens on the Mac at once (`open <url>`, ADR 0021); a grill page on brother-vm is
reached through an SSH tunnel held until the session ends (ADR 0020)."""
import os
import tempfile

from tests.test_dispatch_tracer import FAKE_TOOL, REPO, Dispatch, issue
from tests.test_dispatch_merge import pr

URL = 'http://localhost:4317/?t=abc'


def pages_chrome(test, url):
    """The one call that opens a page: the pages Chrome (its own profile, a new instance in the background), never the main Chrome."""
    return ['open', '-g', '-n', '-a', 'Google Chrome', '--args', f'--user-data-dir={test.root / "pages-chrome"}', '--remote-debugging-port=9',
            '--no-first-run', '--no-default-browser-check', url]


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
        self.assertEqual(self.calls('open'), [pages_chrome(self, URL)])
        self.assertEqual([c for c in self.calls('ssh') if 'wt-cap' not in c[2] and 'libexec/contain' not in c[-1] and 'reap-holds' not in c[-1] and c[-1] != 'true'], [])
        again = self.run_cli('tick')
        self.assertEqual(len(self.calls('open')), 1)
        self.assertNotIn('gate-open', [a['action'] for a in self.actions(again)])     # the gate's line is written once, when its page opens

    def test_a_vm_grill_page_gets_a_tunnel_before_it_opens(self):
        self.ready(machine='brother-vm')
        self.run_cli('tick')
        calls = [c for c in self.db()['calls'] if c[0] in ('ssh', 'open') and 'wt-cap' not in ' '.join(c) and 'libexec/contain' not in ' '.join(c) and 'reap-holds' not in ' '.join(c) and c[-1] != 'true']
        self.assertEqual([c[0] for c in calls], ['ssh', 'open'])
        self.assertIn('127.0.0.1:4317:127.0.0.1:4317', calls[0])
        self.assertEqual(calls[0][-1], 'brother-vm')

    def test_a_tunnel_whose_ssh_keeps_running_does_not_hang_the_tick(self):
        # a fake ssh that, like ssh -f, leaves a child holding stdout/stderr open for a long time
        real = (self.bin / 'ssh').read_text()
        (self.bin / 'ssh').write_text(real.replace('import json, os, sys\n', 'import json, os, sys, subprocess\nif "-f" in sys.argv: subprocess.Popen(["sleep", "30"])\n', 1))
        self.ready(machine='brother-vm')
        import time
        started = time.monotonic()
        self.run_cli('tick')
        self.assertLess(time.monotonic() - started, 25)

    def test_approving_the_grill_closes_the_tunnel(self):
        self.ready(machine='brother-vm')
        self.run_cli('tick')
        # the fake ssh makes no socket; stand in for ssh -M
        from types import SimpleNamespace
        from dispatcher import focus
        sock = focus._socket(self.home, SimpleNamespace(repo=REPO, number=7))
        self.assertLess(len(str(sock)) + 17, 104)      # ssh adds a 17-byte suffix while binding
        sock.parent.mkdir(parents=True, exist_ok=True)
        sock.write_text('')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        exits = [c for c in self.calls('ssh') if '-O' in c]
        self.assertEqual(len(exits), 1)
        self.assertFalse(sock.exists())

    def test_a_pages_chrome_that_will_not_start_falls_back_to_nothing(self):
        # never a plain `open <url>`: the default browser is the owner's main Chrome (sf#997); the page is said and tried next tick
        self.ready()
        (self.bin / 'open').write_text(FAKE_TOOL + 'sys.exit(1)\n')      # recorded, then fails
        done = self.run_cli('tick')
        self.assertIn('focus-failed', done.stdout)
        self.assertTrue(self.calls('open'))
        self.assertTrue(all(c == pages_chrome(self, URL) for c in self.calls('open')), self.calls('open'))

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
        self.assertEqual(self.calls('open'), [pages_chrome(self, mac.resolve().as_uri())])
        self.assertEqual([c for c in self.calls('ssh') if 'wt-cap' not in c[2] and 'libexec/contain' not in c[-1] and 'reap-holds' not in c[-1] and c[-1] != 'true'], [])
        self.run_cli('tick')
        self.assertEqual(len(self.calls('open')), 1)
