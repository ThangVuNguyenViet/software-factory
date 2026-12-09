"""sf#767 (owner, 7 Dec 2026, q6 = A): when brother-vm cannot be reached by either way in (Cloudflare, then Tailscale) for over 5 minutes,
one line says so on the owner's waiting list and in Needs you; it goes by itself when a way works again.

From the sender to what the owner sees: ssh to the machine runs the real libexec/ssh-two-ways (as the Mac's ssh config does), with both
ways refused; bin/dispatch's tick (the fake gh and Orca of test_dispatch_tracer) probes the machine, writes the waiting list, and
`dispatch needs-you --plan` is what GOD's router turns into the Needs-you item."""

import json
import socket
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from test_machine_outage import World  # noqa: E402


def closed_port() -> int:
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class NoWayIn(World):
    def ssh_through_two_ways(self, works: bool):
        """bin/ssh: the real proxy for brother-vm, both ways refused (works=False), or a plain success."""
        if works:
            body = '#!/bin/sh\nexit 0\n'
        else:
            body = (f'#!/bin/sh\nexec {sys.executable} {ROOT / "libexec" / "ssh-two-ways"} --machine brother-vm --wait 1 '
                    f'--way Cloudflare=127.0.0.1:{closed_port()} --way Tailscale=127.0.0.1:{closed_port()} </dev/null\n')
        (self.bin / 'ssh').write_text(body)
        (self.bin / 'ssh').chmod(0o755)

    def lines(self):
        try:
            items = json.loads((self.home / 'waiting.json').read_text())['items']
        except (OSError, ValueError):
            return []
        return [i for i in items if i['key'].startswith(('unreachable:', 'outage:'))]

    def needs_you(self):
        return [o for o in json.loads(self.run_cli('needs-you', '--plan').stdout) if o['op'] == 'open' and o['key'].startswith('unreachable:')]

    def dark_for(self, minutes):
        rec = self.home / 'reach' / 'brother-vm.json'
        row = json.loads(rec.read_text())
        row['down_since'] = time.time() - minutes * 60
        rec.write_text(json.dumps(row))

    def test_no_way_in_for_over_five_minutes_is_one_line_for_the_owner_that_goes_when_a_way_works(self):
        self.world('brother-vm')
        self.ssh_through_two_ways(works=False)
        done = self.run_cli('tick')
        self.assertEqual(self.lines(), [], done.stderr[-2000:])        # dark for under 5 minutes: nothing yet
        self.dark_for(6)
        done = self.run_cli('tick')
        lines = self.lines()
        self.assertEqual([l['key'] for l in lines], ['unreachable:brother-vm'], done.stderr[-2000:])
        self.assertIn('Cloudflare or Tailscale', lines[0]['what'])
        seen = self.needs_you()
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]['line'].startswith('brother-vm cannot be reached: Not reachable through Cloudflare or Tailscale since'))
        self.ssh_through_two_ways(works=True)
        (self.home / 'reach' / 'brother-vm.json').write_text(json.dumps({'machine': 'brother-vm', 'way': 'Tailscale', 'at': time.time(), 'tried': []}))
        self.run_cli('tick')
        self.assertEqual(self.lines(), [])
        self.assertEqual(self.needs_you(), [])

    def test_a_down_line_keeps_its_first_dark_time_over_ticks(self):
        self.world('brother-vm')
        self.ssh_through_two_ways(works=False)
        self.run_cli('tick')
        first = json.loads((self.home / 'reach' / 'brother-vm.json').read_text())['down_since']
        self.run_cli('tick')
        self.assertEqual(json.loads((self.home / 'reach' / 'brother-vm.json').read_text())['down_since'], first)


if __name__ == '__main__':
    unittest.main()
