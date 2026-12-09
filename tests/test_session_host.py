"""Item 373 (owner, 9 Dec 2026): a worker that restarts a grill or review session runs on the machine that holds the session.

The failures it comes from: `god work` placed the restart of the CareHub trial grill (session 20261209-104055, a folder on the Mac) on the
least-loaded machine, so ctx_eca9f846fbab ran on brother-vm and ctx_2b1492cda5e5 on my-pc, and neither could reach the session."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatcher import steps, workers  # noqa: E402

_spec = importlib.util.spec_from_loader('session_host', importlib.machinery.SourceFileLoader('session_host', str(ROOT / 'god' / 'bin' / 'session-host')))
sessionhost = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sessionhost)

HOMES = {'local': '/Users/vietthangvunguyen', 'brother-vm': '/home/azuraith', 'my-pc': '/home/thang'}
MACHINES = ['local', 'brother-vm', 'my-pc']
MAC_SESSION = '/Users/vietthangvunguyen/.grill-with-ui/sessions/Users-vietthangvunguyen-Workspace-carehub/20261209-104055'


def holder(where: dict):
    """A look-up that finds each session name only on the machine `where` says, and records every machine it asked."""
    asked = []

    def look(machine, name, here):
        asked.append(machine)
        return where.get((machine, name))
    look.asked = asked
    return look


class SessionPath(unittest.TestCase):
    def test_the_home_in_the_path_names_the_machine(self):
        for path, machine in [(MAC_SESSION, 'local'),
                              ('/home/azuraith/.grill-with-ui/sessions/home-azuraith-Workspace-carehub/20261207-065449', 'brother-vm'),
                              ('/home/thang/.grill-with-ui/sessions/home-thang-Workspace-paino/20261208-101010', 'my-pc'),
                              ('/home/azuraith/.orca/bots/god/review-sessions/Braise-Lab__carehub-1356-3becbbb6', 'brother-vm')]:
            hit = sessionhost.owner(f'restart the grill page at {path}, it is dead', HOMES, MACHINES, look=holder({}))
            self.assertEqual((hit['machine'], hit['session']), (machine, path))

    def test_a_path_wins_over_the_least_loaded_machine_without_asking_any_machine(self):
        look = holder({})
        hit = sessionhost.owner(f'Restart the CareHub trial grill page ({MAC_SESSION}).', HOMES, MACHINES, here='brother-vm', look=look)
        self.assertEqual(hit['machine'], 'local')
        self.assertEqual(look.asked, [])

    def test_a_path_outside_any_session_places_nothing(self):
        self.assertIsNone(sessionhost.owner('the host in the session path: /Users/... is the Mac, /home/azuraith/... is brother-vm',
                                            HOMES, MACHINES, look=holder({})))


class SessionId(unittest.TestCase):
    WORDS = 'Re-run the restart of the CareHub trial grill page (session 20261209-104055, item 373) on the Mac.'

    def test_the_owners_words_of_item_373_find_the_mac(self):
        look = holder({('local', '20261209-104055'): MAC_SESSION})
        hit = sessionhost.owner(self.WORDS, HOMES, MACHINES, look=look)
        self.assertEqual((hit['machine'], hit['session']), ('local', MAC_SESSION))
        self.assertEqual(look.asked, ['local'])

    def test_a_session_on_another_machine_is_found_there(self):
        path = '/home/thang/.grill-with-ui/sessions/x/20261209-104055'
        look = holder({('my-pc', '20261209-104055'): path})
        hit = sessionhost.owner(self.WORDS, HOMES, MACHINES, look=look)
        self.assertEqual(hit['machine'], 'my-pc')
        self.assertEqual(look.asked, ['local', 'brother-vm', 'my-pc'])

    def test_this_machine_is_asked_first(self):
        look = holder({})
        sessionhost.owner(self.WORDS, HOMES, MACHINES, here='brother-vm', look=look)
        self.assertEqual(look.asked, ['brother-vm', 'local', 'my-pc'])

    def test_no_machine_holds_it_places_nothing(self):
        self.assertIsNone(sessionhost.owner(self.WORDS, HOMES, MACHINES, look=holder({})))

    def test_a_request_with_no_session_places_nothing_and_asks_nobody(self):
        look = holder({})
        self.assertIsNone(sessionhost.owner('merge PR 958 and deploy it, the owner said go', HOMES, MACHINES, look=look))
        self.assertEqual(look.asked, [])

    def test_dates_and_dispatch_ids_are_not_session_ids(self):
        self.assertEqual(sessionhost.names('on 2026-12-09 at 10:40, ctx_eca9f846fbab, PR 20261209 and x20261209-104055y'), [])
        self.assertEqual(sessionhost.names('session 20261209-104055 and Braise-Lab__carehub-1356-3becbbb6'),
                         ['20261209-104055', 'Braise-Lab__carehub-1356-3becbbb6'])


class Command(unittest.TestCase):
    """god/bin/session-host, as god/bin/god runs it: the session folder in this machine's home is found by its id."""

    def test_finds_a_session_in_this_machines_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            session = home / '.grill-with-ui' / 'sessions' / 'Users-x-Workspace-carehub' / '20261209-104055'
            session.mkdir(parents=True)
            config = home / 'dispatcher.yaml'
            data = yaml.safe_load((ROOT / 'dispatcher.yaml').read_text())
            data['machines'] = {'local': {}}        # this machine only: no ssh to the others
            config.write_text(yaml.safe_dump(data))
            env = {**os.environ, 'HOME': str(home)}
            argv = [sys.executable, str(ROOT / 'god' / 'bin' / 'session-host'), '--config', str(config)]
            got = subprocess.run(argv, input=SessionId.WORDS, capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(got.returncode, 0, got.stderr)
            self.assertEqual(json.loads(got.stdout), {'machine': 'local', 'session': str(session), 'why': 'session 20261209-104055 is on local'})
            got = subprocess.run(argv, input='merge PR 958', capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual((got.returncode, json.loads(got.stdout)), (1, {}))


FAKE_ORCA = """#!/bin/sh
echo "$@" >> "$HOME/orca.log"
case "$1 $2 $3" in
  "bot item add") echo '{"result": {"item": {"id": 400}}}' ;;
  "bot item show") echo '{"result": {"item": {"id": 373, "description": "Grill page dead: CareHub 7-day trial, session 20261209-104055"}}}' ;;
  "project setups --environment") echo "repo_vm project:github:braise-lab/carehub ready" ;;
  "orchestration worker-start --on"|"orchestration worker-start --agent") cat "$(echo "$@" | sed 's/.*--spec-file //')" > "$HOME/spec.txt"; echo "dispatchId=ctx_0000000000aa" ;;
esac
"""


class GodWork(unittest.TestCase):
    """god/bin/god work with Orca and ssh faked: where the worker starts, and what its brief says."""

    def run_god(self, words, mac_session=True, *extra, idle_vms=False):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (tmp / 'Workspace').mkdir()
        (tmp / 'Workspace' / 'software-factory').symlink_to(ROOT)
        venv = tmp / '.orca' / 'bots' / 'god' / 'venv' / 'bin'
        venv.mkdir(parents=True)
        (venv / 'python').symlink_to(sys.executable)
        if mac_session:
            (tmp / '.grill-with-ui' / 'sessions' / 'Users-x-Workspace-carehub' / '20261209-104055').mkdir(parents=True)
        bin_ = tmp / 'bin'
        bin_.mkdir()
        (bin_ / 'orca').write_text(FAKE_ORCA)
        (bin_ / 'gh').write_text('#!/bin/sh\necho "$@" >> "$HOME/gh.log"\nexit 1\n')     # never a real issue from a test; god work goes on without one
        if idle_vms:     # every other machine answers idle (load 0 on 8 cores), the Mac is busy: load per core alone picks a VM
            (bin_ / 'ssh').write_text('#!/bin/sh\necho "$@" >> "$HOME/ssh.log"\nprintf "0.00\\n8\\n"\n')
            (bin_ / 'sysctl').write_text('#!/bin/sh\nprintf "{ 6.00 5.00 4.00 }\\n8\\n"\n')
        else:
            (bin_ / 'ssh').write_text('#!/bin/sh\necho "$@" >> "$HOME/ssh.log"\nexit 255\n')     # no other machine answers
        for f in bin_.iterdir():
            f.chmod(0o755)
        env = {**os.environ, 'HOME': str(tmp), 'PATH': f'{bin_}:{os.environ["PATH"]}', 'TMPDIR': str(tmp)}
        got = subprocess.run(['sh', str(ROOT / 'god' / 'bin' / 'god'), 'work', words, '--repo', 'Braise-Lab/carehub', *extra],
                             capture_output=True, text=True, env=env, timeout=120)
        log = (tmp / 'orca.log').read_text() if (tmp / 'orca.log').exists() else ''
        spec = (tmp / 'spec.txt').read_text() if (tmp / 'spec.txt').exists() else ''
        return got, log, spec

    def starts(self, log):
        return [l for l in log.splitlines() if l.startswith('orchestration worker-start')]

    def test_item_373_restart_starts_on_the_machine_that_holds_the_session(self):
        # the session folder is in this machine's home: on the Mac that is local; run here on brother-vm (khampha) it is brother-vm
        here = workers.this_machine(steps.load_config()) or 'local'
        got, log, spec = self.run_god('Re-run the restart of the CareHub trial grill page (item 373) on the Mac.')
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn(f'machine={here} (session 20261209-104055 is on {here}', got.stdout)
        [start] = self.starts(log)
        self.assertEqual('--on' in start, here != 'local')
        self.assertIn('bot item show 373', log)
        self.assertIn(f'This worker runs on {here}, the machine that holds it.', spec)

    def test_a_vm_session_path_starts_on_the_vm(self):
        path = '/home/azuraith/.grill-with-ui/sessions/home-azuraith-Workspace-carehub/20261207-065449'
        got, log, spec = self.run_god(f'restart the grill page {path}', False)
        self.assertEqual(got.returncode, 0, got.stderr)
        [start] = self.starts(log)
        self.assertIn('--on brother-vm', start)
        self.assertIn(path, spec)

    def test_no_session_keeps_the_load_placement(self):
        got, log, spec = self.run_god('merge PR 958, the owner said go', False)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn('machine=local (load per core', got.stdout)
        self.assertNotIn('The session this request is about', spec)

    def test_idle_vms_take_plain_work(self):
        got, log, spec = self.run_god('merge PR 958, the owner said go', False, idle_vms=True)
        self.assertEqual(got.returncode, 0, got.stderr)
        [start] = self.starts(log)
        self.assertIn('--on brother-vm', start)

    def test_sf_971_items_and_the_mac_stay_on_the_mac_however_idle_the_vms(self):
        # sf#971 went to my-pc, which has no ssh to the Mac or brother-vm and cannot write GOD's items
        words = ("Check that the brother-vm restore from ctx_7985cdf1e7e4 (item 411) was not overwritten, and that the Mac and "
                 "brother-vm both answer pi -p on anthropic/ models. Then close item 404 as done with that evidence.")
        for w in (words, 'close item 404 as done', 'on the Mac, run pi -p on anthropic/claude-haiku-5-5'):
            got, log, spec = self.run_god(w, False, idle_vms=True)
            self.assertEqual(got.returncode, 0, got.stderr)
            self.assertIn('machine=local (', got.stdout, w)
            [start] = self.starts(log)
            self.assertNotIn('--on', start, w)


if __name__ == '__main__':
    unittest.main()
