"""sf#767: brother-vm stays reachable when its connection blinks. libexec/ssh-two-ways is the Mac's ssh ProxyCommand for it: Cloudflare
first, Tailscale when Cloudflare fails (owner, 7 Dec 2026, q6 = A). Driven as ssh drives it (a process whose stdin and stdout are the
connection), against a local server that speaks first like sshd and echoes, and ways that hang, close or are refused."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROXY = ROOT / 'libexec' / 'ssh-two-ways'


class FakeSshd:
    """Sends an ssh greeting on connect, then echoes what it reads, upper-cased (so the relay is seen in both directions)."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            conn.sendall(b'SSH-2.0-Fake\r\n')
            while True:
                data = conn.recv(4096)
                if not data:
                    break
                conn.sendall(data.upper())
            conn.close()

    def close(self):
        self.srv.close()


def free_port() -> int:
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class TwoWays(unittest.TestCase):
    def setUp(self):
        self.sshd = FakeSshd()
        self.addCleanup(self.sshd.close)
        self.state = Path(tempfile.mkdtemp())

    def connect(self, *ways, send=b'hello\n', wait='2'):
        args = [sys.executable, str(PROXY), '--machine', 'brother-vm', '--wait', wait]
        for w in ways:
            args += ['--way', w]
        done = subprocess.run(args, input=send, capture_output=True, timeout=30, env={**os.environ, 'DISPATCH_STATE': str(self.state)})
        return done, json.loads((self.state / 'reach' / 'brother-vm.json').read_text())

    def test_cloudflare_working_is_the_way_taken(self):
        done, rec = self.connect(f'Cloudflare=127.0.0.1:{self.sshd.port}', 'Tailscale=127.0.0.1:1')
        self.assertEqual(done.stdout, b'SSH-2.0-Fake\r\nHELLO\n')
        self.assertEqual((rec['way'], rec['tried']), ('Cloudflare', []))

    def test_cloudflare_hanging_falls_back_to_tailscale(self):
        done, rec = self.connect('Cloudflare=sleep 30', f'Tailscale=127.0.0.1:{self.sshd.port}', wait='1')
        self.assertEqual(done.stdout, b'SSH-2.0-Fake\r\nHELLO\n')
        self.assertEqual(rec['way'], 'Tailscale')
        self.assertEqual(rec['tried'], [{'way': 'Cloudflare', 'why': 'no answer in 1 s'}])

    def test_cloudflare_exiting_with_an_error_falls_back_and_keeps_its_reason(self):
        done, rec = self.connect("Cloudflare=sh -c 'echo lookup region1.v2.argotunnel.com: i/o timeout >&2; exit 1'",
                                 f'Tailscale=127.0.0.1:{self.sshd.port}')
        self.assertEqual(done.stdout, b'SSH-2.0-Fake\r\nHELLO\n')
        self.assertEqual(rec['tried'], [{'way': 'Cloudflare', 'why': 'lookup region1.v2.argotunnel.com: i/o timeout'}])

    def test_no_way_in_fails_like_ssh_and_records_every_way_tried(self):
        done, rec = self.connect('Cloudflare=sleep 30', f'Tailscale=127.0.0.1:{free_port()}', wait='1')
        self.assertEqual(done.returncode, 255)
        self.assertEqual(done.stdout, b'')
        self.assertIsNone(rec['way'])
        self.assertEqual([t['way'] for t in rec['tried']], ['Cloudflare', 'Tailscale'])

    def test_a_long_exchange_is_relayed_whole(self):
        body = os.urandom(300_000).hex().encode()
        done, _ = self.connect(f'Tailscale=127.0.0.1:{self.sshd.port}', send=body)
        self.assertEqual(done.stdout, b'SSH-2.0-Fake\r\n' + body.upper())


if __name__ == '__main__':
    unittest.main()
